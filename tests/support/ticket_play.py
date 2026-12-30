"""A small made-up project and stand-ins for the agents, to play a whole ticket without a model or a container."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from factory.harness import HARNESSES, Said
from factory.settings import Home, open_job
from factory.ticket import Ticket

ADR = ('# ADR-001\n\n## Status\nAccepted\n## Context\nc\n## Decision\nHalving rounds down.\n'
       '## Alternatives Considered\na\n## Consequences\nIt costs half a unit.\n')
# Plants one bug at a time and leaves a report in the common format of mutation testing.
MUTATE = '''import json, re, shutil, subprocess, sys
files = {}
for path in sys.argv[1].split(','):
    text, found = open(path).read(), []
    for m in re.finditer(r'//|\\+|==', text):
        new = {'//': '*', '+': '-', '==': '!='}[m[0]]
        open(path, 'w').write(text[:m.start()] + new + text[m.end():])
        shutil.rmtree('src/__pycache__', True)  # A change of the same length in one second would run the old bytecode.
        dead = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'test/unit', '-t', '.'],
                              capture_output=True).returncode
        found.append({'status': 'Killed' if dead else 'Survived', 'mutatorName': 'Operator', 'replacement': new,
                      'location': {'start': {'line': text[:m.start()].count(chr(10)) + 1}}})
    open(path, 'w').write(text)
    files[path] = {'mutants': found}
json.dump({'files': files}, open('report.json', 'w'))
'''
OLD = ('import unittest\nfrom src.math import add\nclass T(unittest.TestCase):\n'
       '    def test_add(self): self.assertEqual(add(1, 2), 3)\n')
NEW = ('import unittest\nfrom src.half import half\nclass T(unittest.TestCase):\n'
       '    def test_half(self): self.assertEqual(half(9), 4)\n')
MINUS = NEW + '    def test_minus(self): self.assertEqual(half(-1), 0)\n'
GOOD = 'def half(n):\n    if n == 0: return 0\n    return n // 2\n'
TABLE = ('# Proof\n\n## TOY-T-001\n\n| Scenario | How | Level | Refuses | Test |\n|---|---|---|---|---|\n'
         '| Halve a number | call it | unit | rounding up | %s |\n\n'
         'Files: `src/half.py`,\n`test/unit/test_half.py`\n')
NOTE = '# TOY-T-001: Halve numbers\n\nScenario: Halve a number\nGiven 9 Then 4\n\n## Architecture References\n'
SETTINGS = {
    'docs': 'docs/', 'tickets': 'tickets/', 'product': ['src/'], 'test_support': ['test/'], 'test_file': r'test_\w+\.py$',
    'new_test': r'test/(unit/)?test_\w+\.py', 'failed_tests': r'FAILED \(failures', 'proof_example': 'test/unit/test_x.py',
    'protected': ['guards/'],
    'commands': {
        'setup': 'true', 'generate': 'true', 'types': 'python3 -m compileall -q src',
        'fast_tests': 'python3 -m unittest discover -s test/unit -t .', 'tests': 'python3 -m unittest discover -s test -t .',
        'one_test': 'python3 -m unittest {path}', 'mutation': 'python3 mutate.py {files}', 'mutation_report': 'report.json',
        'full': 'grep -q strict guards/rule && python3 -m unittest discover -s test -t . && ! grep -rq FORBIDDEN src'},
    'seats': {name: {'harness': 'claude', 'model': name, 'effort': 'high'}
              for name in ('orchestrator', 'architect', 'builder', 'checker', 'red', 'blue')},
    'readers': {'design': {'a': 'red', 'b': 'blue'}, 'code': {'a': 'red', 'b': 'blue'}, 'before': {'o': 'blue'},
                'last': {'c': 'red'}},
    'limits': {'agent_minutes': 1, 'ticket_minutes': 600, 'proofs_at_once': 2, 'retry_seconds': 0}}
FILES = {
    'src/__init__.py': '', 'src/math.py': 'def add(a, b): return a + b\n', 'test/__init__.py': '',
    'test/unit/__init__.py': '', 'test/unit/test_math.py': OLD, 'mutate.py': MUTATE, 'guards/rule': 'strict',
    'AGENTS.md': 'Never lose a remainder silently.\n', '.gitignore': '__pycache__\nreport.json\n',
    'docs/README.md': '# Index\n', 'docs/architecture/overview.md': '# Overview\n', 'tickets/TOY-T-001-halve.md': NOTE}
NONE = {'findings': []}


def sh(command, cwd):
    done = subprocess.run(['bash', '-ec', command], cwd=cwd, text=True, capture_output=True)
    if done.returncode:
        raise AssertionError(f'{command}: {done.stdout}{done.stderr}')
    return done.stdout.strip()


class Play(unittest.TestCase):
    """says holds what an agent answers at a step, does what it runs in its copy first. Without either it is content."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='ticket-play-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.says, self.does, self.calls, self.told = {}, {}, [], {}
        self.settings = json.loads(json.dumps(SETTINGS))
        self.project = self.root / 'toy'
        for path, text in FILES.items():
            (self.project / path).parent.mkdir(parents=True, exist_ok=True)
            (self.project / path).write_text(text)
        sh('git init -q -b main . && git config user.name t && git config user.email t@localhost', self.project)
        # Every command runs in a login shell. One that reads the login files of whoever runs the tests can be ten times slower.
        (self.root / 'home').mkdir()
        places = {'HOME': str(self.root / 'home'), 'XDG_STATE_HOME': str(self.root / 'state'), 'SOFTWARE_FACTORY_RUNS': str(self.root / 'runs'), 'SOFTWARE_FACTORY_COPIES': str(self.root / 'copies'),
                  'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}
        self.print = mock.Mock()
        for patch in (mock.patch.dict(HARNESSES, claude=self.agent), mock.patch.dict(os.environ, places),
                      mock.patch('builtins.print', self.print)):
            patch.start()
            self.addCleanup(patch.stop)
        self.end = lambda: None
        self.addCleanup(lambda: self.end())
        self.design()
        self.build()

    # What the stand-ins do.

    def agent(self, message, place):
        step = message.step
        self.calls.append(step)
        self.told[step] = message.text
        self.assertTrue(Path(message.cwd).is_dir(), f'{step} has no folder to work in')
        if step in self.does:
            done = subprocess.run(['bash', '-ec', self.does[step]], cwd=message.cwd, text=True, capture_output=True)
            if done.returncode:
                return Said(9, '', done.stderr)
        said = self.says.get(step)
        if said is None:
            said = {'architect': 'READY', 'builder': 'READY', 'orchestrator': {'report': 'All is well.', 'look_at': []}
                    }.get(message.seat, NONE)
            if re.fullmatch(r'(last-reader|.*final-recheck-\d+|after-\d+-review)-\d+-c(-again)?', step):
                said = {'scenarios': [{'scenario': 'Halve a number', 'met': True}], 'findings': []}
            elif re.fullmatch(r'(code-review|second-look|last-reader|.*final-recheck-\d+|after-\d+-review)-\d+-o(-again)?', step):
                said = {'compared': [], 'changed': [], 'findings': []}
            elif step == 'second-look':
                said = {'correct': []}
        return Said(0, said if isinstance(said, str) else json.dumps(said), '', {'calls': 1, 'out': 5})

    def do(self, step, files, message='work', extra='true'):
        lines = [f"mkdir -p \"$(dirname '{path}')\"; cat > '{path}' <<'END_OF_FILE'\n{text}END_OF_FILE"
                 for path, text in files.items()]
        self.does[step] = '\n'.join([*lines, extra, f'git add -A && git commit -qm "{message}"'])

    def design(self, step='design.1', **files):
        self.do(step, {'docs/adr/ADR-001-half.md': ADR, 'docs/architecture/proof.md': TABLE % '',
                       'docs/README.md': '# Index\n[[architecture/proof]] [[adr/ADR-001-half]]\n', **files},
                extra="echo '- [[docs/adr/ADR-001-half]]' >> tickets/TOY-T-001-halve.md")

    def build(self, step='build.1', **files):
        self.do(step, {'src/half.py': GOOD, 'test/unit/test_half.py': NEW,
                       'docs/architecture/proof.md': TABLE % '`test/unit/test_half.py` test_half', **files})

    # The run.

    def commit(self):
        """The project as it is now, with its settings, is what a ticket starts from."""
        (self.project / 'factory.json').write_text(json.dumps(self.settings))
        sh('git add -A && { git diff --cached --quiet || git commit -qm base; }', self.project)

    def ticket(self):
        self.commit()
        home = Home.here()
        job = open_job(home, self.project, 'toy-t-001')
        ticket = Ticket(job, home.folder(job.project, job.ticket), home)
        self.end()  # Only one program may work on a run, so an earlier one has ended.
        ticket.record.begin()
        self.end = ticket.end
        return ticket

    def play(self):
        ticket = self.ticket()
        try:
            ticket.run()
        finally:
            ticket.end()
        return ticket

    def copied(self):
        """A ticket whose copy is there, and nothing done yet."""
        ticket = self.ticket()
        ticket.branch.make()
        return ticket

    def answer(self, text):
        ticket = self.ticket()
        ticket.record.answer(text)
        ticket.record.end()

    # Short forms for answers.

    def finding(self, name='F1', blocks=True, **more):
        return {'id': name, 'blocks': blocks, 'title': f'title {name}', 'rule': 'r', 'where': 'src/half.py:1', 'why': 'w',
                **more}

    def a_test(self, name='zero', body='self.assertEqual(half(-1), 0)'):
        return {'kind': 'test', 'path': f'test/unit/test_{name}.py',
                'content': NEW.replace('self.assertEqual(half(9), 4)', body)}

    def mutant(self, value=7):
        return {'kind': 'mutant', 'content': '--- a/src/half.py\n+++ b/src/half.py\n@@ -1,3 +1,3 @@\n def half(n):\n'
                f'-    if n == 0: return 0\n+    if n == {value}: return 0\n     return n // 2\n'}

    def finds(self, step, *findings):
        self.says[step] = {'findings': list(findings)}

    def decides(self, step, *decisions):
        self.says[step] = {'decisions': [{**dict(zip(('id', 'decision', 'reason'), d[:3])), **(d[3] if len(d) > 3 else {})}
                                         for d in decisions]}

    def way(self, step, decision, text='go on', **more):
        self.says[f'{step}-orchestrator'] = {'decision': decision, 'text': text, 'reason': 'it fits the ticket',
                                             'costs': 'some time', 'recommendation': 'later', **more}
