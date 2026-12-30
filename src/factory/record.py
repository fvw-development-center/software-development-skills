"""What a run keeps: state.json, log.jsonl with progress.txt for people, findings.json, owner.json, said.jsonl and report.md.
Nothing else outlives it."""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import threading
import time
import uuid


GOING = 'going'     # there while a program works on the run, and still there if the program was cut off
MERGED = 'merged'   # there once the project's main branch holds the ticket


class Waiting(Exception):
    """The run needs the owner. It goes on from here after the answer."""


class Stopped(Exception):
    """The owner ended the run."""


class Trouble(Exception):
    """Something outside the ticket broke: a tool, the container, a model service.

    Running again goes on from the last finished step."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


@contextmanager
def alone(path):
    """One program at a time with this file or folder."""
    held = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield
    finally:
        os.close(held)


def in_words(line):
    """A line of the log for somebody who watches."""
    more = [f'{name.replace("_", " ")} {value if isinstance(value, (str, int, float)) else json.dumps(value, ensure_ascii=False)}'
            for name, value in line.items() if name not in ('at', 'minute', 'step') and value not in (None, '', [], {})]
    told = f'{line["at"][11:16]}  {line["minute"]:>5} min  {line["step"]}' + ''.join(f'\n{"":18}{one}' for one in more)
    return ''.join(one for one in told if one.isprintable() or one == '\n')


def first_word(text):
    return (text.strip().lower().split() or [''])[0].strip('.,:;!')


def ends(answer):
    """Only the word alone ends a run: an answer such as "stop at the first error" is about the work."""
    return answer.strip(' \t\n.!').lower() == 'stop'


class Record:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.since = None
        self._load()

    def _load(self):
        self.state = self._read('state.json', {'run': uuid.uuid4().hex, 'done': {}, 'sessions': {}, 'tokens': {}, 'minutes': 0})
        self.findings = self._read('findings.json', [])
        self.owner = self._read('owner.json', {'answers': {}, 'allowed': []})

    def _read(self, name, empty):
        path = self.folder / name
        return json.loads(path.read_text()) if path.exists() else empty

    def _write(self, name, value):
        path = self.folder / name
        with self.lock:
            new = path.with_suffix('.new')
            new.write_text(json.dumps(value, indent=1, ensure_ascii=False))
            os.replace(new, path)

    def _append(self, name, line):
        with (self.folder / name).open('a') as file:
            file.write(json.dumps(line, ensure_ascii=False) + '\n')

    def begin(self):
        """Only one program may work on a run."""
        self.held = (self.folder / 'log.jsonl').open('a')
        for _ in range(10):  # busy() holds it for a moment.
            try:
                fcntl.flock(self.held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(0.05)
        else:
            self.held.close()
            raise Trouble('this run is already going on in another process')
        self._load()  # Another program may have gone on with the run since this one looked.
        self.since = time.time()

    def busy(self):
        """Whether a program works on this run."""
        path = self.folder / 'log.jsonl'
        if not path.exists():
            return False
        with path.open() as file:
            try:
                fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError:
                return True
        return False

    def stands(self):
        """What a run does now, in a word, and the question if one waits for the owner."""
        if self.busy():
            return (f'waits for {", ".join(self.state["waits"])}' if self.state.get('waits') else 'works'), None
        if (self.folder / MERGED).exists():
            return 'merged', None
        if self.state.get('waiting'):
            return 'waits for you', self.state['waiting']['question']
        if any(ends(given['answer']) for given in self.owner['answers'].values()):
            return 'stopped', None
        if not self.started():
            return 'not started', None
        return ('finished' if self.state.get('ended') else 'stands still'), None

    def started(self):
        """Whether the ticket was ever meant to go on. `factory ready` and `factory allow` leave records too, but no work."""
        return bool(self.state.get('traced') or (self.folder / GOING).exists() or self.begun())

    def begun(self):
        """Whether an agent has done something. Until then the ticket can still start from a newer commit."""
        return bool(self.state['done'].keys() - {'ready'} or self.state.get('writing'))

    def end(self):
        if self.since:
            self.save()
            self.since = None
            self.held.close()

    def minutes(self):
        return self.state['minutes'] + ((time.time() - self.since) / 60 if self.since else 0)

    def rest(self, seconds):
        """This time was spent waiting for others, so it does not count."""
        with self.lock:
            self.since += seconds

    def save(self):
        with self.lock:
            if self.since:
                self.state['minutes'], self.since = self.minutes(), time.time()
            self._write('state.json', self.state)

    def log(self, step, **more):
        with self.lock:
            line = {'at': now(), 'minute': round(self.minutes(), 1), 'step': step, **more}
            self._append('log.jsonl', line)
            told = in_words(line)
            with (self.folder / 'progress.txt').open('a') as file:
                file.write(told + '\n')
            print(told, flush=True)

    def lines(self, name='log.jsonl'):
        path, lines = self.folder / name, []
        for line in path.read_text().splitlines() if path.exists() else []:
            try:
                lines.append(json.loads(line))
            except ValueError:  # Cut off when the machine stopped.
                continue
        return lines

    def missing(self, count):
        """How many reports about the agents did not reach Langfuse. The report is written anew each time that a run ends."""
        if count:
            self.state['missing'] = self.state.get('missing', 0) + count
        if self.state.get('missing') and self.state.get('ended'):
            with (self.folder / 'report.md').open('a') as file:
                file.write(f'\nLangfuse does not show all that the agents did: {self.state["missing"]} of their reports '
                           'did not arrive there.\n')

    def aside(self, used):
        """What an answer beside the run cost. It has a file of its own, so it can be written while the run goes on."""
        self._append('asides.jsonl', used)

    def tokens(self):
        beside = self.lines('asides.jsonl')
        return {**self.state['tokens'], **({'asked beside it': {
            name: sum(one.get(name, 0) for one in beside) for name in ('calls', 'out', 'new', 'reread')}} if beside else {})}

    def said(self):
        return self.lines('said.jsonl')

    def hear(self, text):
        """What the owner says beside a question. It has a file of its own, so it can be written while the run goes on."""
        self._append('said.jsonl', {'at': now(), 'text': text})

    def once(self, name, work):
        """The result of a step. A finished step is never done again, so a restart replays the results and goes on."""
        with self.lock:
            if name in self.state['done']:
                return self.state['done'][name]
        result = work()
        with self.lock:
            self.state['done'][name] = result
        self.save()
        return result

    def ask_owner(self, key, question, choices, free=None):
        """choices: word -> what it means; free: the word that a text without one of them stands for, if there is one.
        Returns the word and all that the owner said."""
        if key in self.owner['answers']:
            answer = self.owner['answers'][key]['answer']
            self.over()
            first = first_word(answer)
            return first if first in choices else free, answer
        self.state['waiting'] = {'key': key, 'question': question, 'choices': choices, 'free': free}
        self.save()
        self.log('WAITING FOR THE OWNER', question=question, choices=choices)
        raise Waiting(question)

    def over(self):
        """A stop ends the ticket, also if nobody comes to that question again."""
        for key, given in self.owner['answers'].items():
            if ends(given['answer']):
                raise Stopped(f'the owner stopped it at "{key}"')

    def ways(self):
        """How the question that waits can be answered."""
        waiting = self.state['waiting']
        lines = [f'  {word}: {means}' for word, means in waiting['choices'].items()] + ['  stop: the ticket ends here']
        return 'Begin the answer with one of these words:\n' + '\n'.join(lines) + (
            f'\nAny other text means {waiting["free"]}.' if waiting['free'] else '')

    def answer(self, text):
        waiting = self.state.get('waiting')
        if not waiting:
            raise Trouble('nothing is waiting for an answer')
        first = first_word(text)
        if not ends(text) and first not in waiting['choices'] and (first == 'stop' or not waiting['free']):
            raise Trouble(f'this answer is not clear, so the question still waits. {self.ways()}\nTo end the ticket, say only stop.')
        self.owner['answers'][waiting['key']] = {**waiting, 'answer': text, 'at': now()}
        self._write('owner.json', self.owner)
        self.state['waiting'] = None
        self.save()
        self.log('the owner answered', key=waiting['key'], answer=text)

    def allow(self, what, yes=True):
        """Also while the run goes on, which reads it each time that it needs it. A merge needs its pull request."""
        self.owner = self._read('owner.json', self.owner)
        allowed = {*self.owner['allowed'], *what} if yes else {*self.owner['allowed']} - {*what}
        if 'pull_request' not in allowed:
            if yes and 'merge' in what:
                raise Trouble('a merge needs a pull request, so allow both')
            allowed -= {'merge'}
        if yes and 'merge' in what:  # Whoever said no to a merge and allows it again is asked again.
            self.owner['answers'] = {key: given for key, given in self.owner['answers'].items()
                                     if not self._refused(key, given)}
        self.owner['allowed'] = sorted(allowed)
        self._write('owner.json', self.owner)

    def allowed(self):
        """A no to a merge counts until merging is allowed anew, also if nobody comes to that question again."""
        owner = self._read('owner.json', self.owner)
        refused = {'merge'} if any(self._refused(key, given) for key, given in owner['answers'].items()) else set()
        return [one for one in owner['allowed'] if one not in refused]

    @staticmethod
    def _refused(key, given):
        return key.startswith('merge-') and first_word(given['answer']) == 'no'

    def finding(self, item):
        """Add a finding, or bring its line up to date."""
        with self.lock:
            for index, old in enumerate(self.findings):
                if old['id'] == item['id']:
                    self.findings[index] = {**old, **item}
                    break
            else:
                self.findings.append(item)
            self._write('findings.json', self.findings)

    def put_off(self):
        return [f for f in self.findings if f.get('decision') == 'later']

    def told(self, who, answer):
        """The newest lists of a reader: what works differently than before, and which scenarios are met."""
        with self.lock:
            if 'changed' in answer:
                self.state.setdefault('changes', {})[who] = [
                    {**change, 'id': f'changed-{who}-{change["id"]}'} for change in answer['changed']]
            if 'scenarios' in answer:
                self.state.setdefault('scenarios', {})[who] = answer['scenarios']

    def changes(self):
        """What works differently than before the ticket, by intention or not."""
        return [change for changes in self.state.get('changes', {}).values() for change in changes]

    def unmet(self):
        """The scenarios that a last reader does not see met."""
        return sorted({str(s.get('scenario')) for scenarios in self.state.get('scenarios', {}).values()
                       for s in scenarios if s.get('met') is not True})
