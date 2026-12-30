"""A ticket from start to end, with stand-ins for the agents."""
from contextlib import nullcontext
import json
import unittest

from factory.__main__ import main
from factory.record import Stopped, Trouble, Waiting
from factory.settings import Home, omp_models, open_job
from support.ticket_play import GOOD, MINUS, NOTE, Play, sh


class WholeTicketTest(Play):
    def test_a_clean_ticket_asks_nobody_and_is_not_published_without_permission(self):
        ticket = self.play()
        groups = [sorted(self.calls[a:b]) for a, b in ((0, 1), (1, 3), (3, 4), (4, 7), (7, 8), (8, 9))]
        self.assertEqual(groups, [['design.1'], ['design-review-1-a', 'design-review-1-b'], ['build.1'],
                                  ['code-review-1-a', 'code-review-1-b', 'code-review-1-o'], ['last-reader-1-c'], ['report']])
        self.assertEqual(len(self.calls), 9)
        self.assertEqual(ticket.record.state['score'], 100)
        log = (ticket.record.folder / 'log.jsonl').read_text()
        self.assertIn('READY, NOT PUBLISHED', log)
        self.assertEqual((log.count('planted bugs"'), log.count(': full check"')), (1, 1))
        self.assertNotIn('{{', ''.join(self.told.values()))
        self.assertIn('All is well', (ticket.record.folder / 'report.md').read_text())
        self.assertEqual(sorted(path.name for path in ticket.record.folder.iterdir()),
                         ['job.json', 'log.jsonl', 'progress.txt', 'project', 'report.md', 'state.json', 'tmp'])

    def test_a_finished_run_does_nothing_twice(self):
        self.play()
        before = list(self.calls)
        self.play()
        self.assertEqual(self.calls, before)

    def test_a_run_keeps_the_start_and_the_settings_it_began_with(self):
        first = self.play().job
        self.settings['min_score'] = 5
        self.assertEqual(self.ticket().job, first)

    def test_an_interrupted_agent_is_told_so_and_finished_steps_stay(self):
        self.does['build.1'] = 'exit 1'
        with self.assertRaises(Trouble):
            self.play()
        self.build()
        self.play()
        self.assertTrue(self.told['build.1'].startswith('You were interrupted'))
        self.assertEqual(self.calls.count('design.1'), 1)

    def test_an_answer_that_is_not_json_is_asked_for_again(self):
        self.says.update({'code-review-1-b': 'I found nothing.',
                          'code-review-1-b-again': 'Here:\n~~~json\n{"findings": []}\n~~~'})
        self.play()
        self.assertIn('cannot be used', self.told['code-review-1-b-again'])

    def test_the_last_reader_answers_for_every_scenario(self):
        self.finds('last-reader-1-c')
        self.says['last-reader-1-c-again'] = {'scenarios': [{'scenario': 'halve a  number', 'met': True}], 'findings': []}
        self.play()
        self.assertIn("['Halve a number']", self.told['last-reader-1-c-again'])

    def test_what_the_last_check_refuses_is_corrected_and_read_again_if_the_product_changed(self):
        self.says['last-reader-1-c'] = {'scenarios': [{'scenario': 'Halve a number', 'met': False}],
                                        'findings': [self.finding(proof=self.a_test())]}
        self.decides('last-reader-1-checker', ('last-reader-1-c-F1', 'fix_now', 'yes'))
        fixed = GOOD.replace('n == 0', 'n < 0')
        self.do('last-reader-1-fix.1', {'src/half.py': fixed + '# FORBIDDEN\n', 'test/unit/test_half.py': MINUS})
        self.do('final-1-repair-1.1', {'src/half.py': fixed})
        self.play()
        self.assertEqual([call for call in self.calls[-6:] if not call.endswith('-o')],
                         ['last-reader-2-c', 'final-1-repair-1.1', 'final-recheck-1-1-c', 'report'])


class StartTest(Play):
    def test_the_copy_has_the_history_a_branch_of_its_own_and_no_remote(self):
        ticket = self.copied()
        self.assertEqual(sh('git branch --format="%(refname:short)"; git remote', ticket.job.repo), 'factory/toy-t-001')
        self.assertEqual(ticket.checks.head(), ticket.job.start)
        self.assertEqual(sh('git branch --show-current; git status --porcelain', self.project), 'main')

    def test_a_copy_that_broke_off_halfway_is_made_again(self):
        self.settings['commands']['setup'] = 'test -e ../../../../go || { touch half-made; false; }'
        with self.assertRaises(Trouble):
            self.copied()
        (self.root / 'go').touch()
        ticket = self.copied()
        self.assertEqual(ticket.checks.git('status --porcelain'), '')

    def test_a_command_that_does_not_work_shows_before_any_agent_starts_and_can_be_corrected(self):
        good = dict(self.settings['commands'])
        for name, wrong, said in (('full', 'false', 'fails before any change'), ('types', 'nope', 'commands.types fails'),
                                  ('one_test', 'nope {path}', 'commands.one_test fails'),
                                  ('mutation', 'false', 'commands.mutation leaves no usable'),
                                  ('mutation_report', 'other.json', 'commands.mutation leaves no usable')):
            self.settings['commands'] = {**good, name: wrong}
            with self.subTest(name), self.assertRaisesRegex(Trouble, said):
                self.play()
        self.assertEqual(self.calls, [])
        self.settings['commands'] = good
        self.play()
        self.assertIn('report', self.calls)

    def test_it_starts_at_the_newest_commit_of_the_remote(self):
        self.commit()
        sh('git init -q --bare -b main ../remote.git && git remote add origin ../remote.git && git push -q origin main && '
           'git clone -q ../remote.git ../other && cd ../other && git config user.name o && git config user.email o@localhost && '
           'echo new > new && git add new && git commit -qm new && git push -q', self.project)
        self.assertEqual(self.ticket().job.start, sh('git rev-parse main', self.root / 'remote.git'))

    def test_two_folders_of_one_name_do_not_share_a_run(self):
        self.play()
        self.project = self.project.rename(self.root / 'elsewhere')
        (self.root / 'second').mkdir()
        self.project = self.project.rename(self.root / 'second/toy')
        with self.assertRaisesRegex(Trouble, 'another folder with the same name'):
            self.ticket()

    def test_a_permission_before_the_start_is_only_for_that_folder(self):
        self.commit()
        self.assertEqual(main(['allow', 'toy-t-001', 'pull_request'], self.project), 0)
        self.project = self.project.rename(self.root / 'elsewhere')
        (self.root / 'second').mkdir()
        self.project = self.project.rename(self.root / 'second/toy')
        with self.assertRaisesRegex(Trouble, 'another folder with the same name'):
            self.ticket()

    def test_only_a_ticket_that_is_ready_is_built(self):
        note = self.project / 'tickets/TOY-T-001-halve.md'
        for status, starts in (('Draft', False), ('"Ready"', True)):
            note.write_text(f'---\nid: TOY-T-001\nstatus: {status}\n---\n{NOTE}')
            with self.subTest(status), nullcontext() if starts else self.assertRaisesRegex(Trouble, 'is Draft on main'):
                self.assertEqual(self.ticket().job.title, 'Halve numbers')


class UpdateTest(Play):
    def test_a_run_goes_on_with_a_version_that_does_not_know_all_of_its_settings_any_more(self):
        self.play()
        kept = self.root / 'runs/toy/toy-t-001/job.json'
        saved = json.loads(kept.read_text())
        kept.write_text(json.dumps({**saved, 'gone': 1, 'settings': {**saved['settings'], 'gone_too': 2}}))
        self.assertEqual(self.play().record.stands()[0], 'finished')


class HelpTest(Play):
    """What reaches the orchestrator, and what only the owner may answer."""

    def test_stop_ends_the_run(self):
        self.says['design.1'] = 'STOPPED: which way to round?'
        self.way('design.1-stopped', 'ask_owner', 'Up or down?')
        with self.assertRaisesRegex(Waiting, r'Up or down\?'):
            self.play()
        self.answer('Stop.')
        with self.assertRaises(Stopped):
            self.play()
        self.assertEqual(self.calls, ['design.1', 'design.1-stopped-orchestrator'])

    def test_an_agent_that_stops_is_helped_by_the_orchestrator_then_by_the_owner(self):
        self.says.update({f'build.{turn}': f'STOPPED: puzzled {turn}' for turn in (1, 2, 3)})
        del self.does['build.1']
        self.build('build.4')
        self.way('build.1-stopped', 'continue', 'round down')
        self.way('build.2-stopped', 'restart', 'try afresh')
        with self.assertRaisesRegex(Waiting, 'puzzled 3'):
            self.play()
        self.assertIn('round down', self.told['build.2'])
        self.assertIn('You are the only developer', self.told['build.3'])
        self.assertIn('try afresh', self.told['build.3'])
        self.answer('use floor')
        ticket = self.play()
        self.assertIn('use floor', self.told['build.4'])
        self.assertNotEqual(ticket.record.state['writers']['builder'], 'builder')
        self.assertEqual([d['decision'] for d in ticket.record.state['decided']], ['continue', 'restart'])
        first, second = self.told['build.1-stopped-orchestrator'], self.told['build.2-stopped-orchestrator']
        for text in ('What the owner wants', 'design-review-1: result', 'puzzled 1'):
            self.assertIn(text, first)
        self.assertIn('build.1-stopped', second)
        self.assertNotIn('What the owner wants', second)
        self.assertNotIn('design-review-1: result', second)

    def test_the_orchestrator_decides_only_so_often(self):
        self.settings['limits']['decisions'] = 0
        self.says['design.1'] = 'STOPPED: which way?'
        with self.assertRaises(Waiting):
            self.play()
        self.assertEqual(self.calls, ['design.1'])

    def test_three_refusals_wake_the_orchestrator(self):
        for step in ('build.1', 'build-repair-1.1', 'build-repair-2.1'):
            self.do(step, {'src/half.py': GOOD, 'note': step})
        self.way('build-refused-3', 'continue', 'write the test')
        self.build('build-repair-3.1')
        self.play()
        self.assertIn('write the test', self.told['build-repair-3.1'])

    def test_more_time_is_given_once_and_then_the_owner_is_asked(self):
        self.settings['limits']['ticket_minutes'] = 1
        self.way('time-1', 'yes')
        ticket = self.ticket()
        ticket.record.state['minutes'] = 1.2
        ticket.reading.folder.mkdir(parents=True)
        ticket.orchestrator.in_time()
        self.assertEqual(len(ticket.record.state['decided']), 1)
        ticket.record.state['minutes'] = 2.2
        with self.assertRaisesRegex(Waiting, 'its limit'):
            ticket.orchestrator.in_time()
        for unclear in ('No', 'No, end it here', 'stop at the first error'):
            with self.subTest(unclear), self.assertRaisesRegex(Trouble, 'yes: it goes on\n  stop: the ticket ends here'):
                ticket.record.answer(unclear)
        ticket.record.answer('yes')
        ticket.orchestrator.in_time()
        ticket.record.state.update(minutes=9.2, done={**ticket.record.state['done'], 'finished': 'x'})
        ticket.orchestrator.in_time()  # What is finished uses no more time.

    def test_the_owner_talks_to_it_while_the_run_goes_on(self):
        self.says['design.1'] = 'STOPPED: which way?'
        self.way('design.1-stopped', 'ask_owner', 'Up or down?')
        self.says['talk'] = 'It waits for you.'
        with self.assertRaises(Waiting):
            self.play()
        running = self.ticket()
        state = (running.record.folder / 'state.json').read_text()
        self.assertEqual(main(['talk', 'TOY-T-001', 'I prefer', 'speed'], self.project), 0)
        self.assertEqual(self.print.call_args.args, ('It waits for you.',))
        self.assertIn('Up or down?', self.told['talk'])
        self.assertEqual((running.record.folder / 'state.json').read_text(), state)
        self.assertEqual(main(['ask', 'TOY-T-001', 'Which one', 'is cheaper?'], self.project), 0)
        self.assertIn('It is not the owner', self.told['talk'])
        self.assertEqual(running.status()['tokens']['asked beside it']['out'], 10)
        running.record.end()
        self.answer('down')
        self.play()
        self.assertIn('I prefer speed', self.told['report'])
        self.assertNotIn('cheaper', self.told['report'])

    def test_the_command_line_names_the_question_and_how_to_answer(self):
        self.settings['limits']['decisions'] = 0
        self.says['design.1'] = 'STOPPED: which way?'
        self.commit()
        self.assertEqual(main(['run', 'toy-t-001'], self.project), 3)
        self.assertIn('factory answer toy-t-001', self.print.call_args.args[0])
        self.assertEqual(main(['answer', 'toy-t-001', 'stop'], self.project), 0)
        self.assertEqual(main(['run', 'toy-t-001'], self.project), 4)
        self.assertEqual(main(['run', 'toy-t-009'], self.project), 1)
        self.assertEqual(main(['allow', 'toy-t-001', 'deploy'], self.project), 2)
        self.assertEqual(main(['allow', 'toy-t-001', 'merge'], self.project), 1)  # Only together with a pull request.
        self.assertEqual(main(['allow', 'toy-t-001', 'merge', 'pull_request'], self.project), 0)
        self.assertEqual(main(['forbid', 'toy-t-001', 'merge'], self.project), 0)
        self.assertEqual(self.ticket().record.allowed(), ['pull_request'])
        self.assertEqual(main(['allow', 'toy-t-001', 'merge'], self.project), 0)
        self.assertEqual(main(['forbid', 'toy-t-001', 'pull_request'], self.project), 0)
        self.assertEqual(self.ticket().record.allowed(), [])  # No merge without a pull request.

    def listed(self):
        self.assertEqual(main(['list'], self.project), 0)
        return json.loads(self.print.call_args.args[0])

    def test_a_ticket_is_finished_only_with_its_report_and_shown_before_it_is_ready(self):
        self.says.update({'report': 'no JSON', 'report-again': 'no JSON'})
        ticket = self.ticket()
        self.assertEqual((self.listed()['stands'], self.listed()['title']), ('works', ''))
        ticket.record.end()
        self.assertEqual(main(['run', 'toy-t-001'], self.project), 1)
        self.assertEqual((self.listed()['stands'], self.listed()['title']), ('stands still', 'Halve numbers'))
        self.says.clear()
        self.assertEqual(main(['run', 'toy-t-001'], self.project), 0)
        self.assertEqual(self.listed()['stands'], 'finished')

    def test_the_settings_are_those_of_the_main_branch_and_not_of_the_checkout(self):
        self.commit()
        self.settings['seats']['builder'] = {'harness': 'omp', 'model': 'openai-codex/new', 'effort': 'high'}
        self.settings.update(docs='docs', tickets='tickets')  # Without the slash.
        self.commit()
        sh('git checkout -q -b old HEAD~1 && git rm -q factory.json && git commit -qm x', self.project)
        self.assertIn('openai-codex/new', omp_models(self.project))
        (self.project / 'factory.json').write_text('{"base": "main", "seat": "a setting that is corrected on main"}')
        self.assertIn('openai-codex/new', omp_models(self.project))
        job = open_job(Home.here(), self.project, 'TOY-T-001')
        self.assertEqual((job.settings.docs, job.file), ('docs/', 'tickets/TOY-T-001-halve.md'))

    def test_a_ticket_without_a_run_has_no_status_and_gets_none(self):
        self.commit()
        self.assertEqual(main(['status', 'toy-t-001'], self.project), 1)
        self.assertFalse((self.root / 'runs/toy').exists())

    def test_the_owner_allows_something_while_the_run_goes_on(self):
        ticket = self.play()
        ticket.record.begin()
        self.assertEqual(main(['allow', 'toy-t-001', 'issues'], self.project), 0)
        self.assertEqual(ticket.record.allowed(), ['issues'])

    def test_everybody_who_judges_reads_the_same_words_on_likelihood(self):
        prompts = self.ticket().prompts
        words = prompts.text('weight.md')
        for name in ('design-review', 'code-review', 'before', 'checker', 'orchestrator', 'disputed'):
            self.assertIn(words, prompts.fill(f'{name}.md'))


if __name__ == '__main__':
    unittest.main()
