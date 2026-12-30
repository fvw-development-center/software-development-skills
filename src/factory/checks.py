"""What a program can decide about a commit, without a model."""
import json
from pathlib import Path, PurePosixPath
import re
import shlex

HEADINGS = ('Status', 'Context', 'Decision', 'Alternatives Considered', 'Consequences')


def squeezed(text):
    return re.sub(r'\s+', ' ', text).strip()


def wording(note):
    """The text of a ticket without its head and without links to the documents, which may come at any time."""
    return re.sub(r'^\s*- \[\[.+\]\][ \t]*(?:\n|\Z)', '', re.sub(r'\A---\n.*?\n---\n', '', note, flags=re.S), flags=re.M)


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

    def changed(self, head, since=None, kinds='ACMRTD'):
        return self.git(f'-c core.quotePath=false diff --name-only --no-renames --diff-filter={kinds} '
                        f'{since or self.job.start} {head}').splitlines()

    def code(self, head):
        """The files outside the documents that the ticket changes."""
        return [path for path in self.changed(head) if self.own(path)]

    def own(self, path):
        """Whether two tickets that change this file get in each other's way."""
        return not path.startswith((self.c.docs, self.c.tickets)) and path not in self.c.shared

    def scenarios(self):
        return [name.strip() for name in re.findall(r'^\s*Scenario(?: Outline)?:\s*(.+)$', self.wording(self.job.start), re.M)]

    def wording(self, commit):
        return wording(self.show(commit, self.job.file) or '')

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
        bad = self.rewritten(head)
        return (f'In the ticket only added lines of the form "- [[page]]" are allowed. These were changed or added: {bad[:5]}'
                if bad else None)

    def rewritten(self, head):
        """The lines of the ticket's note that are not as they were, apart from added links and empty lines."""
        old = (self.show(self.job.start, self.job.file) or '').splitlines()
        new = (self.show(head, self.job.file) or '').splitlines()
        left, bad = list(old), []
        for line in new:
            if left and line == left[0]:
                left.pop(0)
            elif not re.fullmatch(r'\s*(- \[\[.+\]\]\s*)?', line):
                bad.append(line)
        if not bad and not left:
            return []
        return [line for line in new if line in bad and line not in old] + [line for line in old if line not in new] \
            or ['the order of its lines']

    def section(self, head):
        """What the proof table says about this ticket."""
        text = self.show(head, self.c.proof_table) or ''
        part = re.search(rf'^##\s+{re.escape(self.job.ticket)}\b.*?$(.*?)(?=^##\s|\Z)', text, re.M | re.S)
        return part[1] if part else ''

    def planned(self, head):
        """The files that the ticket will change, as its design lists them there, without the documents. The overview counts
        while there is none, because only one ticket can design the whole."""
        line = re.search(r'^Files:(.*(?:\n(?!\s*$|\s*\||Files:).+)*)', self.section(head), re.M)
        files = {path.removeprefix('./') for path in re.findall(r'`([^`]+)`', line[1] if line else '')}
        whole = {self.c.overview} if self.show(self.job.start, self.c.overview) is None else set()
        return sorted({*filter(self.own, files)} | whole)

    def own_change(self, head):
        """The ticket's change without its documents, in a form that is the same on another starting commit."""
        without = ' '.join(shlex.quote(f':(exclude){path}') for path in (self.c.docs, self.c.tickets, *self.c.shared))
        return self.git(f'diff {self.job.start} {head} -- . {without} | git patch-id --verbatim').split(' ')[0]

    def rows(self, head):
        """The rows of this ticket in the proof table, by scenario."""
        names, found = self.scenarios(), {}
        for line in self.section(head).splitlines():
            line = squeezed(line)
            # One title can be a part of another one; the row is that of the longest.
            held = [name for name in names if squeezed(name).lower() in line.lower()]
            if line.startswith('|') and held:
                found.setdefault(max(held, key=len), line)
        return {name: found.get(name) for name in names}

    def lost(self, head):
        """What other tickets wrote into the common pages has to stay there."""
        def proofs(commit):
            """Each section, the first cell of each of its rows, and whether that names a test."""
            found, section = set(), ''
            for line in (self.show(commit, self.c.proof_table) or '').splitlines():
                section = squeezed(line[2:]) if line.startswith('## ') else section
                cell = squeezed(line.split('|')[1]).strip('-: ') if line.startswith('|') else ''
                found.add(f'{section}: {cell}' if cell else section)
                if cell and any(re.search(self.c.test_file, path) for path in re.findall(r'`([^`]+)`', line)):
                    found.add(f'{section}: {cell}, with its test')
            return {one for one in found if one and not re.match(rf'{re.escape(self.job.ticket)}\b', one)}

        def links(commit):
            return set(re.findall(r'\[\[[^\]|#]+', self.show(commit, self.c.index) or ''))
        start, there = self.job.start, self.git(f'-c core.quotePath=false ls-tree -r --name-only {head}').splitlines()
        pages = {PurePosixPath(path).stem for path in there}
        sections = sorted(proofs(start) - proofs(head))
        gone = sorted(link for link in links(start) - links(head) if PurePosixPath(link[2:]).name.removesuffix('.md') in pages)
        return [f'{path} has lost what others wrote there: {what}. Put it back.'
                for path, what in ((self.c.proof_table, sections), (self.c.index, gone)) if what]

    def documents(self, head):
        """Faults in the documents that this ticket added."""
        faults, index = self.lost(head), self.show(head, self.c.index) or ''
        for path in self.changed(head, kinds='A'):
            if not (path.startswith(self.c.docs) and path.endswith('.md')):
                continue
            if path != self.c.index and PurePosixPath(path).stem not in index:
                faults.append(f'{path} is not linked from {self.c.index}.')
            if '/adr/' in path:
                # Such as ADR-007 or 0007, and not the year of a date.
                number, folder = re.match(r'[A-Za-z]+-\d+|\d{3,4}(?!-\d\d-)', PurePosixPath(path).name), PurePosixPath(path).parent
                same = number and [one for one in self.git(f'-c core.quotePath=false ls-tree --name-only {head} {shlex.quote(f"{folder}/")}').splitlines()
                                   if one != path and re.match(rf'{number[0]}\b', PurePosixPath(one).name)]
                if same:
                    faults.append(f'{path} has the number of {same[0]}. Give it the next free one, also where it is linked or named.')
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
        files = [path for path in self.planned(head) if path != self.c.overview]
        if not files or any(re.search(r'[*\s]|^/|/$', path) for path in files):
            faults.append(f'{self.c.proof_table} needs under "## {self.job.ticket}" a line that begins with "Files:" and names every '
                          'file outside the documents that the ticket will change or add, each with its whole path in backticks.')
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
        command = self.commands['one_test'].replace('{path}', shlex.quote(path))
        return self.place.run(command, place, minutes=15, name=name)

    def red(self, head, step):
        """New test files must fail on the old code."""
        changed = self.changed(head, kinds='AM')
        tests = [path for path in changed if re.search(self.c.test_file, path)]
        if not tests:
            return 'The change has no tests.'
        support = ' '.join(shlex.quote(path) for path in changed
                           if path in tests or path.startswith(tuple(self.c.test_support)))
        place = self.copy('red', self.job.start)
        self.place.run(f'git checkout -q {head} -- {support}', place, check=True)
        green, failed, unloaded, extended = [], [], [], []
        for path in tests:
            if self.show(self.job.start, path) is not None:
                extended.append(path)
                continue
            done = self.one_test(path, place, f'{step}-red-{Path(path).stem}')
            ran = re.search(self.c.failed_tests, done.text)
            (green if done.code == 0 else failed if ran else unloaded).append(path)
        self.record.state['red'] = {'fail there': failed, 'cannot run there, for example because what they import is new': unloaded,
                                    'were there before and got new cases, which nobody ran on the old code': extended}
        self.record.log(f'{step}: new tests on the old code', tests=len(tests), pass_there=green)
        if not green:
            return None
        return (f'These new test files pass on the old code, so they do not prove the new behaviour: {green}. If they '
                'cover behaviour that was there before, put them in an existing test file.')

    def full(self, head, step):
        """The project's own full check, on a clean copy."""
        done = self.place.run(self.commands['full'], self.copy('full', head), minutes=45, name=f'{step}-full', heavy=True)
        self.record.log(f'{step}: full check', passes=done.code == 0)
        if done.code == 0:
            return None
        return "The project's full check fails on a clean copy of the commit. Its last output:\n" + done.text[-5000:]

    def planted(self, head, step):
        """Small planted bugs in the product files this ticket changed; the fast tests must notice enough of them."""
        files = [path for path in self.changed(head, kinds='AM') if self.plantable(path)]
        if not files:
            return None
        report, output = self.plant(files, self.copy('planted', head), f'{step}-planted')
        if report is None:
            return ('The run with planted bugs did not work with your change, although it did before. That can be a test that '
                    f'fails when this tool runs it, a file that it cannot read, or too little time or memory. Its files: {files}. '
                    f'Its output:\n{output}')
        caught, missed, ignored, _ = report
        planted = caught + len(missed)
        score = round(100 * caught / planted, 2) if planted else None
        self.record.log(f'{step}: planted bugs', score=score, caught=caught, missed=len(missed), ignored=ignored)
        with self.record.lock:
            self.record.state.update(score=score, ignored=ignored)
        if score is None or score >= self.c.min_score:
            return None
        return (f'The fast tests notice {score}% of {planted} planted bugs; {self.c.min_score}% are needed. Add or sharpen '
                'tests where a missed change would be wrong behaviour, and leave the ones that make no real difference. '
                'Missed, as "file:line, kind of change, replacement":\n' + '\n'.join(missed[:80]))

    def plantable(self, path):
        return (path.startswith(tuple(self.c.product)) and not path.startswith(tuple(self.c.not_mutated))
                and bool(re.search(self.c.mutated, path)))

    def plant(self, files, place, name):
        """The report of a run with planted bugs, or None if it did not work, and the end of its output. Such a tool may
        also end with an error because too few bugs were noticed, so that says nothing if every bug has a result."""
        run = self.place.run(self.commands['mutation'].replace('{files}', ','.join(files)), place, minutes=60, name=name, heavy=True)
        report = read_report(self.place.run(f'cat {self.commands["mutation_report"]}', place).out)
        output = run.text[-3000:]
        if report and run.code and (report[3] or not report[0] + len(report[1])):
            missed = '\n'.join(report[1][:80]) or 'none'
            return None, f'{output}\nPlanted bugs without a result: {report[3]}. Missed among the others:\n{missed}'
        return report, output

    def tools(self):
        """Tries the project's commands on the starting commit, so that a wrong one shows now and not after the build.
        Returns what is wrong, or None."""
        place = self.copy('tools', self.job.start)
        for name in ('generate', 'types', 'fast_tests', 'tests'):
            done = self.place.run(self.commands[name], place, minutes=30, name=f'ready-{name}', heavy=True)
            if done.code:
                return f'commands.{name} fails before any change: {done.text[-900:]}'
        listed = [line.split(None, 4) for line in self.git(f'ls-tree -r -l {self.job.start}').splitlines()]
        sizes = {path: int(size) for _, kind, _, size, path in listed if kind == 'blob'}
        tests = sorted((path for path in sizes if re.search(self.c.test_file, path)),
                       key=lambda path: (not re.fullmatch(self.c.new_test, path), sizes[path]))
        if tests:
            done = self.one_test(tests[0], place, 'ready-one_test')
            if done.code:
                return f'commands.one_test fails with {tests[0]} before any change: {done.text[-900:]}'
        # One file is enough to see that the tool works. A very small one may have nothing to change.
        product = sorted((path for path in sizes if self.plantable(path)), key=lambda path: (sizes[path] < 300, sizes[path]))
        if product:
            report, output = self.plant(product[:1], place, 'ready-mutation')
            if report is None:
                return f'commands.mutation leaves no usable commands.mutation_report for {product[0]}: {output[-900:]}'
        return None

    # Facts for the reviewers.

    def facts(self, head, step, design_head):
        changed = [shlex.quote(path) for path in self.changed(head, kinds='MD')
                   if path.startswith(tuple(self.c.test_support))]
        lost = self.git(f'diff -U0 {self.job.start} {head} -- {" ".join(changed)}').splitlines() if changed else []
        removed = '\n'.join(line for line in lost if re.match(r'-|\+\+\+', line))
        done = self.old_tests(head, step)
        moved = [path for path in self.changed(head, since=design_head) if path.startswith(self.c.docs)]
        self.record.log(f'{step}: old tests on the new code', all_pass=done.code == 0)
        result = 'all pass' if done.code == 0 else f'some fail. The end of the output:\n{done.text[-3000:]}'
        state = self.record.state
        score = 'none could be planted' if state.get('score') is None else f'{state["score"]}%'
        red = ''.join(f'\n- {what}: {paths}' for what, paths in state.get('red', {}).items() if paths)
        return ('Facts from the program. Judge whether a case was lost without a reason in the ticket.\n'
                f'The tests that existed before, on the new product: {result}\n'
                f'The test files of this ticket, on the old product:{red or " none"}\n'
                f'Planted bugs that the fast tests notice: {score}. Left out by comments in the code or settings of the tool: '
                f'{state.get("ignored") or 0}\n'
                f'Documents changed since the design was reviewed: {moved or "none"}\n'
                f'Lines removed from existing tests:\n{removed[:12000] or "none"}')

    def old_tests(self, head, step):
        place, folders = self.copy('old-tests', head), tuple(path for path in self.c.test_support if '/' in path)
        for commit, command in ((head, 'rm -f --'), (self.job.start, f'git checkout -q {self.job.start} --')):
            paths = [path for path in self.git(f'-c core.quotePath=false ls-tree -r --name-only {commit}').splitlines()
                     if path.startswith(folders)]
            if paths:
                self.place.run(f'xargs -d "\\n" {command}', place, given='\n'.join(paths), check=True)
        return self.place.run(self.commands['tests'], place, minutes=30, name=f'{step}-old-tests', heavy=True)


def read_report(text):
    """From a mutation report in the common JSON format: how many changes were caught, those that were missed, how many
    were ignored, and how many have no result. None if it is no such report."""
    caught, missed, ignored, without = 0, [], 0, 0
    try:
        for path, found in json.loads(text)['files'].items():
            for bug in found['mutants']:
                if bug['status'] in ('Killed', 'Timeout'):
                    caught += 1
                elif bug['status'] == 'Ignored':
                    ignored += 1
                elif bug['status'] in ('Survived', 'NoCoverage'):
                    unreached = ' (no test reaches it)' if bug['status'] == 'NoCoverage' else ''
                    missed.append(f'{path}:{bug["location"]["start"]["line"]}, {bug.get("mutatorName")}, '
                                  f'{squeezed(bug.get("replacement") or "")[:90]}{unreached}')
                elif bug['status'] != 'CompileError':  # Not a change that could be a product.
                    without += 1
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return caught, missed, ignored, without
