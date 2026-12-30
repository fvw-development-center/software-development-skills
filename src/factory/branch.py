"""The ticket's own copy of the project with its branch, and how that takes in the project's main branch."""
from pathlib import Path
import shlex
import subprocess

from .checks import wording
from .others import fate
from .record import Trouble
from .settings import NO_HOOKS, git, newest


class Branch:
    def __init__(self, record, place, job, checks):
        self.record, self.place, self.job, self.checks = record, place, job, checks
        self.name = f'refs/factory/{job.ticket.lower()}'  # In the project's clone, for the commit that is handed over.

    def make(self):
        """A copy without a remote. To some files every ticket adds lines, so Git keeps those of both sides."""
        job, c = self.job, self.job.settings
        both = '\n'.join(f'{path} merge=union' for path in (c.proof_table, c.index, *c.shared))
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

    def newer(self, files=None):
        """The newest commit of the main branch, or None if the ticket holds it already or is merged itself; with files, also
        None if neither one of them nor the ticket's text has changed there."""
        if fate(self.record.folder, self.job.project) == 'merged':
            return None
        commit = newest(Path(self.job.project))[0]
        if commit == self.job.start:
            return None
        changed = git(self.job.project, '-c', 'core.quotePath=false', 'diff', '--name-only', '--no-renames', self.job.start, commit)
        if self.job.file in git(self.job.project, '-c', 'core.quotePath=false', 'diff', '--name-only', '--no-renames', '--diff-filter=D',
                                self.job.start, commit).splitlines():
            raise Trouble(f'{self.job.file} is not on {self.job.settings.base} any more. Give it its old name again, or give the run up')
        if files is None or {*files} & {*changed.splitlines()}:
            return commit
        before, now = (wording(git(self.job.project, 'show', f'{one}:{self.job.file}')).split() for one in (self.job.start, commit))
        return commit if before != now else None

    def _another_text(self, commit):
        """Whether the ticket says something else there. If so, only the owner can say that the run goes on with it."""
        self._hand_over(commit)
        if self.checks.wording(self.job.start).split() == self.checks.wording(commit).split():
            return False
        self.record.ask_owner(
            f'text-{commit[:12]}', f'The text of {self.job.ticket} has changed on {self.job.settings.base}, and what this run made '
            'so far follows the old one. Should the run go on with the new text?',
            {'yes': 'it goes on, and what is there already is corrected where the new text asks for something else. To begin '
                    'anew, say stop and give the run up'})
        return True

    def join(self, name, commit):
        """Takes in a commit of the main branch, which is then the one that the ticket is compared with. Returns what an
        agent has to know and do about it, or nothing if Git did everything."""
        another = self.record.once(f'{name}-text', lambda: self._another_text(commit))

        def merge():
            self._hand_over(commit)
            done = self.place.run(
                f'git merge --abort 2> /dev/null; git {" ".join(NO_HOOKS)} merge -q --no-edit '
                f'-m {shlex.quote(f"Take in {self.job.settings.base}")} {commit}', self.job.repo)
            torn = self.checks.git('-c core.quotePath=false diff --name-only --diff-filter=U').splitlines()
            if done.code and not torn:
                raise Trouble(f'{self.job.settings.base} cannot be taken in: {done.text[-600:]}')
            # The others may need more to be installed than before. With files that are not joined this can fail.
            again = self.place.run(' && '.join(self.job.settings.commands[one] for one in ('setup', 'generate')), self.job.repo)
            self.record.log(f'{name}: took in {self.job.settings.base}', commit=commit, left_for_an_agent=torn,
                            setup_failed='' if again.code == 0 else again.text[-300:])
            return torn
        torn = self.record.once(f'{name}-joined', merge)
        self.job.start = commit
        self.job.save(self.record.folder / 'job.json')
        return (f' Git could not join these files and left both versions in them, in a merge that is not finished: {", ".join(torn)}. '
                'Join them so that what each side wants still holds, and commit that merge.' if torn else '') + (
                    f' The text of your ticket, {self.job.file}, has changed too, and the new one counts. Read it again, and correct '
                    'whatever it asks for differently now.' if another else '')
