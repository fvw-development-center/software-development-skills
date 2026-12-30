"""The line for what needs the whole machine: full test suites and planted bugs, of all tickets together (ADR-058)."""
from contextlib import contextmanager, suppress
import fcntl
import os
from pathlib import Path
import threading
import time

PROCESSORS, MEMORY = 4, 4 * 2 ** 30     # what one of them should have for itself


def limits(control=Path('/sys/fs/cgroup')):
    """The processors and the memory that this container may use, or else those of the machine."""
    processors = len(os.sched_getaffinity(0))
    memory = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
    with suppress(OSError, ValueError):  # Without a limit it says max.
        most, period = (control / 'cpu.max').read_text().split()
        processors = min(processors, int(most) / int(period))
    with suppress(OSError, ValueError):
        memory = min(memory, int((control / 'memory.max').read_text()))
    return processors, memory


def places():
    """How many run at the same time."""
    processors, memory = limits()
    return max(1, int(min(processors / PROCESSORS, memory / MEMORY)))


class Line:
    def __init__(self, folder, record):
        self.folder, self.record = Path(folder), record
        self.lock, self.holding, self.counted = threading.Lock(), 0, 0

    def _free(self):
        """A place that nobody holds. It is free again when its file is closed, also if the program is cut off."""
        for number in range(places()):
            held = os.open(self.folder / f'place-{number + 1}', os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return held
            except OSError:
                os.close(held)
        return None

    @contextmanager
    def turn(self, pause=1):
        self.folder.mkdir(parents=True, exist_ok=True)
        held = self._free()
        if held is None:
            self.record.log('waits in line for the full checks')
            while held is None:
                began, own = time.monotonic(), self.holding
                time.sleep(pause)
                held = self._free()
                with self.lock:  # Several proofs of one ticket can wait at once, also for each other.
                    now = time.monotonic()
                    if not own:
                        self.record.rest(max(0, now - max(began, self.counted)))
                    self.counted = now
        with self.lock:
            self.holding += 1
        try:
            yield
        finally:
            with self.lock:
                self.holding -= 1
            os.close(held)
