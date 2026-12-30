"""The ticket's own copy of the project with its branch, and how that takes in the project's main branch."""
from pathlib import Path
import shlex
import subprocess

from .others import fate
from .record import Trouble
from .settings import NO_HOOKS, newest


class Branch:
    def __init__(self, record, place, job, checks):
        self.record, self.place, self.job, self.checks = record, place, job, checks
        self.name = f'refs/factory/{job.ticket.lower()}'  # In the project's clone, for the commit that is handed over.

    def make(self):
        """A copy without a remote. Every ticket adds to the proof table and the index, so Git keeps the lines of both."""
        job, both = self.job, '\n'.join(f'{path} merge=union' for path in (self.job.settings.proof_table, self.job.settings.index))
        self.place.run(f'rm -rf {job.work} && mkdir -p {job.work} && git init -q {job.repo}', '/', check=True)
        self._hand_over(job.start)
        self.place.run(
            f'git checkout -q -b {job.branch} refs/factory/main && printf "%s\\n" {shlex.quote(both)} >> .git/info/attributes && '
            f'git config user.name "Software Factory" && git config user.email factory@localhost && '
            f'{job.settings.commands["setup"]}', job.repo, check=True)

    def _hand_over(self, commit):
        """A commit with its history, from the project's clone into the copy."""
        for command in (['update-ref', self.name, commit], ['bundle', 'create', '-q', '-', self.name]):
            done = subprocess.run(['git', *NO_HOOKS, '-C', self.job.project, *command], capture_output=True)
            if done.returncode:
                raise Trouble(f'git {command[0]}: {done.stderr.decode(errors="replace")[-400:]}')
        self.place.take('cat > ../main.bundle && git fetch -q ../main.bundle '
                        f'+{self.name}:refs/factory/main && rm ../main.bundle', self.job.repo, done.stdout)

    def newer(self):
        """The newest commit of the main branch, or None if the ticket holds it already or is merged itself."""
        if fate(self.record.folder, self.job.project) == 'merged':
            return None
        commit = newest(Path(self.job.project))[0]
        return commit if commit != self.job.start else None

    def join(self, name, commit):
        """Takes in a commit of the main branch, which is then the one that the ticket is compared with. Returns the files
        that Git could not join and left for an agent."""
        def merge():
            self._hand_over(commit)
            done = self.place.run(
                f'git merge --abort 2> /dev/null; git {" ".join(NO_HOOKS)} merge -q --no-edit '
                f'-m {shlex.quote(f"Take in {self.job.settings.base}")} {commit}', self.job.repo)
            torn = self.checks.git('-c core.quotePath=false diff --name-only --diff-filter=U').splitlines()
            if done.code and not torn:
                raise Trouble(f'{self.job.settings.base} cannot be taken in: {done.text[-600:]}')
            self.record.log(f'{name}: took in {self.job.settings.base}', commit=commit, left_for_an_agent=torn)
            return torn
        torn = self.record.once(f'{name}-joined', merge)
        self.job.start = commit
        self.job.save(self.record.folder / 'job.json')
        return torn
