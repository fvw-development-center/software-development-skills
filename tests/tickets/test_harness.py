"""How the program starts agents and commands: the exact command lines, with stand-ins for the programs."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock
import uuid

from factory.harness import Message, claude, omp
from factory.place import Place
from factory.record import Trouble

CLAUDE = '''#!/usr/bin/env python3
import json, os, sys
open(os.environ['CALLS'], 'a').write(json.dumps([os.getcwd(), sys.argv[1:], sys.stdin.read()]) + '\\n')
print(json.dumps({'type': 'assistant', 'message': {'content': [
    {'type': 'text', 'text': 'I look at \x1b[2Jit.'}, {'type': 'tool_use', 'name': 'Read', 'input': {'file_path': 'a.py'}}]}}))
print(json.dumps({'type': 'result', 'is_error': 'fail' in sys.argv[-1], 'result': 'done', 'num_turns': 3, 'usage': {
    'input_tokens': 1, 'cache_creation_input_tokens': 2, 'cache_read_input_tokens': 30, 'output_tokens': 4}}))
'''
# Like OMP it keeps a session in the home of whoever runs it.
OMP = '''#!/usr/bin/env python3
import json, os, pathlib, sys
open(os.environ['CALLS'], 'a').write(json.dumps([os.getcwd(), sys.argv[1:-1], sys.argv[-1]]) + '\\n')
session = next(arg.split('=')[1] for arg in sys.argv if arg.startswith(('--session-id=', '--resume=')))
folder = pathlib.Path.home() / '.omp/agent/sessions/x'
folder.mkdir(parents=True, exist_ok=True)
(folder / f'1_{session}.jsonl').touch()
def answer(text, **more):
    print(json.dumps({'type': 'message_end', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}], **more}}))
print('a warning of something else')
answer('', stopReason='error', errorMessage='the service was busy')
print(json.dumps({'type': 'tool_execution_start', 'toolName': 'bash', 'args': {'command': 'npm\\ntest', 'x': os.environ.get('SEEN')}}))
answer('READY', stopReason='stop', usage={'input': 5, 'cacheWrite': 1, 'cacheRead': 7, 'output': 2})
if 'breaks' in sys.argv[-1]:
    answer('', stopReason='error', errorMessage='no answer from the service')
'''
SUDO = '#!/bin/bash\necho "$1 $2 $3 $4 $5" >> "$CALLS"\nshift 5\nexec "$@"\n'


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
        self.session = str(uuid.uuid4())  # omp() looks for it among all processes, and these tests run side by side.
        self.place, self.shown = Place(self.root / 'raw'), []

    def message(self, **more):
        return Message(**{'step': 's', 'seat': 'x', 'model': 'm', 'effort': 'high', 'session': self.session, 'text': "it's {this}",
                          'cwd': str(self.root), 'minutes': 1, 'show': self.shown.append, **more})

    def calls(self):
        return [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()]

    def test_claude_code_only_reads_and_reports_what_it_used(self):
        said = claude(self.message(), self.place)
        folder, args, given = self.calls()[0]
        self.assertEqual((said.code, said.text, folder, given), (0, 'done', str(self.root), "it's {this}"))
        self.assertEqual(said.used, {'calls': 3, 'out': 4, 'new': 3, 'reread': 30})
        self.assertEqual(self.shown, ['I look at [2Jit.', '> Read a.py'])
        self.assertIn('--restricted', args)
        self.assertEqual(args[args.index('--tools') + 1], 'Read,Grep,Glob')
        self.assertEqual(args[-2:], ['--session-id', self.session])
        self.assertEqual(claude(self.message(session='fail'), self.place).code, 1)
        with self.assertRaisesRegex(Trouble, 'only reads'):
            claude(self.message(write=True), self.place)

    def test_claude_code_goes_on_with_a_conversation_and_answers_aside_from_a_copy(self):
        kept = self.root / 'home/.claude/projects/p'
        kept.mkdir(parents=True)
        claude(self.message(copy=True), self.place)
        (kept / f'{self.session}.jsonl').touch()
        claude(self.message(sees=('/runs/x',)), self.place)
        claude(self.message(copy=True), self.place)
        first, second, third = (args for _, args, _ in self.calls())
        self.assertNotIn(self.session, first)
        self.assertEqual(second[-2:], ['--resume', self.session])
        self.assertEqual(second[second.index('--add-dir') + 1], '/runs/x')
        self.assertEqual(third[-3:], ['--resume', self.session, '--fork-session'])

    def test_omp_starts_then_resumes_and_counts_only_what_is_new(self):
        first, second = omp(self.message(write=True), self.place), omp(self.message(), self.place)
        self.assertEqual(first.text.strip(), 'READY')
        self.assertEqual(first.used, {'calls': 2, 'out': 2, 'new': 6, 'reread': 7})
        self.assertEqual((first.code, first.err), (0, ''))  # It tried again by itself.
        self.assertEqual(self.shown[:3], ['the service was busy', '> bash npm test None', 'READY'])
        self.assertEqual(second.used, first.used)
        (folder, start, given), (_, again, _) = self.calls()
        self.assertEqual((folder, given), (str(self.root), "it's {this}"))
        self.assertIn(f'--session-id={self.session}', start)
        self.assertIn('--auto-approve', start)
        self.assertIn(f'--resume={self.session}', again)
        self.assertNotIn('--auto-approve', again)
        self.assertEqual(again[again.index('--tools') + 1], 'read,grep,glob')

    def test_an_answer_that_breaks_off_is_no_answer(self):
        said = omp(self.message(text='it breaks'), self.place)
        self.assertEqual((said.code, said.text, said.err), (1, '', 'no answer from the service'))

    def test_what_an_agent_gets_to_report_with_reaches_the_other_user_too(self):
        for place in (self.place, Place(self.root / 'raw', 'builder')):
            omp(self.message(env={'SEEN': 'yes'}), place)
            self.assertEqual(self.shown[-2], '> bash npm test yes')

    def test_what_an_agent_leaves_running_does_not_hold_the_answer_back(self):
        heard = []
        done = self.place.follow('echo one; sleep 30 & echo two >&2; exit 4', '/', heard.append, minutes=1)
        self.assertEqual((heard, done.code, done.err), (['one\n'], 4, 'two\n'))

    def test_the_writer_runs_as_a_user_of_its_own(self):
        done = Place(self.root / 'raw', 'builder').run('pwd; exit 3', self.root / 'bin', name='kept')
        self.assertEqual((done.code, done.out.strip()), (3, str(self.root / 'bin')))
        self.assertEqual((self.root / 'calls').read_text().strip(), '-n -H -u builder --')
        self.assertIn('[exit 3]', (self.root / 'raw/kept.log').read_text())

    def test_a_command_in_a_folder_that_is_gone_does_not_run_elsewhere(self):
        self.assertEqual(self.place.run('echo here', self.root / 'gone').code, 97)


if __name__ == '__main__':
    unittest.main()
