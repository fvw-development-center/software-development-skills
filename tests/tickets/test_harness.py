"""How the program starts agents and commands: the exact command lines, with stand-ins for the programs."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from factory.harness import Message, claude, omp
from factory.place import Place
from factory.record import Trouble

CLAUDE = '''#!/usr/bin/env python3
import json, os, sys
open(os.environ['CALLS'], 'a').write(json.dumps([os.getcwd(), sys.argv[1:], sys.stdin.read()]) + '\\n')
print(json.dumps({'result': 'done', 'num_turns': 3, 'usage': {
    'input_tokens': 1, 'cache_creation_input_tokens': 2, 'cache_read_input_tokens': 30, 'output_tokens': 4}}))
'''
# Like OMP it keeps a session in the home of whoever runs it, and adds to it.
OMP = '''#!/usr/bin/env python3
import json, os, pathlib, sys
open(os.environ['CALLS'], 'a').write(json.dumps([os.getcwd(), sys.argv[1:-1], sys.argv[-1]]) + '\\n')
session = next(arg.split('=')[1] for arg in sys.argv if arg.startswith(('--session-id=', '--resume=')))
folder = pathlib.Path.home() / '.omp/agent/sessions/x'
folder.mkdir(parents=True, exist_ok=True)
with (folder / f'1_{session}.jsonl').open('a') as log:
    log.write(json.dumps({'message': {'usage': {'input': 5, 'cacheWrite': 1, 'cacheRead': 7, 'output': 2}}}) + '\\n')
print('READY')
'''
SUDO = '#!/bin/bash\necho "$1 $2 $3 $4 $5" >> "$CALLS"\nshift 5\nexec "$@"\n'
SESSION = '0b0c0d0e-0000-4000-8000-000000000001'


class HarnessTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='harness-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / 'bin').mkdir()
        (self.root / 'home').mkdir()
        for name, text in (('claude', CLAUDE), ('omp', OMP), ('sudo', SUDO)):
            (self.root / 'bin' / name).write_text(text)
            (self.root / 'bin' / name).chmod(0o755)
        # A login shell reads the profile of its home, which puts the stand-ins first on its PATH again.
        (self.root / 'home/.bash_profile').write_text(f'export PATH="{self.root}/bin:$PATH"\n')
        patch = mock.patch.dict(os.environ, {'HOME': str(self.root / 'home'), 'CALLS': str(self.root / 'calls'),
                                             'PATH': f'{self.root}/bin:{os.environ["PATH"]}'})
        patch.start()
        self.addCleanup(patch.stop)
        self.place = Place(self.root / 'raw')

    def message(self, **more):
        return Message(**{'step': 's', 'seat': 'x', 'model': 'm', 'effort': 'high', 'session': SESSION, 'text': "it's {this}",
                          'cwd': str(self.root), 'minutes': 1, **more})

    def calls(self):
        return [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()]

    def test_claude_code_only_reads_and_reports_what_it_used(self):
        said = claude(self.message(), self.place)
        folder, args, given = self.calls()[0]
        self.assertEqual((said.code, said.text, folder, given), (0, 'done', str(self.root), "it's {this}"))
        self.assertEqual(said.used, {'calls': 3, 'out': 4, 'new': 3, 'reread': 30})
        self.assertIn('--restricted', args)
        self.assertEqual(args[args.index('--tools') + 1], 'Read,Grep,Glob')
        self.assertEqual(args[-2:], ['--session-id', SESSION])
        with self.assertRaisesRegex(Trouble, 'only reads'):
            claude(self.message(write=True), self.place)

    def test_claude_code_goes_on_with_a_conversation_and_answers_aside_from_a_copy(self):
        kept = self.root / 'home/.claude/projects/p'
        kept.mkdir(parents=True)
        claude(self.message(copy=True), self.place)
        (kept / f'{SESSION}.jsonl').touch()
        claude(self.message(sees=('/runs/x',)), self.place)
        claude(self.message(copy=True), self.place)
        first, second, third = (args for _, args, _ in self.calls())
        self.assertNotIn(SESSION, first)
        self.assertEqual(second[-2:], ['--resume', SESSION])
        self.assertEqual(second[second.index('--add-dir') + 1], '/runs/x')
        self.assertEqual(third[-3:], ['--resume', SESSION, '--fork-session'])

    def test_omp_starts_then_resumes_and_counts_only_what_is_new(self):
        first, second = omp(self.message(write=True), self.place), omp(self.message(), self.place)
        self.assertEqual(first.text.strip(), 'READY')
        self.assertEqual(first.used, {'calls': 1, 'out': 2, 'new': 6, 'reread': 7})
        self.assertEqual(second.used, first.used)
        (folder, start, given), (_, again, _) = self.calls()
        self.assertEqual((folder, given), (str(self.root), "it's {this}"))
        self.assertIn(f'--session-id={SESSION}', start)
        self.assertIn('--auto-approve', start)
        self.assertIn(f'--resume={SESSION}', again)
        self.assertNotIn('--auto-approve', again)
        self.assertEqual(again[again.index('--tools') + 1], 'read,grep,glob')

    def test_the_writer_runs_as_a_user_of_its_own(self):
        done = Place(self.root / 'raw', 'builder').run('pwd; exit 3', self.root / 'bin', name='kept')
        self.assertEqual((done.code, done.out.strip()), (3, str(self.root / 'bin')))
        self.assertEqual((self.root / 'calls').read_text().strip(), '-n -H -u builder --')
        self.assertIn('[exit 3]', (self.root / 'raw/kept.log').read_text())

    def test_a_command_in_a_folder_that_is_gone_does_not_run_elsewhere(self):
        self.assertEqual(self.place.run('echo here', self.root / 'gone').code, 97)


if __name__ == '__main__':
    unittest.main()
