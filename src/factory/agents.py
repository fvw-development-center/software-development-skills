"""Agents and their conversations: one message to a seat, its answer checked by the program, and what it cost."""
from dataclasses import replace
import re
import time
import uuid

from .harness import HARNESSES, Message, Said, parsed
from .live import Live
from .record import Trouble

INTERRUPTED = ('You were interrupted while you worked on this. Look at git status and git log for what is already there, '
               'and go on from that point. The task was:\n\n')
ORCHESTRATOR = 'orchestrator'


def ended(text):
    """How an agent that writes ended its turn: READY, STOPPED, or nothing of the two."""
    last = ([line for line in text.splitlines() if line.strip()] or [''])[-1]
    return 'READY' if re.fullmatch(r'\W*READY\W*', last) else 'STOPPED' if re.search(r'^\W*STOPPED\b', text, re.M) else None


class Agents:
    """writer is the place of the agents that write, own that of the ones that only read; reading is what those see."""

    def __init__(self, record, job, writer, own, reading, panes, telemetry):
        self.record, self.job, self.reading, self.live, self.telemetry = record, job, reading, Live(record, panes), telemetry
        self.writer, self.own = writer, own
        self.seats, self.limits = job.settings.seats, job.settings.limits

    def session(self, name):
        with self.record.lock:
            sessions = self.record.state['sessions']
            if name not in sessions:
                sessions[name] = str(uuid.uuid4())
                self.record.save()
            return sessions[name]

    def _count(self, seat, used):
        with self.record.lock:
            total = self.record.state['tokens'].setdefault(seat, {'calls': 0, 'out': 0, 'new': 0, 'reread': 0})
            for key, value in used.items():
                total[key] += value
        self.record.save()

    def _message(self, step, seat, session, text, **more):
        spec = self.seats[seat]
        sees = (self.record.folder.resolve(),) if seat == ORCHESTRATOR else ()
        return Message(step, seat, spec['model'], spec['effort'], session, text, minutes=self.limits['agent_minutes'],
                       harness=spec['harness'], sees=sees, **{'cwd': str(self.reading), **more})

    def _harness(self, seat):
        return HARNESSES[self.seats[seat]['harness']]

    def aside(self, seat, session_name, text):
        """One answer from a copy of an agent's conversation. It writes nothing to the run, which may be going on."""
        self.reading.mkdir(parents=True, exist_ok=True)
        session = self.record.state['sessions'].get(session_name) or str(uuid.uuid4())
        part = self._begins('talk', seat)
        said = self._harness(seat)(self._message('talk', seat, session, text, copy=True, env=part.env), self.own)
        self.telemetry.end(self.record.state['run'], part, text, said)
        self.record.aside(said.used)
        if not said.text:
            raise Trouble(f'{seat} gives no answer: {said.err[-400:]}')
        return said.text

    def _begins(self, step, seat):
        return self.telemetry.begin(self.record.state['run'], step, seat, self.seats[seat])

    def call(self, step, seat, session_name, text, enough, write=False):
        """One message to an agent, in a pane where the owner can talk to it. Without one, live/ holds what it does. enough says
        whether a text is what the task asks for."""
        session, began = self.session(session_name), time.time()
        self.record.log(f'{step}: {seat} starts', model=self.seats[seat]['model'])
        part = self._begins(step, seat)
        message = self._message(step, seat, session, text, env=part.env, **({'cwd': self.job.repo, 'write': True} if write else {}))
        place = self.writer if write else self.own
        try:
            said = self.live.turn(f'{step}: {seat}', message, place, enough, lambda given: self._alone(given, place))
        except Trouble as why:
            self.telemetry.end(self.record.state['run'], part, text, Said(1, '', str(why)))
            raise
        self.telemetry.end(self.record.state['run'], part, text, said)
        self._count(seat, said.used)
        self.own.raw.mkdir(parents=True, exist_ok=True)
        (self.own.raw / f'{step}-{seat}.txt').write_text(
            f'{text}\n\n===== ANSWER, exit {said.code} =====\n{said.text}\n[stderr]\n{said.err}')
        self.record.log(f'{step}: {seat} ends', seconds=round(time.time() - began), exit=said.code,
                        tokens_written=said.used.get('out'))
        return said

    def _alone(self, message, place):
        """Without a pane it writes what it does into a file."""
        live = self.own.raw / 'live' / f'{message.step}-{message.seat}.txt'
        live.parent.mkdir(parents=True, exist_ok=True)
        with live.open('w') as file:
            def show(line):
                file.write(f'{line}\n')
                file.flush()
            show(f'{message.step}: {message.seat}, {message.model}\n')
            return self._harness(message.seat)(replace(message, show=show), place)

    def ask(self, step, seat, session_name, text, wrong=lambda answer: None):
        """An answer as JSON from an agent that only reads. wrong says what is not right with it."""
        return self.record.once(step, lambda: self._usable(step, seat, session_name, text, wrong))

    def _usable(self, step, seat, session_name, text, wrong):
        def complete(said):
            """An agent that talks with the owner may write an object too, which is not its answer."""
            answer = parsed(said)
            return answer is not None and (said.strip().startswith('{') or not self._fault(answer, wrong))
        message, silent, bad = text, 0, 0
        while True:
            said = self.call(step + '-again' * bool(silent + bad), seat, session_name, message, complete)
            answer = parsed(said.text)
            if answer is None and (said.code or not said.text.strip()):
                silent += 1
                if silent > 2:
                    raise Trouble(f'{seat} gives no answer: {(said.text + said.err)[-400:]}')
                time.sleep(self.limits['retry_seconds'] * silent)
                continue
            fault = 'It was not one JSON object that a program can read.' if answer is None else self._fault(answer, wrong)
            if not fault:
                return answer
            bad += 1
            if bad > 2:
                raise Trouble(f'{seat} gives no usable answer: {fault}')
            message = (f'Your answer cannot be used. {fault} Send the complete answer again as one valid JSON object and '
                       'nothing else.')

    @staticmethod
    def _fault(answer, wrong):
        try:
            return wrong(answer)
        except (AttributeError, KeyError, TypeError, ValueError):  # A list where an object should be, and the like.
            return 'It does not have the form that was asked for.'

    def write(self, step, seat, session_name, text):
        """One message to an agent that writes: what it said, and whether it says that it is ready."""
        def go():
            again = self.record.state.get('writing') == step
            self.record.state['writing'] = step
            self.record.save()
            said = self.call(step, seat, session_name, INTERRUPTED + text if again else text, ended, write=True)
            if not said.text.strip():  # The service refused or broke off: nothing the agent can be asked about.
                raise Trouble(f'{seat} ended without an answer: {said.err[-400:]}')
            self.record.state['writing'] = None
            return {'said': said.text[-9000:], 'ready': ended(said.text) == 'READY', 'exit': said.code}
        return self.record.once(step, go)
