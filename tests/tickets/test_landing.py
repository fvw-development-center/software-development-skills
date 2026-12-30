"""From a finished ticket to the main branch: only what was checked, and only if the owner allowed it (ADR-059)."""
import json
import shutil
import time
from types import SimpleNamespace
from unittest import mock
import unittest

from factory import landing, others
from factory.__main__ import main
from factory.harness import HARNESSES
from factory.record import Record, Stopped, Trouble, Waiting
from factory.ticket import Ticket
from support.ticket_play import GOOD, Play, sh

RUN = 'https://github.test/x/actions/runs/7'


def shown(bucket='pass', job=70, run='completed', others=True):
    """What GitHub shows: a workflow with one check, and a check of another service."""
    ended = {'pass': 'success', 'fail': 'failure'}.get(bucket, '')
    return {'checks': [{'name': 'test', 'bucket': bucket, 'link': f'{RUN}/job/{job}'}] * bool(bucket)
            + [{'name': 'other', 'bucket': 'pass', 'link': 'https://ci.test'}] * others,
            'runs': [{'workflowDatabaseId': 1, 'event': 'pull_request', 'workflowName': 'Tests', 'url': RUN, 'status': run,
                      'conclusion': ended if run == 'completed' else ''}] * bool(bucket)}


GREEN, GOING, NONE = shown(), shown('pending', run='in_progress'), shown('', others=False)
ELSEWHERE = shown('')  # Only the other service has said something so far.


def red(job=70):
    return shown('fail', job)


class LandingTest(Play):
    """GitHub is a list of what it shows, one after the other each time that the ticket waits."""

    def setUp(self):
        super().setUp()
        self.state, self.checks, self.asked, self.opened, self.head, self.late = 'OPEN', GREEN, [], [], None, 0
        self.then = []
        self.looks, self.base, self.takes = 0, 'main', 'MERGED'
        clock = SimpleNamespace(monotonic=lambda: time.monotonic() + self.late, time=lambda: time.time() + self.late, sleep=self.sleeps)
        for module, name, stand_in in ((landing, 'run', self.gh), (others, 'run', self.gh), (landing, 'time', clock)):
            patch = mock.patch.object(module, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch('factory.ticket.pull_request', self.opens)
        patch.start()
        self.addCleanup(patch.stop)

    def opens(self, place, job, head, body):
        self.opened.append(head)
        self.head = head
        return 'link'

    def sleeps(self, seconds):
        self.stood, self.late, self.looks = Record(self.root / 'runs/toy/toy-t-001').stands()[0], self.late + seconds, self.looks + 1
        self.assertLess(self.looks, 300, 'it waits for ever')
        if self.then:
            self.then.pop(0)()

    def gh(self, *command, cwd):
        if command[1:3] == ('pr', 'view'):
            if self.state == 'silent':
                raise Trouble('gh: no network')
            return self.state if 'state' in command else json.dumps(
                {'headRefOid': self.head, 'baseRefName': self.base, 'statusCheckRollup': self.checks['checks']})
        if command[1:3] in (('pr', 'checks'), ('run', 'list')):
            return json.dumps(self.checks[{'checks': 'checks', 'list': 'runs'}[command[2]]])
        self.asked.append(command[1:])
        if command[1:3] == ('pr', 'merge'):
            self.state = self.takes
        return 'E: port is taken' if command[1:3] == ('run', 'view') else ''

    def workflow(self):
        sh('mkdir -p .github/workflows && echo x > .github/workflows/test.yml && git add -A && git commit -qm workflow', self.project)

    def shows(self, checks):
        return lambda: setattr(self, 'checks', checks)

    def allow(self, *what):
        ticket = self.ticket()
        ticket.record.allow(what)
        ticket.record.end()

    def lands(self):
        self.allow('pull_request', 'merge')
        return self.play()

    def again(self):
        """The same project, and a run that begins at the beginning."""
        shutil.rmtree(self.root / 'runs/toy/toy-t-001')
        self.state, self.checks, self.asked, self.opened, self.then, self.late, self.looks = 'OPEN', GREEN, [], [], [], 0, 0

    def lands_with_a_fault(self):
        self.says['last-reader-1-c'] = {'scenarios': [{'scenario': 'Halve a number', 'met': False}], 'findings': [
            self.finding(blocks=False)]}
        self.decides('last-reader-1-checker', ('last-reader-1-c-F1', 'later', 'rare'))
        with self.assertRaisesRegex(Waiting, 'Not met, says the last reader: Halve a number'):
            self.lands()

    def merges(self):
        return [asked for asked in self.asked if asked[:2] == ('pr', 'merge')]

    def test_it_merges_what_was_checked_once_everything_is_green(self):
        self.checks, self.then = NONE, [self.shows(GOING), self.shows(GREEN)]
        self.workflow()
        ticket = self.lands()
        head = ticket.checks.head()
        self.assertEqual(self.stood, 'waits for the checks on GitHub')
        self.assertEqual(self.merges(), [('pr', 'merge', 'link', '--squash', '--match-head-commit', head)])
        self.assertEqual(ticket.record.stands()[0], 'merged')
        self.assertEqual(ticket.record.lines()[-1]['step'], 'MERGED')

    def test_what_was_allowed_before_the_run_can_be_taken_back_before_it_too(self):
        self.commit()
        with mock.patch.object(Ticket, 'ready', lambda ticket: self.fail('it does not have to be ready')):
            self.assertEqual(main(['allow', 'toy-t-001', 'pull_request', 'merge', 'issues'], self.project), 0)
            self.assertEqual(main(['forbid', 'toy-t-001', 'merge'], self.project), 0)
        self.assertEqual(self.ticket().record.allowed(), ['issues', 'pull_request'])

    def test_nothing_is_merged_that_the_owner_did_not_allow(self):
        self.allow('pull_request')
        self.assertEqual(self.play().record.stands()[0], 'finished')
        self.assertEqual(self.merges(), [])
        self.checks = GOING
        self.then = [lambda: Record(self.root / 'runs/toy/toy-t-001').allow(['merge'], yes=False)]
        self.lands()  # The owner took it back while it waited.
        self.assertEqual(self.merges(), [])

    def test_a_pull_request_with_other_commits_is_not_merged(self):
        self.then = [lambda: setattr(self, 'late', 10000)]
        with mock.patch.object(self, 'opens', lambda *_: 'link'), mock.patch('factory.ticket.pull_request', lambda *_: 'link'):
            self.head = 'f' * 40
            with self.assertRaisesRegex(Trouble, 'ffffffffffff, which the factory did not check'):
                self.lands()
        self.assertEqual(self.merges(), [])

    def test_the_main_branch_moved_so_it_is_taken_in_and_checked_first(self):
        self.checks = GOING

        def moves():
            (self.project / 'src/late.py').write_text('def late(a): return a + 1\n')
            sh('git add -A && git commit -qm late', self.project)
            self.checks = GREEN
        self.then = [moves]
        ticket = self.lands()
        self.assertEqual(len(self.opened), 2)
        self.assertEqual(self.merges()[0][-1], self.opened[1])
        self.assertIn('late', ticket.checks.show(self.opened[1], 'src/late.py'))
        self.assertIn('after-1-check-1: full check', [one['step'] for one in ticket.record.lines()])

    def test_failed_checks_on_github_run_again_or_go_to_the_builder(self):
        self.checks = red()
        self.way('after-1', 'again', 'the port was taken')
        self.way('after-2', 'correct', 'use a free port')
        self.do('after-2.1', {'src/half.py': GOOD.replace('return 0', 'return n')})

        def green():
            self.checks = GREEN
        self.then = [self.shows(red(71)), green]
        opens = self.opens

        def pushed(*given):
            if self.opened:
                self.checks = GOING
            return opens(*given)
        with mock.patch('factory.ticket.pull_request', pushed):
            ticket = self.lands()
        self.assertIn(('run', 'rerun', '7', '--failed'), self.asked)
        self.assertIn('port is taken', self.told['after-1-orchestrator'])
        self.assertIn('use a free port', self.told['after-2.1'])
        self.assertIn('after-2-review-1-c', self.calls)  # It is read again, because it is another change now.
        self.assertEqual(self.merges()[0][-1], ticket.checks.head())
        self.assertEqual(len(self.opened), 2)
        self.assertEqual(self.calls[-1], 'after-2-report')
        self.assertFalse(ticket.reading.folder.exists())

    def test_whoever_decides_about_failed_checks_sees_the_files_of_that_commit(self):
        self.allow('pull_request')
        self.play()  # It ended, and what the readers saw was cleared away.
        self.checks = red()
        self.way('after-1', 'again', 'the port was taken')
        self.does['after-1-orchestrator'] = 'grep -q "def half" src/half.py && test -f CHANGE.patch && touch ../seen'
        self.then = [self.shows(GREEN)]
        ticket = self.lands()
        self.assertTrue((ticket.reading.folder.parent / 'seen').exists())
        self.assertEqual(ticket.record.stands()[0], 'merged')

    def test_whoever_is_asked_while_a_new_text_is_taken_in_sees_that_text(self):
        self.play()
        note = self.project / 'tickets/TOY-T-001-halve.md'
        note.write_text(note.read_text().replace('Scenario:', 'It also halves zero.\n\nScenario:', 1))
        with self.assertRaisesRegex(Waiting, 'has changed'):
            self.play()
        self.answer('yes')
        self.says['after-1.1'] = 'STOPPED: puzzled'
        self.way('after-1.1-stopped', 'continue', 'zero stays zero')
        self.does['after-1.1-stopped-orchestrator'] = 'grep -q "halves zero" tickets/TOY-T-001-halve.md'
        self.play()
        self.assertNotIn('after-1.1-stopped-orchestrator-again', self.calls)
        self.assertIn('zero stays zero', self.told['after-1.2'])

    def test_a_correction_that_was_cut_off_goes_on_before_the_main_branch_is_looked_at(self):
        self.checks = red()
        self.way('after-1', 'correct', 'use a free port')
        self.says['after-1.1'] = 'STOPPED: puzzled'
        self.way('after-1.1-stopped', 'ask_owner', 'Which port?')
        with self.assertRaises(Waiting):
            self.lands()
        (self.project / 'src/late.py').write_text('LATE = 1\n')
        self.commit()
        self.answer('any')
        self.checks = GREEN
        before = len(self.calls)
        ticket = self.play()
        self.assertEqual(self.calls[before], 'after-1.2')
        self.assertIsNotNone(ticket.checks.show(ticket.checks.head(), 'src/late.py'))
        self.assertEqual(ticket.record.stands()[0], 'merged')

    def test_the_owner_hears_of_faults_before_a_merge(self):
        self.lands_with_a_fault()
        self.answer('no')
        self.assertEqual(self.play().record.stands()[0], 'finished')
        self.assertEqual(self.merges(), [])

    def test_a_gap_in_the_tests_that_was_put_off_does_not_stop_a_merge(self):
        for proof in (self.mutant(), {'kind': 'quote', 'path': 'docs/architecture/proof.md', 'content': 'Halve a number'}):
            step = 'code-review-1' if proof['kind'] == 'mutant' else 'design-review-1'
            self.finds(f'{step}-a', self.finding(proof=proof))
            self.decides(f'{step}-checker', (f'{step}-a-F1', 'later', 'rare'))
            with self.subTest(proof['kind']):
                ticket = self.lands()
                self.assertEqual([f.get('holds') for f in ticket.record.put_off()], [True])
                self.assertEqual(ticket.record.stands()[0], 'merged')
            self.again()
            self.says.clear()

    def test_a_test_that_shows_what_was_only_a_remark_before_stops_the_merge(self):
        self.finds('design-review-1-a', self.finding(proof={'kind': 'quote', 'path': 'docs/architecture/proof.md', 'content': 'Halve a number'}))
        self.decides('design-review-1-checker', ('design-review-1-a-F1', 'later', 'rare'))
        self.finds('code-review-1-a', self.finding(title='It goes wrong', proof=self.a_test()))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'same', 'one cause', {'same_as': 'design-review-1-a-F1'}))
        with self.assertRaisesRegex(Waiting, 'put off: It goes wrong'):
            self.lands()
        self.assertEqual(self.merges(), [])

    def test_checks_that_never_start_are_a_question_and_a_silent_github_is_waited_for(self):
        self.workflow()
        self.checks = NONE
        self.then = [lambda: setattr(self, 'state', 'silent'), lambda: setattr(self, 'state', 'OPEN'),
                     lambda: setattr(self, 'late', 10000)]
        with self.assertRaisesRegex(Waiting, 'starts no workflow'):
            self.lands()
        self.answer('yes')
        self.assertEqual(self.play().record.stands()[0], 'merged')

    def test_it_waits_until_all_checks_are_there(self):
        self.workflow()
        head = lambda: self.merges() == [] or self.fail('merged too early')
        for before in (ELSEWHERE, {**GREEN, 'runs': GOING['runs']},  # Between two jobs of a workflow all that shows is green.
                       {**GREEN, 'runs': [*GREEN['runs'], *GOING['runs']]}):  # The older of two runs goes on.
            self.checks, self.then = before, [head] * 5 + [self.shows(GREEN)]
            with self.subTest(before['runs']):
                self.assertEqual(self.lands().record.stands()[0], 'merged')
                self.assertGreaterEqual(self.looks, 7)
            self.again()

    def test_a_project_without_workflows_has_to_stay_green_for_a_while(self):
        self.checks, self.then = NONE, [lambda: None, lambda: None, self.shows(shown('pending', others=False)), self.shows(ELSEWHERE)]
        self.lands()
        self.assertGreaterEqual(self.looks, 4 + landing.CALM // 30)

    def test_a_yes_counts_only_for_the_faults_that_the_owner_saw(self):
        self.lands_with_a_fault()
        self.answer('yes')
        self.checks, self.then = red(), []
        self.way('after-1', 'correct', 'use a free port')
        self.do('after-1.1', {'src/half.py': GOOD.replace('return 0', 'return n')})
        self.says['after-1-review-1-c'] = {'scenarios': [{'scenario': 'Halve a number', 'met': True}], 'findings': [
            self.finding(title='Another one', proof=self.a_test())]}
        self.decides('after-1-review-1-checker', ('after-1-review-1-c-F1', 'later', 'rare'))
        with self.assertRaisesRegex(Waiting, 'Another one'):
            self.play()
        self.assertEqual(self.merges(), [])

    def test_a_failure_that_does_not_go_away_ends_with_the_owner(self):
        for way in ('again', 'correct'):  # Nothing runs again, and the builder commits nothing.
            self.checks = red() if way == 'correct' else {**red(), 'checks': [
                {'name': 'other', 'bucket': 'fail', 'link': 'https://ci.test'}], 'runs': GREEN['runs']}
            for turn in range(1, 9):
                self.way(f'after-{turn}', way, 'try it')
            with self.subTest(way), self.assertRaisesRegex(Waiting, 'nothing has run again since'):
                self.lands()
            self.assertEqual(self.merges(), [])
            self.again()

    def test_a_no_and_a_stop_hold_also_when_the_question_does_not_come_up_again(self):
        self.workflow()
        for answer in ('no', 'stop'):
            with self.subTest(answer):
                self.checks = NONE
                with self.assertRaises(Waiting):
                    self.lands()
                self.answer(answer)
                self.checks = GREEN
                if answer == 'stop':
                    with self.assertRaises(Stopped):
                        self.play()
                if answer == 'no':
                    self.assertEqual(self.play().record.stands()[0], 'finished')
                self.assertEqual(self.merges(), [])
                if answer == 'no':
                    self.checks = NONE
                    with self.assertRaises(Waiting):  # Allowed again, it is a new question.
                        self.lands()
                self.again()

    def test_a_yes_does_not_count_for_another_text_of_the_ticket(self):
        self.lands_with_a_fault()
        self.answer('yes')
        self.checks, note = NONE, self.project / 'tickets/TOY-T-001-halve.md'

        def rewrites():
            note.write_text(note.read_text().replace('Then 4', 'Then 5'))
            self.commit()
        self.then = [rewrites]
        with self.assertRaisesRegex(Waiting, 'has changed on'):
            self.play()
        self.answer('yes')
        self.says['after-1-review-1-c'] = {**self.says['last-reader-1-c']}
        self.decides('after-1-review-1-checker', ('after-1-review-1-c-F1', 'later', 'rare'))
        with self.assertRaisesRegex(Waiting, 'Not met, says the last reader'):
            self.play()
        self.assertEqual(self.merges(), [])

    def test_a_merge_that_github_accepted_has_an_hour_from_then_on(self):
        self.workflow()
        self.checks, self.then = GOING, [lambda: setattr(self, 'late', 9000), self.shows(GREEN)]
        with mock.patch.object(self, 'takes', 'OPEN'), self.assertRaisesRegex(Trouble, 'an hour ago'):
            self.lands()
        self.assertGreater(self.late, 9000 + landing.LONG)
        self.assertEqual(self.play().record.stands()[0], 'merged')  # Another start asks again.

    def test_what_was_merged_by_hand_is_not_published_again(self):
        self.checks = red()
        self.way('after-1', 'correct', 'use a free port')
        self.do('after-1.1', {'src/half.py': GOOD.replace('return 0', 'return n')})
        ask = self.agent

        def merges(message, place):
            self.state = 'MERGED' if message.step == 'after-1.1' else self.state
            return ask(message, place)
        with mock.patch.dict(HARNESSES, claude=merges):
            ticket = self.lands()
        self.assertEqual((len(self.opened), self.merges(), ticket.record.stands()[0]), (1, [], 'merged'))

    def test_a_closed_pull_request_is_not_opened_again(self):
        self.checks = red()
        self.way('after-1', 'correct', 'use a free port')
        self.do('after-1.1', {'src/half.py': GOOD.replace('return 0', 'return n')})
        ask = self.agent

        def closes(message, place):
            self.state = 'CLOSED' if message.step == 'after-1.1' else self.state
            return ask(message, place)
        with mock.patch.dict(HARNESSES, claude=closes):
            ticket = self.lands()
        self.assertEqual((len(self.opened), self.merges()), (1, []))
        self.assertIn('NOT PUBLISHED AGAIN, the pull request was closed', [one['step'] for one in ticket.record.lines()])

    def test_a_pull_request_into_another_branch_is_not_merged(self):
        self.base = 'elsewhere'
        with self.assertRaisesRegex(Trouble, 'goes into elsewhere, and it was checked for main'):
            self.lands()
        self.assertEqual(self.merges(), [])

    def test_a_pull_request_that_was_closed_ends_the_wait(self):
        self.checks, self.then = GOING, [lambda: setattr(self, 'state', 'CLOSED')]
        ticket = self.lands()
        self.assertEqual(ticket.record.lines()[-1]['step'], 'the pull request was closed')


if __name__ == '__main__':
    unittest.main()
