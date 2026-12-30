"""From a finished ticket to the main branch: only what was checked, and only if the owner allowed it (ADR-059)."""
import json
import time
from types import SimpleNamespace
from unittest import mock
import unittest

from factory import landing, others
from factory.record import Record, Trouble, Waiting
from support.ticket_play import GOOD, Play, sh

GREEN = [{'name': 'test', 'status': 'COMPLETED', 'conclusion': 'SUCCESS', 'detailsUrl': 'https://github.test/x/actions/runs/7/job/70'},
         {'context': 'other', 'state': 'SUCCESS', 'targetUrl': 'https://ci.test'}]
RUNS = [{'name': 'test', 'status': 'IN_PROGRESS', 'conclusion': '', 'detailsUrl': 'https://github.test/x/actions/runs/7/job/70'}]


def red(job=70):
    return [{**GREEN[0], 'conclusion': 'FAILURE', 'detailsUrl': f'https://github.test/x/actions/runs/7/job/{job}'}, GREEN[1]]


class LandingTest(Play):
    """GitHub is a list of what it shows, one after the other each time that the ticket waits."""

    def setUp(self):
        super().setUp()
        self.state, self.checks, self.asked, self.opened, self.head, self.late = 'OPEN', GREEN, [], [], None, 0
        self.then = []
        clock = SimpleNamespace(monotonic=lambda: time.monotonic() + self.late, sleep=self.sleeps)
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

    def sleeps(self, _):
        self.stood = Record(self.root / 'runs/toy/toy-t-001').stands()[0]
        self.then.pop(0)()

    def gh(self, *command, cwd):
        if command[1:3] == ('pr', 'view'):
            if self.state == 'silent':
                raise Trouble('gh: no network')
            return self.state if 'state' in command else json.dumps({'headRefOid': self.head, 'statusCheckRollup': self.checks})
        self.asked.append(command[1:])
        if command[1:3] == ('pr', 'merge'):
            self.state = 'MERGED'
        return 'E: port is taken' if command[1:3] == ('run', 'view') else ''

    def shows(self, checks):
        return lambda: setattr(self, 'checks', checks)

    def allow(self, *what):
        ticket = self.ticket()
        ticket.record.allow(what)
        ticket.record.end()

    def lands(self):
        self.allow('pull_request', 'merge')
        return self.play()

    def merges(self):
        return [asked for asked in self.asked if asked[:2] == ('pr', 'merge')]

    def test_it_merges_what_was_checked_once_everything_is_green(self):
        self.checks, self.then = [], [self.shows(RUNS), self.shows(GREEN)]
        sh('mkdir -p .github/workflows && echo x > .github/workflows/test.yml', self.project)
        ticket = self.lands()
        head = ticket.checks.head()
        self.assertEqual(self.stood, 'waits for the checks on GitHub')
        self.assertEqual(self.merges(), [('pr', 'merge', 'link', '--squash', '--match-head-commit', head)])
        self.assertEqual(ticket.record.stands()[0], 'merged')
        self.assertEqual(ticket.record.lines()[-1]['step'], 'MERGED')

    def test_nothing_is_merged_that_the_owner_did_not_allow(self):
        self.allow('pull_request')
        self.assertEqual(self.play().record.stands()[0], 'finished')
        self.assertEqual(self.merges(), [])
        self.checks = RUNS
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
        self.checks = RUNS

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
                self.checks = RUNS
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
        self.says['last-reader-1-c'] = {'scenarios': [{'scenario': 'Halve a number', 'met': False}], 'findings': [
            self.finding(blocks=False)]}
        self.decides('last-reader-1-checker', ('last-reader-1-c-F1', 'later', 'rare'))
        with self.assertRaisesRegex(Waiting, 'Not met, says the last reader: Halve a number'):
            self.lands()
        self.answer('no')
        self.assertEqual(self.play().record.stands()[0], 'finished')
        self.assertEqual(self.merges(), [])

    def test_checks_that_never_start_are_a_question_and_a_silent_github_is_waited_for(self):
        sh('mkdir -p .github/workflows && echo x > .github/workflows/test.yml', self.project)
        self.checks = []
        self.then = [lambda: setattr(self, 'state', 'silent'), lambda: setattr(self, 'state', 'OPEN'),
                     lambda: setattr(self, 'late', 10000)]
        with self.assertRaisesRegex(Waiting, 'starts no checks'):
            self.lands()
        self.answer('yes')
        self.assertEqual(self.play().record.stands()[0], 'merged')

    def test_a_pull_request_that_was_closed_ends_the_wait(self):
        self.checks, self.then = RUNS, [lambda: setattr(self, 'state', 'CLOSED')]
        ticket = self.lands()
        self.assertEqual(ticket.record.lines()[-1]['step'], 'the pull request was closed')


if __name__ == '__main__':
    unittest.main()
