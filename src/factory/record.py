"""What a run keeps: state.json, log.jsonl, findings.json, owner.json, said.jsonl and report.md. Nothing else outlives it."""
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import threading
import time


class Waiting(Exception):
    """The run needs the owner. It goes on from here after the answer."""


class Stopped(Exception):
    """The owner ended the run."""


class Trouble(Exception):
    """Something outside the ticket broke: a tool, the container, a model service.

    Running again goes on from the last finished step."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def first_word(text):
    return (text.strip().lower().split() or [''])[0].strip('.,:;')


class Record:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.state = self._read('state.json', {'done': {}, 'sessions': {}, 'tokens': {}, 'minutes': 0})
        self.findings = self._read('findings.json', [])
        self.owner = self._read('owner.json', {'answers': {}, 'allowed': []})
        self.since = None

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
        try:
            fcntl.flock(self.held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Trouble('this run is already going on in another process') from None
        self.since = time.time()

    def end(self):
        if self.since:
            self.save()
            self.since = None
            self.held.close()

    def minutes(self):
        return self.state['minutes'] + ((time.time() - self.since) / 60 if self.since else 0)

    def save(self):
        with self.lock:
            if self.since:
                self.state['minutes'], self.since = self.minutes(), time.time()
            self._write('state.json', self.state)

    def log(self, step, **more):
        with self.lock:
            line = {'at': now(), 'minute': round(self.minutes(), 1), 'step': step, **more}
            self._append('log.jsonl', line)
            print(json.dumps(line, ensure_ascii=False)[:400], flush=True)

    def lines(self, name='log.jsonl'):
        path = self.folder / name
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []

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

    def ask_owner(self, key, question, choices):
        if key in self.owner['answers']:
            answer = self.owner['answers'][key]['answer']
            if first_word(answer) == 'stop':
                raise Stopped(f'the owner stopped it at "{key}"')
            return answer
        self.state['waiting'] = {'key': key, 'question': question, 'choices': choices}
        self.save()
        self.log('WAITING FOR THE OWNER', question=question, choices=choices)
        raise Waiting(question)

    def answer(self, text):
        waiting = self.state.get('waiting')
        if not waiting:
            raise Trouble('nothing is waiting for an answer')
        self.owner['answers'][waiting['key']] = {**waiting, 'answer': text, 'at': now()}
        self._write('owner.json', self.owner)
        self.state['waiting'] = None
        self.save()
        self.log('the owner answered', key=waiting['key'], answer=text)

    def allow(self, what):
        self.owner['allowed'] = sorted({*self.owner['allowed'], *what})
        self._write('owner.json', self.owner)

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

    def changes(self, items=()):
        """What works differently than before the ticket, by intention or not, as the reader of the old behaviour told."""
        with self.lock:
            known = self.state.setdefault('changes', {})
            known.update({item['id']: item for item in items})
            return list(known.values())
