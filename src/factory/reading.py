"""What the agents that only read see of a ticket: files of their own, without Git."""
import io
import shutil
import tarfile

from .record import Trouble


class Reading:
    """The files at a commit; BEFORE/, the product as it was; CHANGE.patch, everything the ticket changed; and FIX.patch,
    what changed since the readers last looked."""

    def __init__(self, folder, place, checks, job):
        self.folder, self.place, self.checks, self.job = folder, place, checks, job

    def show(self, head, since=None):
        shutil.rmtree(self.folder, ignore_errors=True)
        self.unpack(head, self.folder)
        start, held = self.job.start, self.checks.wording(self.job.first)
        if held.split() != self.checks.wording(start).split():  # The owner wants it held to the text that it began with.
            (self.folder / self.job.file).write_text(held)
        if head != start:
            old = [path for path in self.job.settings.product
                   if self.checks.git(f'ls-tree {start} {path.rstrip("/")}').strip()]
            if old:
                self.unpack(start, self.folder / 'BEFORE', old)
        for name, first in (('CHANGE.patch', start), ('FIX.patch', since)):
            patch = self.checks.git(f'diff {first} {head}') if first else ''
            if patch:
                (self.folder / name).write_text(patch)

    def unpack(self, head, target, paths=()):
        target.mkdir(parents=True)
        packed = self.place.output(f'git archive {head} {" ".join(paths)}', self.job.repo)
        with tarfile.open(fileobj=io.BytesIO(packed)) as archive:
            try:
                # The filter refuses a link that leads out of the folder, to a login or to the records of the run.
                archive.extractall(target, filter='data')
            except tarfile.TarError as unsafe:
                raise Trouble(f'the files at {head[:12]} cannot be shown to the reviewers: {unsafe}') from None
