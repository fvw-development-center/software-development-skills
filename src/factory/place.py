"""Where commands run: beside the program, or as the user that writes the code and runs the project's tests."""
from dataclasses import dataclass
from pathlib import Path
import shlex
import subprocess

from .record import Trouble


@dataclass
class Done:
    code: int
    out: str
    err: str

    @property
    def text(self):
        return self.out + self.err


class Place:
    """The project's own code runs only as the writer, who opens neither the records of a run nor the logins."""

    def __init__(self, raw, user=None):
        self.raw, self.user = Path(raw), user

    def command(self, command, cwd, minutes):
        """The time limit is inside, so it also ends what another user runs."""
        script = f'cd {shlex.quote(str(cwd))} || exit 97; export NO_COLOR=1; {command}'
        inner = ['timeout', '-k', '30', str(int(minutes * 60)), 'bash', '-lc', script]
        return ['sudo', '-n', '-H', '-u', self.user, '--', *inner] if self.user else inner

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
