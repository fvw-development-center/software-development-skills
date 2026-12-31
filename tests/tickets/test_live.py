"""Agents in panes that the owner can talk to: how they start, when their turn counts as ended, and what is told (ADR-061)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock
import uuid

from factory import live
from factory.harness import Message, Said, parsed
from factory.live import CUT, GO_ON, Live
from factory.panes import Panes
from factory.place import Place
from factory.record import Trouble
from support.herdr import Herdr

# Each says what its message asks it to say after SAY, or what somebody types. TYPED in the message lets it wait for that first.
AGENT = '''#!/usr/bin/env python3
import datetime, json, os, pathlib, subprocess, sys
home, args, given = pathlib.Path.home(), sys.argv[1:-1], sys.argv[-1]
def note(name, value):
    with (home / name).open('a') as file:
        file.write(json.dumps(value) + '\\n')
note('calls', [os.getcwd(), args, given, os.getpid(), os.environ.get('SEEN'), os.environ.get('CLAUDE_CODE_OAUTH_TOKEN')])
def typed():
    with (home / 'typed').open() as file:  # Waits until somebody types.
        return file.read()
'''
CLAUDE = AGENT + '''
hooks = json.loads(args[args.index('--settings') + 1])['hooks']
kept = home / '.claude/projects/p' / f"{args[-1]}.jsonl"
kept.parent.mkdir(parents=True, exist_ok=True)
kept.touch()
def hook(name, **more):
    line = json.dumps({'hook_event_name': name, 'transcript_path': str(kept), **more})
    subprocess.run(['sh', '-c', hooks[name][0]['hooks'][0]['command']], input=line, text=True, check=True)
def answer(text, number):
    for part in ('it thinks', text):  # One message, in the two parts that Claude Code keeps, each with the same count.
        with kept.open('a') as file:
            file.write(json.dumps({'type': 'assistant', 'timestamp': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'message': {
                'id': f'{os.getpid()}-{number}', 'content': [{'type': 'text', 'text': part}],
                'usage': {'input_tokens': 1, 'cache_creation_input_tokens': 2, 'cache_read_input_tokens': 30, 'output_tokens': 4}}}) + '\\n')
    with kept.open('ab') as file:
        file.write(b'{"half a letter \\xc3')  # Claude Code writes on while the program reads.
    hook('Stop', last_assistant_message=text)
if 'QUESTION' not in given:
    hook('UserPromptSubmit', prompt=given)
if 'GONE' in given:
    sys.exit()
if 'BUSY' in given:
    hook('StopFailure', error='rate_limit', last_assistant_message='too much')
elif 'TYPED' not in given and 'QUESTION' not in given:
    answer(given.split('SAY ')[-1], 0)
number = 0
while True:
    text, number = typed(), number + 1
    if text == 'esc':
        hook('Interrupt', source='user')
        continue
    hook('UserPromptSubmit', prompt=text)
    answer(text.split('SAY ')[-1], number)
'''
OMP = AGENT + '''
session = next(arg.split('=')[1] for arg in args if arg.startswith(('--session-id=', '--resume=')))
folder = home / '.omp/agent/sessions/x'
folder.mkdir(parents=True, exist_ok=True)
(folder / f'1_{session}.jsonl').touch()
def tell(**line):
    with open(os.environ['FACTORY_ROOM'] + '/signals', 'a') as file:
        file.write(json.dumps(line) + '\\n')
def end(text):
    tell(kind='ended', text=text, fault='', stopped=False, used={'calls': 1, 'out': 2, 'new': 3, 'reread': 4})
tell(kind='begun')
tell(kind='ended')
with open(os.environ['FACTORY_ROOM'] + '/signals', 'a') as file:
    file.write('not a report\\n5\\n')
if 'TYPED' not in given:
    end(given.split('SAY ')[-1])
while True:
    text = typed()
    if text.startswith('esc '):
        tell(kind='ended', text=text[4:], fault='', stopped=True, used={})
        continue
    tell(kind='told', text=text)
    end(text)
'''
SUDO = '#!/bin/bash\necho "$*" >> "$HOME/sudo"\nwhile [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n'


class Told:
    """What a run would keep."""

    def __init__(self):
        self.lines, self.heard, self.more = [], [], threading.Condition()

    def log(self, step, **_):
        with self.more:
            self.lines.append(step)
            self.more.notify_all()

    def hear(self, text):
        with self.more:
            self.heard.append(text)
            self.more.notify_all()

    def until(self, test, what):
        with self.more:
            test.assertTrue(self.more.wait_for(what, 20), (self.lines, self.heard))


class LiveTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='live-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = self.root / 'home'
        self.home.mkdir()
        os.mkfifo(self.home / 'typed')
        self.herdr = Herdr(self, self.root / 'bin')
        for name, text in (('claude', CLAUDE), ('omp', OMP), ('sudo', SUDO)):
            self.herdr.program(name, text)
        (self.home / '.bash_profile').write_text(f'export PATH="{self.root}/bin:$PATH"\n')
        for patch in (mock.patch.dict(os.environ, {'HOME': str(self.home)}), mock.patch.object(live, 'LOOK', 0.02)):
            patch.start()
            self.addCleanup(patch.stop)
        self.record, self.place = Told(), Place(self.root / 'raw')
        self.panes = Panes('TOY-T-001', self.record.log)
        self.panes.begin(self.root / 'progress.txt')
        self.live = Live(self.record, self.panes)
        self.addCleanup(self.live.close)
        self.alone, self.session = [], str(uuid.uuid4())

    def turn(self, text, place=None, enough=parsed, **more):
        def alone(message):
            self.alone.append(message.text)
            return Said(0, 'alone', '', {'calls': 1})
        message = Message(**{'step': 's', 'seat': 'x', 'model': 'm', 'effort': 'high', 'session': self.session, 'text': text,
                             'cwd': str(self.root), 'minutes': 1, 'harness': 'claude', **more})
        return self.live.turn('review: red', message, place or self.place, enough, alone)

    def beside(self, text, **more):
        """A turn that goes on while the test does something else. Returns a way to wait for its answer."""
        said = []
        thread = threading.Thread(target=lambda: said.append(self.turn(text, **more)))
        thread.start()

        def answer():
            thread.join(30)
            return said[0]
        return answer

    def types(self, text):
        (self.home / 'typed').write_text(text)

    def calls(self):
        return [json.loads(line) for line in (self.home / 'calls').read_text().splitlines()]

    def test_an_agent_answers_in_a_tab_of_its_own_and_its_next_message_goes_on_with_its_conversation(self):
        said = self.turn('SAY {"a": 1}')
        self.assertEqual((said.code, said.text, said.used), (0, '{"a": 1}', {'calls': 1, 'out': 4, 'new': 3, 'reread': 30}))
        self.assertEqual(self.herdr.names(), ['progress', 'review: red (done)'])
        self.assertEqual(self.turn('SAY {"a": 2}').text, '{"a": 2}')
        self.assertEqual(self.herdr.names(), ['progress', 'review: red (done)'])  # The earlier one is gone.
        (folder, first, given, process, _, _), (_, second, _, last, _, _) = self.calls()
        self.assertEqual((folder, given), (str(self.root), 'SAY {"a": 1}'))
        self.assertEqual((first[-2:], second[-2:]), (['--session-id', self.session], ['--resume', self.session]))
        self.assertEqual(first[first.index('--tools') + 1], 'Read,Grep,Glob')
        self.assertTrue(self.herdr.ends(process))
        self.live.close()
        self.assertTrue(self.herdr.ends(last))
        self.assertEqual((self.herdr.names(), [*(self.root / 'raw/agents').iterdir()]), (['progress'], []))

    def test_a_long_message_stays_a_file_and_the_token_is_in_none(self):
        held = self.home / '.config/software-factory/claude.token'
        held.parent.mkdir(parents=True)
        held.write_text('secret\n')
        self.turn('word ' * 30000, enough=len)
        (_, _, given, _, _, token), = self.calls()
        self.assertRegex(given, r'^Read all of \S+/message.md and do what it says.$')
        self.assertEqual((Path(given.split()[3]).read_text(), token), ('word ' * 30000, 'secret'))
        self.assertNotIn('secret', ''.join(path.read_text() for path in Path(given.split()[3]).parent.iterdir()))

    def test_what_the_owner_types_does_not_end_the_turn_and_the_orchestrator_of_the_ticket_hears_it(self):
        answer = self.beside('TYPED')
        self.types('hello?')
        self.record.until(self, lambda: self.record.heard)
        self.types('Look at the edges too. SAY {"b": 1}')
        said = answer()
        self.assertEqual((said.text, said.used['calls']), ('{"b": 1}', 2))
        self.assertEqual(self.record.heard, ['Written in the pane of "review: red", to that agent: hello?',
                                             'Written in the pane of "review: red", to that agent: Look at the edges too. SAY {"b": 1}'])
        self.assertEqual(len(self.calls()), 1)

    def test_what_is_typed_right_after_the_result_does_not_undo_it(self):
        reported, reports = [], live.Room.next

        def both(room):
            if not reported:  # It looks only once both are there.
                self.types('why?')
                self.record_of(room, 4)
                reported.append(room)
            return reports(room)
        with mock.patch.object(live.Room, 'next', both):
            self.assertEqual(self.turn('SAY {"c": 1}').text, '{"c": 1}')
        self.record.until(self, lambda: self.record.heard)
        self.assertEqual(len(self.calls()), 1)

    @staticmethod
    def record_of(room, count, name='signals'):
        """Waits until so many reports are there."""
        subprocess.run(['timeout', '20', 'bash', '-c', f'until [ "$(grep -c . "$1")" -ge {count} ]; do :; done', '-', room.folder / name], check=True)

    def test_what_an_agent_had_said_when_it_was_interrupted_is_not_its_answer(self):
        answer = self.beside('TYPED', harness='omp')
        self.types('esc {"half": 1}')
        self.record_of(self.live.rooms[0], 5)  # Two that come at once would be read as one.
        self.types('{"whole": 1}')
        self.assertEqual(answer().text, '{"whole": 1}')

    def test_a_stop_ends_an_agent_that_only_starts(self):
        opens = self.panes.open
        for late in (False, True):
            def stopped(name, command):
                if late:  # Herdr was still busy with the tab.
                    self.live.close()
                tab = opens(name, command)
                if not late:
                    self.record_of(self.live.rooms[0], 1, 'pid')
                    self.live.close()
                return tab
            self.live = Live(self.record, self.panes)
            with self.subTest(late=late), mock.patch.object(self.panes, 'open', stopped), self.assertRaisesRegex(Trouble, 'does not go on'):
                self.turn('SAY {}', session=str(uuid.uuid4()))
            self.assertEqual(self.herdr.names(), ['progress'])
            self.assertEqual([*(self.root / 'raw/agents').iterdir()], [])
        self.assertTrue(all(self.herdr.ends(process) for _, _, _, process, *_ in (self.calls() if (self.home / 'calls').exists() else ())))

    def goes_on_after(self, typed, calls):
        with mock.patch.object(live, 'QUIET', 0.1):
            answer = self.beside('TYPED', enough=lambda text: text == GO_ON)
            self.types(typed)
            said = answer()
        self.assertEqual((said.text, said.used['calls']), (GO_ON, calls))
        self.assertIn('--resume', self.calls()[-1][1])

    def test_an_agent_goes_on_with_its_task_when_the_owner_writes_nothing_more(self):
        self.goes_on_after('hello?', 2)

    def test_an_agent_that_the_owner_interrupts_waits_for_them_and_then_goes_on(self):
        self.goes_on_after('esc', 1)

    def test_one_that_is_cut_off_goes_on_and_after_a_few_times_it_counts_as_no_answer(self):
        said = self.turn('GONE')
        self.assertEqual((said.code, said.text), (0, CUT))  # It says again what it was told.
        with mock.patch.object(live, 'CUT', 'GONE again'):
            self.assertEqual(self.turn('GONE', session=str(uuid.uuid4())).code, 1)
        self.assertEqual([given for _, _, given, *_ in self.calls()], ['GONE', CUT, 'GONE', 'GONE again', 'GONE again'])

    def test_only_the_last_ones_stay_open(self):
        with mock.patch.object(live, 'KEEPS', 2):
            for number in range(3):
                self.turn(f'SAY {{"n": {number}}}', session=str(uuid.uuid4()))
        self.assertEqual(self.herdr.names(), ['progress', *['review: red (done)'] * 2])
        self.assertEqual([self.herdr.ends(process) for _, _, _, process, *_ in self.calls()], [True, False, False])

    def test_a_fault_of_the_service_is_no_answer(self):
        said = self.turn('BUSY')
        self.assertEqual((said.code, said.text, said.err), (1, '', 'rate_limit: too much'))
        self.assertEqual(self.herdr.names(), ['progress'])

    def test_after_its_turn_it_still_answers_and_closes_when_nobody_talks_with_it_any_more(self):
        self.turn('SAY {}')
        self.types('why?')
        self.record.until(self, lambda: self.record.heard)
        with mock.patch.object(live, 'STAYS', 0.1):
            subprocess.run(['timeout', '20', 'tail', f'--pid={self.calls()[0][3]}', '-f', '/dev/null'])
        with self.live.lock:  # Whoever closes it has this until its tab is gone too.
            pass
        self.assertEqual((self.herdr.names(), self.record.heard), (['progress'], ['Written in the pane of "review: red", to that agent: why?']))

    def test_one_that_does_not_begin_works_without_a_pane(self):
        with mock.patch.object(live, 'STARTS', 0.1):  # It shows a question that nobody expects.
            self.assertEqual(self.turn('QUESTION').text, 'alone')
        self.assertEqual((self.alone, self.herdr.names()), (['QUESTION'], ['progress']))
        self.herdr.program('herdr', '#!/bin/sh\nexit 1\n')
        self.assertEqual(self.turn('SAY {}').text, 'alone')
        self.assertEqual(self.record.lines[-1], 'Herdr does not show review: red')

    def test_omp_reports_as_the_user_that_writes(self):
        said = self.turn('SAY READY', Place(self.root / 'raw', 'builder'), len, harness='omp', write=True, env={'SEEN': 'yes'})
        self.assertEqual((said.text, said.used), ('READY', {'calls': 1, 'out': 2, 'new': 3, 'reread': 4}))
        (_, args, given, process, seen, _), = self.calls()
        self.assertEqual((given, seen), ('SAY READY', 'yes'))
        self.assertIn(f'--session-id={self.session}', args)
        self.assertEqual(args[-2], '--trusted-extension')
        self.assertIn('--only-mcp=none', args)  # Else OMP starts the servers that the project names.
        self.assertTrue(Path(args[-1]).is_file())
        self.assertIn('-n -H -u builder --', (self.home / 'sudo').read_text())
        self.assertEqual([pane['state'] for pane in self.herdr.state()['panes'].values()], ['', 'idle'])
        self.live.close()
        self.assertTrue(self.herdr.ends(process))


if __name__ == '__main__':
    unittest.main()
