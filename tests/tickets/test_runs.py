"""Tickets that go on by themselves, their panes in Herdr, and the orchestrator that the owner talks to (ADR-057)."""
from contextlib import suppress
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock
import unittest

from factory import desk, runs
from factory.__main__ import main
from factory.place import Place, below, working
from factory.record import GOING, Trouble, Waiting
from factory.settings import SEATS, Home
from support.ticket_play import Play

HERDR = f'''#!{sys.executable}
import json, pathlib, sys
path = pathlib.Path(__file__).with_name('herdr.json')
state = json.loads(path.read_text()) if path.exists() else dict(spaces={{}}, panes={{}}, said=[], made=0)
args = sys.argv[1:]
state['said'].append(args)
result = {{}}
def pane(space):
    state['made'] += 1
    state['panes'][f"{{space}}:p{{state['made']}}"] = dict(runs='', name='')
    return f"{{space}}:p{{state['made']}}"
if args[:2] == ['workspace', 'create']:
    space = f"w{{state['made']}}"
    state['spaces'][space] = args[args.index('--label') + 1]
    result = dict(workspace=dict(workspace_id=space), root_pane=dict(pane_id=pane(space)))
elif args[:2] == ['workspace', 'list']:
    result = dict(workspaces=[dict(workspace_id=one, label=label) for one, label in state['spaces'].items()])
elif args[:2] == ['workspace', 'rename']:
    state['spaces'][args[2]] = args[3]
elif args[:2] == ['workspace', 'close']:
    del state['spaces'][args[2]]
elif args[:2] == ['pane', 'split']:
    assert args[3:5] in (['--direction', 'right'], ['--direction', 'down']) and args[2] in state['panes']
    result = dict(pane=dict(pane_id=pane(args[2].split(':')[0])))
elif args[:2] == ['pane', 'close']:
    del state['panes'][args[2]]
else:
    state['panes'][args[2]][dict(run='runs', rename='name')[args[1]]] = args[3]
path.write_text(json.dumps(state))
print(json.dumps(dict(result=result)))
'''


class RunsTest(Play):
    def setUp(self):
        super().setUp()
        folder = self.root / 'bin'
        folder.mkdir()
        (folder / 'herdr').write_text(HERDR)
        (folder / 'herdr').chmod(0o755)
        patch = mock.patch.dict(os.environ, {'PATH': f'{folder}:{os.environ["PATH"]}', 'SOFTWARE_FACTORY_PANES': 'yes'})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: self.end())  # Before the stand-in for Herdr goes.

    def herdr(self):
        return json.loads((self.root / 'bin/herdr.json').read_text())

    def said(self):
        return [call.args[0] for call in self.print.call_args_list if call.args]

    def test_a_ticket_has_a_workspace_with_its_progress_and_a_pane_for_each_agent_at_work(self):
        self.says['design.1'] = 'STOPPED: which way?'
        self.way('design.1-stopped', 'ask_owner', 'Up or down?')
        with self.assertRaises(Waiting):
            self.play()
        self.assertEqual(list(self.herdr()['spaces'].values()), ['TOY-T-001: waits for you'])
        self.answer('down')
        ticket = self.play()
        herdr = self.herdr()
        self.assertEqual(list(herdr['spaces'].values()), ['TOY-T-001: finished'])
        first = [pane for pane, about in herdr['panes'].items() if 'progress.txt' in about['runs']]
        self.assertEqual(list(herdr['panes']), first)  # Every agent's pane went with it.
        names = [said[3] for said in herdr['said'] if said[:2] == ['pane', 'rename']]
        self.assertEqual(sorted(names), sorted(line.split('  ')[-1].removesuffix(' starts') for line in
                                               (ticket.record.folder / 'progress.txt').read_text().splitlines() if line.endswith(' starts')))
        self.assertIn('build.1: builder, builder', (ticket.raw / 'live/build.1-builder.txt').read_text())
        progress = (ticket.record.folder / 'progress.txt').read_text()
        self.assertIn('WAITING FOR THE OWNER\n                  question Up or down?', progress)

    def test_a_herdr_that_does_not_answer_changes_nothing(self):
        (self.root / 'bin/herdr').write_text('#!/bin/sh\nexit 1\n')
        ticket = self.play()
        self.assertEqual(ticket.record.stands()[0], 'finished')
        self.assertIn('Herdr does not show this ticket', (ticket.record.folder / 'progress.txt').read_text())

    def test_a_ticket_goes_on_by_itself_and_what_became_of_it_is_told_once(self):
        self.settings['commands']['full'] = 'false'
        self.commit()
        self.assertEqual(main(['start', 'toy-t-001', 'toy-t-009'], self.project), 1)  # A wrong name starts none.
        self.assertFalse((self.root / 'runs/toy/toy-t-001').exists())
        self.assertEqual(main(['start', 'toy-t-001'], self.project), 0)
        self.assertEqual(main(['wait'], self.project), 0)
        told = json.loads(self.said()[-1])
        self.assertEqual((told['ticket'], told['stands'], told['last']['step']), ('TOY-T-001', 'stands still', 'TROUBLE'))
        self.assertEqual(main(['wait'], self.project), 0)
        self.assertIn('nothing new', self.said()[-1])
        self.settings['base'] = 'gone'
        (self.project / 'factory.json').write_text(json.dumps(self.settings))
        self.assertEqual(main(['start', 'toy-t-001'], self.project), 1)
        self.assertIn('no branch gone', self.said()[-1])

    def test_a_ticket_can_be_stopped_with_its_agents_and_goes_on_later_or_begins_again(self):
        self.settings['commands']['full'] = f'sleep 300; touch {self.root}/survived'
        self.commit()
        self.assertEqual(main(['stop', 'toy-t-001'], self.project), 1)
        self.assertEqual(main(['start', 'toy-t-001'], self.project), 0)
        folder = self.root / 'runs/toy/toy-t-001'
        self.assertEqual(main(['drop', 'toy-t-001'], self.project), 1)  # Not while it goes on.
        while not (number := (folder / GOING).read_text() if (folder / GOING).exists() else '') or not below(int(number)):
            pass
        started = below(int(number))
        self.assertEqual(main(['stop', 'toy-t-001'], self.project), 0)
        left = []
        for one in started:
            with suppress(OSError):
                left += [line for line in [Path(f'/proc/{one}/cmdline').read_text()] if line]  # Empty once it has ended.
        self.assertEqual(left, [])
        self.assertFalse((folder / GOING).exists())
        self.assertIn('STOPPED, it can go on later', (folder / 'progress.txt').read_text())
        self.assertEqual(runs.Record(folder).stands()[0], 'stands still')
        ended = runs.Record(folder)
        ended.state['link'] = 'a link'
        ended.save()
        (folder / 'job.json').write_text('{"branch": "factory/toy-t-001", "title": "Halve numbers"}')
        self.assertEqual(main(['wait'], self.project), 0)
        self.assertEqual(main(['drop', 'toy-t-001'], self.project), 0)
        self.assertIn('delete the branch factory/toy-t-001', self.said()[-1])
        self.assertEqual(list(runs.listed(Home.here())), [])
        self.assertTrue(next((folder.parent / 'given-up').glob('toy-t-001-*/progress.txt')).exists())

    def test_a_new_run_of_a_ticket_is_news_although_the_one_before_ended_the_same_way(self):
        self.settings['commands']['full'] = 'false'
        self.commit()
        for _ in range(2):
            self.assertEqual(main(['run', 'toy-t-001'], self.project), 1)
            self.assertEqual(main(['wait'], self.project), 0)
            self.assertEqual(json.loads(self.said()[-1])['last']['step'], 'TROUBLE')
            self.assertEqual(main(['drop', 'toy-t-001'], self.project), 0)

    def test_what_an_agent_started_ends_with_it_even_if_it_does_not_want_to(self):
        inner = f'{sys.executable} -c "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(1, flush=True); time.sleep(300)"'
        agent = subprocess.Popen(['bash', '-c', f'{inner} & wait'], stdout=subprocess.PIPE, text=True)
        self.addCleanup(agent.stdout.close)
        agent.stdout.readline()
        both = below(os.getpid())
        self.assertEqual(len(both), 2)
        Place(self.root).end_all()
        agent.wait()
        self.assertFalse(both.items() & {one: start for one, (_, start) in working().items()}.items())

    def test_a_start_of_the_container_opens_the_orchestrators_and_goes_on_with_what_was_cut_off(self):
        self.play()
        folder, went = self.root / 'runs/toy/toy-t-001', []
        with mock.patch.object(runs, 'go_on', lambda *run: went.append(run) or True):
            for _ in range(2):
                runs.up(Home.here(), self.root)
            self.assertEqual(went, [])  # It ended by itself.
            (folder / GOING).touch()
            runs.up(Home.here(), self.root)
        self.assertEqual(went, [(folder, str(self.project), 'TOY-T-001')])
        spaces = self.herdr()['spaces']
        self.assertEqual(list(spaces.values()).count('toy: orchestrator'), 1)
        self.assertIn('factory desk', [pane['runs'] for pane in self.herdr()['panes'].values()])
        (self.root / 'bin/herdr').write_text('#!/bin/sh\nexit 1\n')
        went.clear()
        with mock.patch.object(runs, 'go_on', lambda *run: went.append(run)), self.assertRaisesRegex(Trouble, 'no workspace'):
            runs.up(Home.here(), self.root)
        self.assertEqual(len(went), 1)  # The tickets do not depend on Herdr.

    def test_the_orchestrator_has_to_ask_for_what_only_the_owner_gives(self):
        given = desk.command(self.project, SEATS['orchestrator'], 'tickets/', 'an-id', self.root / 'runs')
        said = json.loads(given[given.index('--settings') + 1])
        rules = said['permissions']
        asked = [rule[5:-1] for rule in rules['ask']]
        for only in ('factory allow T-1 merge', '/usr/local/bin/factory answer T-1 yes', 'factory talk T-1 no', 'factory drop T-1',
                     'git push', 'git push origin main', 'git -C /x push', 'git commit -m x', 'git -C /x commit -m x',
                     'gh pr merge 5', 'gh pr -R a/b merge 5', 'gh pr create', 'gh issue close 3', 'gh pr new', 'gh workflow run ci',
                     'git merge other', 'git cherry-pick abc', 'git revert abc', 'gh issue develop 3', 'gh workflow -R a/b run ci',
                     'gh issue -R a/b develop 3',
                     'gh api -X PUT repos/a/b/pulls/5/merge', 'gh auth token', 'gh secret set KEY'):
            self.assertTrue([rule for rule in asked if fnmatchcase(only, rule)], only)
        for free in ('gh pr list --state all', 'gh pr view 5 --json mergeable', 'gh pr checks 5', 'gh issue list', 'gh run view 7 --log',
                     'gh -R a/b run view 7', 'gh pr list --base develop', 'git merge-base a b', 'git branch --merged',
                     'git log --oneline', 'git status', 'factory list', 'factory wait'):
            self.assertFalse([rule for rule in asked if fnmatchcase(free, rule)], free)
        around = said['autoMode']['hard_deny']
        self.assertEqual(around[0], '$defaults')
        self.assertIn(f'{self.root}/runs', around[1])
        self.assertFalse(set(rules['ask']) & set(rules['allow']))
        self.assertFalse([rule for rule in rules['allow'] if rule.startswith('Bash(git') and '*' in rule])  # --output writes files.
        self.assertIn('Edit(tickets/**)', rules['allow'])
        self.assertEqual(given[given.index('--permission-mode') + 1], 'manual')
        self.assertEqual(rules['deny'], [f'Edit(/{self.root}/runs/**)'])  # Two slashes begin a path of the machine.
        said = given[given.index('--append-system-prompt') + 1]
        self.assertNotIn('{{', said)
        self.assertIn('at least 80% of them', said)
        self.assertIn('Only a clear yes to this text counts', said)
        self.assertIn('with templates for the notes, near tickets/ or', said)

    def test_in_a_container_nothing_is_asked_about_and_the_owner_s_word_is_enough(self):
        given = desk.command(self.project, SEATS['orchestrator'], 'tickets/', 'an-id', self.root / 'runs', contained=True)
        self.assertEqual(given[given.index('--permission-mode') + 1], 'auto')
        said = json.loads(given[given.index('--settings') + 1])
        self.assertNotIn('ask', said['permissions'])
        self.assertEqual(said['permissions']['deny'], [f'Edit(/{self.root}/runs/**)'])
        self.assertFalse([rule for rule in said['permissions']['allow'] for word in ('allow', 'answer', 'talk', 'drop', 'commit', 'push')
                          if f' {word}' in rule])  # A rule would let it through without anybody looking at what the owner said.
        judged = said['autoMode']
        self.assertEqual({name: texts[0] for name, texts in judged.items()}, dict.fromkeys(('allow', 'soft_deny', 'hard_deny'), '$defaults'))
        self.assertIn('agreed to in this conversation', judged['allow'][1])
        self.assertIn('factory allow, answer, talk or drop', judged['soft_deny'][1])
        self.assertIn(f'{self.root}/runs', judged['hard_deny'][1])

    def test_the_orchestrator_opens_once_it_has_a_login_and_goes_on_with_its_conversation(self):
        token, opened = self.root / '.config/software-factory/claude.token', []

        def given(_):
            token.parent.mkdir(parents=True)
            token.write_text('a-token 2027-01-01')
        self.commit()
        with mock.patch.dict(os.environ, {'HOME': str(self.root), 'SOFTWARE_FACTORY_WRITER': 'builder'}), \
                mock.patch.object(desk.time, 'sleep', given), \
                mock.patch.object(desk, 'run', lambda *args, **more: opened.append((args[0], more['env']))), \
                mock.patch.object(desk, 'settings', lambda _: None):
            self.assertEqual(main(['desk'], self.project), 0)
            self.assertIn('factory-sandbox login', self.said()[0])
            session = opened[0][0][-2]
            (self.root / '.claude/projects/p').mkdir(parents=True)
            (self.root / f'.claude/projects/p/{session}.jsonl').touch()
            self.assertEqual(main(['desk'], self.project), 0)
        self.assertEqual([call[-3:-1] for call, _ in opened], [['--session-id', session], ['--resume', session]])
        self.assertEqual([call[call.index('--permission-mode') + 1] for call, _ in opened], ['auto', 'auto'])
        self.assertEqual(opened[0][1]['CLAUDE_CODE_OAUTH_TOKEN'], 'a-token')
        kept = json.loads((self.root / '.claude.json').read_text())
        self.assertTrue(kept['hasCompletedOnboarding'])
        self.assertEqual(kept['projects'], {
            str(folder): {'hasTrustDialogAccepted': True} for folder in (self.project, self.root / f'runs/{self.project.name}')})

    def test_outside_a_container_claude_code_asks_the_owner_itself(self):
        self.commit()
        with mock.patch.dict(os.environ, {'HOME': str(self.root)}), mock.patch.object(desk, 'run') as opened, \
                mock.patch.object(desk, 'settings', lambda _: None):
            self.assertEqual(main(['desk'], self.project), 0)
        given = opened.call_args.args[0]
        self.assertEqual(given[given.index('--permission-mode') + 1], 'manual')
        self.assertFalse((self.root / '.claude.json').exists())


if __name__ == '__main__':
    unittest.main()
