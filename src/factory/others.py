"""The other tickets of a project: which files each one changes, who waits for whom, and what was merged (ADR-058).

Every run keeps its own claim in its state.json and reads those of the others. One claim is made at a time, so two designs
never miss each other."""
from pathlib import Path
import re
import time

from .publish import run
from .record import MERGED, Record, Trouble, alone
from .settings import git


def fate(folder, project):
    """What becomes of a ticket: it is merged, gone if that will not happen, or open."""
    record = Record(folder)
    if (record.folder / MERGED).exists():
        return 'merged'
    if record.stands()[0] == 'stopped':
        return 'gone'
    link = record.state.get('link')
    said = run('gh', 'pr', 'view', link, '--json', 'state', '--jq', '.state', cwd=project) if link else ''
    if said == 'MERGED':
        (record.folder / MERGED).touch()
    return {'MERGED': 'merged', 'CLOSED': 'gone'}.get(said, 'open')


def named(job):
    """The tickets that this one names under its dependencies."""
    note = git(job.project, 'show', f'{job.start}:{job.file}')
    # The line and what is indented below it.
    lines = re.findall(r'^([ \t]*)[-*]?[ \t]*Dependencies\b[^:\n]*:(.*(?:\n\1[ \t]+\S.*)*)', note, re.M | re.I)
    return {one for _, text in lines for one in re.findall(r'\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+\b', text.upper())} - {job.ticket}


def unmerged(home, job, together):
    """Of the tickets that this one depends on, those that have to be merged first and those without a run here. The first are
    those that were started and are not merged, and those that are to start together with it."""
    folders = {one: home.folder(job.project, one) for one in named(job)}
    ran = {one for one, folder in folders.items() if (folder / 'project').exists() and Record(folder).started()}
    first = {one for one in folders if one in together or one in ran and fate(folders[one], job.project) != 'merged'}
    key = job.ticket.split('-')[0]  # A dependency can also name a decision record, for example.
    return sorted(first), sorted(one for one in folders.keys() - ran - first if one.split('-')[0] == key)


class Others:
    def __init__(self, home, job, record, shown=lambda stands: None):
        self.home, self.job, self.record, self.shown = home, job, record, shown
        self.silent = []  # Those that nobody can merge until the owner allows their pull request.

    def _claims(self):
        for folder, about in self.home.runs():
            if about['project'] == self.job.project and folder != self.record.folder:
                claim = Record(folder).state.get('claim')
                if claim:
                    yield about['ticket'], folder, claim

    def ahead(self, files):
        """Claims these files, and returns who has to be merged first, with the files they share. Those are the tickets that
        build already and those that claimed earlier. Who builds never waits again, so nobody waits in a circle."""
        with alone(self.job.project):
            mine = self.record.state.setdefault('claim', {'at': time.time()})
            mine.update(files=sorted(files), builds=False)
            first = {ticket: sorted(shared) for ticket, folder, other in self._claims()
                     if (shared := {*files} & {*other['files']}) and (other['builds'] or other['at'] < mine['at'])
                     and fate(folder, self.job.project) == 'open'}
            mine['builds'] = not first
            self.record.save()
            self.silent = [ticket for ticket, folder, _ in self._claims() if ticket in first
                           and Record(folder).state.get('ended') and not Record(folder).state.get('link')]
        return first

    def wait(self, files, pause=60):
        """Until these files are free. Returns the tickets that it waited for."""
        waited, told = set(), None
        while True:
            try:
                first, why = self.ahead(files), None
            except Trouble as trouble:  # Such as GitHub, which may answer again in a while.
                first, why = {one: [] for one in self.record.state.get('waits', ())}, str(trouble)
                if not first:
                    raise
            if (first, why) != told and first:
                self.record.log('waits until these are merged', tickets=first, trouble=why,
                                finished_but_without_a_pull_request=self.silent)
            told = first, why
            self.record.state['waits'] = sorted(first)
            self.record.save()
            self.shown(self.record.stands()[0])
            if not first:
                return sorted(waited)
            waited |= first.keys()
            began = time.monotonic()
            time.sleep(pause)
            self.record.rest(time.monotonic() - began)

    def hold(self, files):
        """What a ticket really changed, beside what its design said."""
        with alone(self.job.project):
            mine = self.record.state['claim']
            mine['files'] = sorted({*mine['files'], *files})
            self.record.save()
