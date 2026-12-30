"""Agents and their conversations: one message to a seat, its answer checked by the program, and what it cost."""
import re
import time
import uuid

from .harness import HARNESSES, Message, parsed
from .record import Trouble

INTERRUPTED = ('You were interrupted while you worked on this. Look at git status and git log for what is already there, '
               'and go on from that point. The task was:\n\n')
ORCHESTRATOR = 'orchestrator'


class Agents:
    """writer is the place of the agents that write, own that of the ones that only read; reading is what those see."""

    def __init__(self, record, job, writer, own, reading):
        self.record, self.job, self.reading = record, job, reading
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
                       sees=sees, **{'cwd': str(self.reading), **more})

    def _harness(self, seat):
        return HARNESSES[self.seats[seat]['harness']]

    def aside(self, seat, session_name, text):
        """One answer from a copy of an agent's conversation. It writes nothing to the run, which may be going on."""
        self.reading.mkdir(parents=True, exist_ok=True)
        session = self.record.state['sessions'].get(session_name) or str(uuid.uuid4())
        said = self._harness(seat)(self._message('talk', seat, session, text, copy=True), self.own)
        if not said.text:
            raise Trouble(f'{seat} gives no answer: {said.err[-400:]}')
        return said.text

    def call(self, step, seat, session_name, text, write=False):
        """One message to an agent."""
        session, began = self.session(session_name), time.time()
        self.record.log(f'{step}: {seat} starts', model=self.seats[seat]['model'])
        message = self._message(step, seat, session, text, **({'cwd': self.job.repo, 'write': True} if write else {}))
        said = self._harness(seat)(message, self.writer if write else self.own)
        self._count(seat, said.used)
        self.own.raw.mkdir(parents=True, exist_ok=True)
        (self.own.raw / f'{step}-{seat}.txt').write_text(
            f'{text}\n\n===== ANSWER, exit {said.code} =====\n{said.text}\n[stderr]\n{said.err}')
        self.record.log(f'{step}: {seat} ends', seconds=round(time.time() - began), exit=said.code,
                        tokens_written=said.used.get('out'))
        return said

    def ask(self, step, seat, session_name, text, wrong=lambda answer: None):
        """An answer as JSON from an agent that only reads. wrong says what is not right with it."""
        return self.record.once(step, lambda: self._usable(step, seat, session_name, text, wrong))

    def _usable(self, step, seat, session_name, text, wrong):
        message, silent, bad = text, 0, 0
        while True:
            said = self.call(step + '-again' * bool(silent + bad), seat, session_name, message)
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
            said = self.call(step, seat, session_name, INTERRUPTED + text if again else text, write=True)
            if not said.text.strip():  # The service refused or broke off: nothing the agent can be asked about.
                raise Trouble(f'{seat} ended without an answer: {said.err[-400:]}')
            self.record.state['writing'] = None
            last = [line.strip() for line in said.text.splitlines() if line.strip()][-1]
            return {'said': said.text[-9000:], 'ready': bool(re.fullmatch(r'\W*READY\W*', last)), 'exit': said.code}
        return self.record.once(step, go)
