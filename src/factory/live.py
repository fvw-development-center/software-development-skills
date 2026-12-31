"""Agents in panes of Herdr, which the owner can talk to while they work (ADR-061).

An agent is a process that gets its message when it starts. It writes into a file when somebody types to it and when its turn
has ended, with its answer, so nothing here reads a screen. While the owner talks with it, the ticket waits. Afterwards it
stays open for a while, answers, and changes nothing. Without a pane the message goes to a process that nobody sees."""
from contextlib import suppress
from dataclasses import dataclass, field, replace
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time

from .harness import LIVE, Said
from .place import lives
from .record import Trouble
from .trust import trust

STARTS = 90         # seconds until an agent has to begin; one that does not may show a question that nobody expects
QUIET = 10 * 60     # seconds without a word between the owner and an agent, after which it goes on with its task
STAYS = 10 * 60     # seconds that it stays open after its turn, or after the last word with it
KEEPS = 4           # so many agents of a ticket stay open after their turn, the last ones; each takes a few hundred MB
LOOK = 0.3
CUT = ('You were cut off while you worked on this. Look at what is already there and go on from that point. Do all that the task '
       'asks for, and end the way it asks for.')
STOPPED = 'the ticket does not go on'
GO_ON = ('The owner of the project talked with you and has written nothing for a while. Go on with your task from where you left '
         'it, keep to what they told you, and end the way the task asks for.')


def _more(used, spent):
    return {name: used.get(name, 0) + spent.get(name, 0) for name in {*used, *spent}}


@dataclass
class Room:
    """One process of an agent, with its pane and the folder that it reports to."""
    name: str
    folder: Path
    harness: object
    message: object
    place: object
    tab: object = None
    began: float = field(default_factory=time.time)
    read: int = 0
    counted: set = field(default_factory=set)  # what its harness has reported already
    busy: bool = True
    last: float = field(default_factory=time.monotonic)
    process: tuple = ()         # its number and when it started
    begun: bool = False
    lines: list = field(default_factory=list)   # read, but not looked at yet

    def there(self):
        if not self.process:
            try:
                number = (self.folder / 'pid').read_text().strip()
            except FileNotFoundError:
                return False
            if not number.isdigit():
                return True  # Not yet.
            self.process = int(number), lives(number)
        return bool(self.process[1]) and lives(self.process[0]) == self.process[1]

    def next(self):
        """What it reported, one at a time, or None. The last line may still be on its way."""
        while True:
            if not self.lines:
                with (self.folder / 'signals').open('rb') as file:
                    file.seek(self.read)
                    new = file.read()
                whole = new[:new.rfind(b'\n') + 1]
                self.read += len(whole)
                self.lines = [line for line in whole.split(b'\n') if line.strip()]
                if not self.lines:
                    return None
            event = None
            with suppress(ValueError, LookupError, TypeError, AttributeError):  # Something else that was written there.
                event = self.harness.event(json.loads(self.lines.pop(0)), self)
                self.begun = True
            if event:
                self.busy, self.last = event['kind'] == 'told', time.monotonic()
                return event


class Live:
    def __init__(self, record, panes):
        self.record, self.panes = record, panes
        self.rooms, self.staying = [], {}   # every room that is open, and those whose turn is over
        self.lock, self.watcher, self.closed = threading.RLock(), None, False

    def turn(self, name, message, place, enough, alone):
        """The answer to one message. enough says whether a text is what the task asks for; alone answers without a pane."""
        self._leave(message.session)
        used, cuts, given = {}, 0, message
        while True:
            room = self._open(name, given, place)
            if not room:
                return self._alone(alone, given, used)
            keep = False
            try:
                said, why, spent = self._until_ended(room, enough)
                keep = bool(said) and not said.code
            finally:
                if not keep:
                    self._close(room)
            if not room.begun:
                self.record.log(f'{name} did not begin in its pane, so it works without one')
                return self._alone(alone, given, used)
            used = _more(used, spent)
            if said:
                if keep:
                    self._stay(room)
                return replace(said, used=used)
            cuts += why == CUT
            if cuts > 2:
                return Said(1, '', 'its process or its pane was closed again and again', used)
            given = replace(message, text=why if self._known(message, place) else message.text)

    @staticmethod
    def _known(message, place):
        return LIVE[message.harness].known(message, place)

    @staticmethod
    def _alone(alone, message, used):
        said = alone(message)
        return replace(said, used=_more(used, said.used))

    def _open(self, name, message, place):
        if self.closed:
            raise Trouble(STOPPED)
        if not self.panes.first:
            return None
        kept = None if place.user else place.raw / 'agents'  # The writer does not open the records of a run.
        if kept:
            kept.mkdir(parents=True, exist_ok=True)
        room = Room(name, Path(tempfile.mkdtemp(prefix='software-factory-agent-', dir=kept)), LIVE[message.harness], message, place)
        self.rooms.append(room)  # From here on a stop finds it, also while it starts.
        try:
            self._furnish(room, kept)
            room.tab = self.panes.open(name, f'exec bash {room.folder}/start.sh')
            if self.closed:
                raise Trouble(STOPPED)
        except BaseException:
            self._close(room)
            raise
        if not room.tab:
            self._close(room)
            return None
        self.panes.state(room.tab, message.harness, True)
        return room

    @staticmethod
    def _furnish(room, kept):
        folder, message, place = room.folder, room.message, room.place
        for one in ('signals', 'pid', 'message.md'):
            (folder / one).write_text(message.text if one == 'message.md' else '')
        if place.user:  # The writer reports from another user, and the folder stays the program's.
            folder.chmod(0o755)
            for one in ('signals', 'pid'):
                (folder / one).chmod(0o666)
        elif message.harness == 'claude':
            trust(message.cwd, *map(str, message.sees), str(kept))
        (folder / 'start.sh').write_text(place.start(room.harness.command(message, folder, place), message.cwd, folder,
                                                     {**message.env, 'FACTORY_ROOM': str(folder)}, room.harness.login()))

    def _until_ended(self, room, enough):
        """What it said, or None and why it has to go on: it did not begin or was cut off, or the owner stopped writing. And what
        it used."""
        ended, talked, worked, looked, used = None, False, 0, time.monotonic(), {}
        while True:
            there = room.there()  # Before the look at its file, which holds its last words if it is gone.
            while event := room.next():
                self.panes.state(room.tab, room.message.harness, room.busy)
                if event['kind'] == 'told':
                    ended, talked = None, True
                    self._heard(room, event['text'])
                    continue
                ended, talked, used = event, talked or event['stopped'], _more(used, event['used'])
                if event['stopped']:
                    continue  # What it had said until then is not its answer.
                if not talked or ended['fault'] or enough(ended['text']):  # What was typed after that comes too late for it.
                    (room.folder / 'over').touch()
                    return Said(int(bool(ended['fault'])), '' if ended['fault'] else ended['text'], ended['fault']), None, used
            if not there or not room.begun and time.monotonic() - room.last > STARTS:
                return None, CUT, used
            if ended and time.monotonic() - room.last > QUIET:
                return None, GO_ON, used
            time.sleep(LOOK)
            passed, looked = time.monotonic() - looked, time.monotonic()
            worked += 0 if ended else passed  # The time in which the owner reads and writes does not count.
            if worked > room.message.minutes * 60:
                raise Trouble(f'{room.message.model} did not end after {room.message.minutes} minutes')

    def _heard(self, room, text):
        """The orchestrator of the ticket hears it too, with its next decision, and where it was said."""
        self.record.log(f'the owner talks with {room.name}', said=text[:2000])
        self.record.hear(f'Written in the pane of "{room.name}", to that agent: {text}')

    # After its turn.

    def _stay(self, room):
        with self.lock:
            self.staying[room.message.session] = room
            self.panes.done(room.tab, room.name)
            self._leave_few()
            if not self.watcher:
                self.watcher = threading.Thread(target=self._watch, daemon=True)
                self.watcher.start()

    def _leave_few(self):
        for session, room in [*self.staying.items()][:-KEEPS]:
            self._look(room)
            if not room.busy:  # One that the owner talks with stays until it has answered.
                del self.staying[session]
                self._close(room)

    def _watch(self):
        while not self.closed:
            time.sleep(LOOK)
            with self.lock:
                self._leave_few()
                for session, room in [*self.staying.items()]:
                    self._look(room)
                    if not room.there() or time.monotonic() - room.last > (room.message.minutes * 60 if room.busy else STAYS):
                        del self.staying[session]
                        self._close(room)

    def _look(self, room):
        while event := room.next():
            if event['kind'] == 'told':
                self._heard(room, event['text'])
            self.panes.state(room.tab, room.message.harness, room.busy)

    def _leave(self, session):
        """The agent of this conversation gets its next message, after it has finished an answer to the owner."""
        with self.lock:
            room = self.staying.pop(session, None)
        if room:
            self._look(room)
            while room.busy and room.there() and time.monotonic() - room.last < QUIET:
                self._look(room)
                time.sleep(LOOK)
            self._close(room)

    def _close(self, room):
        gone = room.folder.with_name(f'{room.folder.name}-gone')
        with suppress(OSError):
            room.folder.rename(gone)  # One that only starts now does not find it, and ends.
            room.folder = gone
        if room.there() and room.process:
            room.place.end(room.process[0])
        if room.tab:
            self.panes.close(room.tab)
        shutil.rmtree(room.folder, ignore_errors=True)
        with suppress(ValueError):
            self.rooms.remove(room)

    def close(self):
        """All of them, also those at work. No other one opens."""
        self.closed = True
        held = self.lock.acquire(timeout=5)  # A stop can come while this thread holds the records that the watcher waits for.
        self.staying.clear()
        if held:
            self.lock.release()
        for room in [*self.rooms]:
            self._close(room)
