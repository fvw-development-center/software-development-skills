"""Where commands run: beside the program, or as the user that writes the code and runs the project's tests."""
from contextlib import suppress
from dataclasses import dataclass
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import threading
import time

from .record import Trouble


@dataclass
class Done:
    code: int
    out: str
    err: str

    @property
    def text(self):
        return self.out + self.err


def below(process):
    """Every process that comes from one, whoever runs it."""
    parents = {}
    for stat in Path('/proc').glob('[0-9]*/stat'):
        with suppress(OSError):
            state, parent = stat.read_text().rpartition(')')[2].split()[:2]
            if state != 'Z':  # One that has ended, and that nobody has asked about yet.
                parents[int(stat.parent.name)] = int(parent)
    found, new = set(), {process}
    while new := {one for one, parent in parents.items() if parent in new} - found:
        found |= new
    return found


class Place:
    """The project's own code runs only as the writer, who opens neither the records of a run nor the logins."""

    def __init__(self, raw, user=None):
        self.raw, self.user = Path(raw), user

    def command(self, command, cwd, minutes, env=()):
        """The time limit is inside, so it also ends what another user runs. Everybody on this machine can read env there."""
        script = f'cd {shlex.quote(str(cwd))} || exit 97; export NO_COLOR=1; {command}'
        inner = ['timeout', '-k', '30', str(int(minutes * 60)), 'bash', '-lc', script]
        return ['sudo', '-n', '-H', '-u', self.user, '--', 'env', *env, *inner] if self.user else inner

    def run(self, command, cwd, given='', minutes=60, name=None, check=False):
        """Run a shell command. name keeps its output with the run; check makes a failure the program's trouble."""
        try:
            done = subprocess.run(self.command(command, cwd, minutes), input=given, text=True, capture_output=True,
                                  errors='replace', timeout=minutes * 60 + 120)
        except subprocess.TimeoutExpired:
            raise Trouble(f'no end after {minutes} minutes: {command[:120]}') from None
        if name:
            self.raw.mkdir(parents=True, exist_ok=True)
            (self.raw / f'{name}.log').write_text(
                f'{done.stdout}\n[stderr]\n{done.stderr}\n[exit {done.returncode}]\n')
        if check and done.returncode:
            raise Trouble(f'exit {done.returncode} from {command[:160]}: {(done.stdout + done.stderr)[-900:]}')
        return Done(done.returncode, done.stdout, done.stderr)

    def follow(self, command, cwd, line, given='', minutes=60, env=None):
        """Run a shell command and hand on each line that it prints when it comes. What it runs beside itself may hold its
        output open, so nothing waits long for the end of that."""
        env = env or {}
        with tempfile.TemporaryFile('w+') as asked, tempfile.TemporaryFile('w+', errors='replace') as err:
            asked.write(given)
            asked.seek(0)
            process = subprocess.Popen(
                self.command(command, cwd, minutes, [f'{name}={value}' for name, value in env.items()]), stdin=asked,
                stdout=subprocess.PIPE, stderr=err, text=True, errors='replace', env={**os.environ, **({} if self.user else env)})

            def read():
                for one in process.stdout:
                    line(one)
            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            try:
                code = process.wait(minutes * 60 + 120)
            except subprocess.TimeoutExpired:
                raise Trouble(f'no end after {minutes} minutes: {command[:120]}') from None
            reader.join(2)
            err.seek(0)
            return Done(code, '', err.read())

    def end_all(self):
        """End the agents and commands that this program started."""
        for how, patience in (('TERM', 5), ('KILL', 1)):
            until = time.monotonic() + patience
            asked = ['sh', '-c', f'kill -s {how} "$@" 2> /dev/null', 'sh', *map(str, below(os.getpid()))]
            for command in (asked, ['sudo', '-n', '-u', self.user, '--', *asked]) if self.user else (asked,):
                subprocess.run(command, capture_output=True)
            while below(os.getpid()) and time.monotonic() < until:
                time.sleep(0.05)

    def output(self, command, cwd):
        """The bytes a command prints."""
        done = subprocess.run(self.command(command, cwd, 10), capture_output=True)
        if done.returncode:
            raise Trouble(f'exit {done.returncode} from {command[:160]}: {done.stderr.decode(errors="replace")[-500:]}')
        return done.stdout

    def take(self, command, cwd, given):
        """Hand bytes to a command."""
        done = subprocess.run(self.command(command, cwd, 10), input=given, capture_output=True)
        if done.returncode:
            raise Trouble(f'exit {done.returncode} from {command[:160]}: {done.stderr.decode(errors="replace")[-500:]}')
