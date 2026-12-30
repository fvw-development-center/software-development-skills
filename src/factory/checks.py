"""What a program can decide about a commit, without a model."""
import json
from pathlib import Path, PurePosixPath
import re
import shlex

from .record import Trouble

HEADINGS = ('Status', 'Context', 'Decision', 'Alternatives Considered', 'Consequences')


def squeezed(text):
    return re.sub(r'\s+', ' ', text).strip()


class Checks:
    """The commits of a ticket. Each method that judges returns what is wrong, or None."""

    def __init__(self, record, place, job):
        self.record, self.place, self.job, self.c = record, place, job, job.settings
        self.commands = job.settings.commands

    # Reading the repository.

    def git(self, command, check=True):
        return self.place.run(f'git {command}', self.job.repo, check=check).out

    def head(self):
        return self.git('rev-parse HEAD').strip()

    def show(self, head, path):
        done = self.place.run(f'git show {head}:{shlex.quote(path)}', self.job.repo)
        return done.out if done.code == 0 else None

    def changed(self, head, since=None, kinds='ACMRD'):
        return self.git(f'-c core.quotePath=false diff --name-only --no-renames --diff-filter={kinds} '
                        f'{since or self.job.start} {head}').splitlines()

    def scenarios(self):
        note = self.show(self.job.start, self.job.file) or ''
        return [name.strip() for name in re.findall(r'^\s*Scenario(?: Outline)?:\s*(.+)$', note, re.M)]

    def copy(self, name, head):
        """A clean copy of a commit, ready to run."""
        path = f'{self.job.work}/tmp/{name}'
        self.place.run(f'rm -rf {path} && mkdir -p {self.job.work}/tmp && git clone -q {self.job.repo} {path} && '
                       f'cd {path} && git checkout -q {head} && {self.commands["setup"]}', self.job.work, check=True)
        return path

    # A commit.

    def committed(self, head):
        if head == self.job.start:
            return 'Nothing is committed.'
        if self.git('branch --show-current').strip() != self.job.branch:
            return f'The commits must be on the branch {self.job.branch}, and it must be checked out.'
        if self.git('status --porcelain').strip():
            return 'The working tree is not clean.'
        if self.place.run(f'git merge-base --is-ancestor {self.job.start} {head}', self.job.repo).code:
            return 'The history was rewritten: the starting commit is no longer part of it.'
        touched = [path for path in self.changed(head) if path.startswith(tuple(self.c.protected))]
        if touched:
            return f'Protected files changed: {touched}. Undo that.'
        lines = self.git(f'diff -U0 {self.job.start} {head} -- {shlex.quote(self.job.file)}').splitlines()
        bad = [line for line in lines if re.match(r'[-+](?![-+]{2} )', line)
               and not re.fullmatch(r'\+(- \[\[.+\]\]\s*|\s*)', line)]
        return f'In the ticket only added link lines are allowed, not this: {bad[:5]}' if bad else None

    def rows(self, head):
        """The rows of this ticket in the proof table, by scenario."""
        text = self.show(head, self.c.proof_table) or ''
        part = re.search(rf'^##\s+{re.escape(self.job.ticket)}\b.*?$(.*?)(?=^##\s|\Z)', text, re.M | re.S)
        lines = [squeezed(line) for line in (part[1] if part else '').splitlines() if line.strip().startswith('|')]
        return {name: next((line for line in lines if squeezed(name).lower() in line.lower()), None)
                for name in self.scenarios()}

    def documents(self, head):
        """Faults in the documents that this ticket added."""
        faults, index = [], self.show(head, self.c.index) or ''
        for path in self.changed(head, kinds='A'):
            if not (path.startswith(self.c.docs) and path.endswith('.md')):
                continue
            if path != self.c.index and PurePosixPath(path).stem not in index:
                faults.append(f'{path} is not linked from {self.c.index}.')
            if '/adr/' in path:
                text = self.show(head, path)
                missing = [name for name in HEADINGS if not re.search(rf'^##\s+{name}\b', text, re.M)]
                if missing:
                    faults.append(f'{path} lacks the headings {missing}.')
        return faults

    def design(self, head, whole_epic):
        fault = self.committed(head)
        if fault:
            return fault
        faults = self.documents(head)
        outside = [path for path in self.changed(head) if not path.startswith(self.c.docs) and path != self.job.file]
        if outside:
            faults.append(f'The design may only change documents, not {outside}.')
        missing = [name for name, row in self.rows(head).items() if not row]
        if missing:
            faults.append(f'{self.c.proof_table} has no row under "## {self.job.ticket}" for these scenarios: {missing}.')
        if whole_epic and self.show(head, self.c.overview) is None:
            faults.append(f'{self.c.overview} is missing.')
        return '\n'.join(faults) or None

    def build(self, head, step, thorough=True):
        """Without thorough it leaves out the planted bugs and the full check, which the commit hook ran."""
        fault = self.committed(head)
        if fault:
            return fault
        faults = self.documents(head)
        for name, row in self.rows(head).items():
            named = [path for path in re.findall(r'`([^`]+)`', row or '') if re.search(self.c.test_file, path)]
            if not named:
                faults.append(f'The proof table names no test file for the scenario "{name}".')
            faults += [f'The proof table names {path}, which does not exist.' for path in named
                       if self.show(head, path) is None]
        if faults:
            return '\n'.join(faults)
        return self.red(head, step) or (thorough and (self.full(head, step) or self.planted(head, step))) or None

    def tests_only(self, before, head):
        """Whether only tests changed, and the table that names them."""
        return all(path.startswith(tuple(self.c.test_support)) or path == self.c.proof_table
                   for path in self.changed(head, since=before))

    def one_test(self, path, place, name):
        command = self.commands['one_test'].format(path=shlex.quote(path))
        return self.place.run(command, place, minutes=15, name=name)

    def red(self, head, step):
        """New test files must fail on the old code."""
        changed = self.changed(head, kinds='AM')
        tests = [path for path in changed if re.search(self.c.test_file, path)]
        if not tests:
            return 'The change has no tests.'
        support = ' '.join(shlex.quote(path) for path in changed if path.startswith(tuple(self.c.test_support)))
        place = self.copy('red', self.job.start)
        self.place.run(f'git checkout -q {head} -- {support}', place, check=True)
        green = [path for path in tests if self.show(self.job.start, path) is None
                 and self.one_test(path, place, f'{step}-red-{Path(path).stem}').code == 0]
        self.record.log(f'{step}: new tests on the old code', tests=len(tests), pass_there=green)
        if not green:
            return None
        return (f'These new test files pass on the old code, so they do not prove the new behaviour: {green}. If they '
                'cover behaviour that was there before, put them in an existing test file.')

    def full(self, head, step):
        """The project's own full check, on a clean copy."""
        done = self.place.run(self.commands['full'], self.copy('full', head), minutes=45, name=f'{step}-full')
        self.record.log(f'{step}: full check', passes=done.code == 0)
        if done.code == 0:
            return None
        return "The project's full check fails on a clean copy of the commit. Its last output:\n" + done.text[-5000:]

    def planted(self, head, step):
        """Small planted bugs in the product files this ticket changed; the fast tests must notice enough of them."""
        files = [path for path in self.changed(head, kinds='AM') if path.startswith(tuple(self.c.product))
                 and not path.startswith(tuple(self.c.not_mutated))]
        if not files:
            return None
        place = self.copy('planted', head)
        run = self.place.run(self.commands['mutation'].format(files=','.join(files)), place, minutes=60,
                             name=f'{step}-planted')
        report = read_report(self.place.run(f'cat {self.commands["mutation_report"]}', place).out)
        if report is None:
            raise Trouble('the run with planted bugs left no report: ' + run.text[-900:])
        caught, missed = report
        planted = caught + len(missed)
        score = round(100 * caught / planted, 2) if planted else 100
        self.record.log(f'{step}: planted bugs', score=score, caught=caught, missed=len(missed))
        with self.record.lock:
            self.record.state['score'] = score
        if score >= self.c.min_score:
            return None
        return (f'The fast tests notice {score}% of {planted} planted bugs; {self.c.min_score}% are needed. Add or sharpen '
                'tests where a missed change would be wrong behaviour, and leave the ones that make no real difference. '
                'Missed, as "file:line, kind of change, replacement":\n' + '\n'.join(missed[:80]))

    # Facts for the reviewers.

    def facts(self, head, step, design_head):
        changed = [shlex.quote(path) for path in self.changed(head, kinds='MD')
                   if path.startswith(tuple(self.c.test_support))]
        lost = self.git(f'diff -U0 {self.job.start} {head} -- {" ".join(changed)}').splitlines() if changed else []
        removed = '\n'.join(line for line in lost if re.match(r'-|\+\+\+', line))
        done = self.old_tests(head, step)
        failed = sorted(set(re.findall(r'^\s*FAIL\s+(.+)$', done.text, re.M)))
        moved = [path for path in self.changed(head, since=design_head) if path.startswith(self.c.docs)]
        self.record.log(f'{step}: old tests on the new code', all_pass=done.code == 0, fail=failed[:10])
        result = 'all pass' if done.code == 0 else f'these fail: {json.dumps(failed)}'
        return ('Facts from the program. Judge whether a case was lost without a reason in the ticket.\n'
                f'The tests that existed before, on the new product: {result}\n'
                f'Documents changed since the design was reviewed: {moved or "none"}\n'
                f'Lines removed from existing tests:\n{removed[:12000] or "none"}')

    def old_tests(self, head, step):
        place = self.copy('old-tests', head)
        roots = ' '.join(sorted({path.split('/')[0] for path in self.c.test_support if '/' in path}))
        self.place.run(f'git rm -rq --cached {roots}; rm -rf {roots}; git checkout -q {self.job.start} -- {roots}', place,
                       check=True)
        return self.place.run(self.commands['tests'], place, minutes=30, name=f'{step}-old-tests')


def read_report(text):
    """Caught and missed changes from a mutation report in the common JSON format."""
    try:
        files = json.loads(text)['files']
    except (ValueError, KeyError, TypeError):
        return None
    caught, missed = 0, []
    for path, found in files.items():
        for bug in found['mutants']:
            if bug['status'] in ('Killed', 'Timeout'):
                caught += 1
            elif bug['status'] in ('Survived', 'NoCoverage'):
                unreached = ' (no test reaches it)' if bug['status'] == 'NoCoverage' else ''
                missed.append(f'{path}:{bug["location"]["start"]["line"]}, {bug.get("mutatorName")}, '
                              f'{squeezed(bug.get("replacement") or "")[:90]}{unreached}')
    return caught, missed
