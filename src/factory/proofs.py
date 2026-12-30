"""Running the proof of a finding: does it show the problem?"""
from concurrent.futures import ThreadPoolExecutor
import re

from .checks import squeezed


def proper(proof):
    """Whether what an agent gave as a proof can be run at all: an object, or nothing."""
    return not proof or isinstance(proof, dict) and all(isinstance(value, str) for value in proof.values())


def kind_of(finding):
    return (finding.get('proof') or {}).get('kind')


class Proofs:
    """A proof is a test that fails on the product, a change of the product that all tests miss, or a quoted text."""

    def __init__(self, record, place, job, checks):
        self.record, self.place, self.job, self.checks = record, place, job, checks
        self.c, self.commands = job.settings, job.settings.commands

    def run(self, findings, head, step, again=False):
        """Each proof on a clean copy, a few at a time. Returns id -> (whether it holds, output); None is one that could not
        be run. again: after a correction, whose tests may have taken the name of the proof's file."""
        quotes = [f for f in findings if kind_of(f) == 'quote']
        runs = [f for f in findings if kind_of(f) != 'quote']
        result = {f['id']: self.quoted(f['proof'], head) for f in quotes}
        lanes = min(len(runs), self.c.limits['proofs_at_once'])

        def lane(number):
            place = self.checks.copy(f'proof-{number}', head)
            return {f['id']: self.one(f.get('proof') or {}, place, head, f'{step}-{f["id"]}', again)
                    for f in runs[number::lanes]}
        if lanes:
            with ThreadPoolExecutor(lanes) as pool:
                for part in pool.map(lane, range(lanes)):
                    result.update(part)
        if not again:
            self.on_the_old_code(runs, result, step)
        for f in findings:
            self.record.log(f'{step}: proof', id=f['id'], kind=kind_of(f), holds=result[f['id']][0], title=f.get('title'))
        return result

    def on_the_old_code(self, runs, result, step):
        """What is said to have worked before: the same test on the code before the ticket."""
        lost = [f for f in runs if f.get('as_before') and kind_of(f) == 'test' and result[f['id']][0]]
        if not lost:
            return
        place = self.checks.copy('proof-before', self.job.start)
        for f in lost:
            fails, output = self.one(f['proof'], place, self.job.start, f'{step}-{f["id"]}-before')
            said = output[-900:] if fails is False else 'it fails there too, so the ticket did not cause it.' if fails \
                else f'it cannot run there, so it compares nothing. Use only what both have.\n{output[-900:]}'
            holds = fails is False or not f.get('worked')  # Otherwise the comparison only tells the checker more.
            result[f['id']] = holds, f'{result[f["id"]][1]}\n\nThe same test on the code before this ticket: {said}'

    def quoted(self, proof, head):
        path, content = str(proof.get('path') or ''), squeezed(str(proof.get('content') or ''))
        text = self.checks.show(head, path.split(':')[0]) if path else None
        if text is None:
            return False, f'There is no file {path!r}.'
        if len(content) < 12:
            return False, 'Quote the complete sentence.'

        def plain(s):
            return re.sub(r'[*_`]', '', squeezed(s)).lower()
        return (True, 'The text is there.') if plain(content) in plain(text) else (False, f'That text is not in {path}.')

    def one(self, proof, place, head, label, again=False):
        content = str(proof.get('content') or '')
        self.place.run(f'git checkout -q -f {head} && git clean -qfd && {self.commands["generate"]}', place, check=True)
        if proof.get('kind') == 'test':
            return self.failing_test(str(proof.get('path') or ''), content, place, label, again)
        if proof.get('kind') == 'mutant':
            return self.missed_change(content if content.endswith('\n') else content + '\n', place, label)
        return None, 'No proof was given.'

    def failing_test(self, path, content, place, label, again):
        if not re.fullmatch(self.c.new_test, path):
            return None, f'The path must match {self.c.new_test}.'
        if not again and self.place.run(f'test -e {path}', place).code == 0:
            return None, 'That test file exists already; use a new name.'
        self.place.run(f'mkdir -p "$(dirname {path})" && cat > {path}', place, given=content, check=True)
        run = self.checks.one_test(path, place, label)
        # A failed assertion counts; a file that cannot be loaded or holds no test does not.
        holds = False if run.code == 0 else True if re.search(self.c.failed_tests, run.text) else None
        return holds, run.text[-3000:]

    def missed_change(self, content, place, label):
        listed = self.place.run('git apply --recount --numstat -', place, given=content)
        paths = [line.split('\t')[-1] for line in listed.out.splitlines()]
        if listed.code or not paths:
            return None, 'git apply cannot read the diff: ' + listed.err[-1200:]
        if not all(path.startswith(tuple(self.c.product)) for path in paths):
            return None, f'The diff may change only {self.c.product}, not {paths}.'
        applied = self.place.run('git apply --recount --whitespace=nowarn -', place, given=content)
        if applied.code:
            return None, 'git apply refused the diff: ' + applied.err[-1500:]
        for command in ('types', 'fast_tests', 'tests'):
            run = self.place.run(self.commands[command], place, minutes=20, name=f'{label}-{command}', heavy=command != 'types')
            if run.code in (124, 137):
                return None, f'{command} had no end with this change. ' + run.text[-1200:]
            if run.code:
                noticed = 'The changed product does not pass the type check: ' if command == 'types' \
                    else 'The tests notice this change: '
                return False, noticed + run.text[-2500:]
        return True, 'All tests pass with this change.'
