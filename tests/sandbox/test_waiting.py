"""Which factory `factory-sandbox list` shows as waiting for its owner, and for what (ADR-047, ADR-056)."""
import sys
import unittest

from support import ROOT
from support.sandbox_docker import SandboxFixture

sys.path.insert(0, str(ROOT / 'src/sandbox'))
from sandboxlib import waiting
from sandboxlib.host import Refused, run


def agent(state, pane='w1:p1', **fields):
    return dict(dict(agent='claude', agent_status=state, pane_id=pane, workspace_id='w1', cwd='/factory/work', name='dem-owner'), **fields)


class WaitingTest(SandboxFixture):
    def shows(self, name='one'):
        row, = [line for line in self.sandbox('list').splitlines() if line.startswith(f'{name} ') and not line.endswith(':')]
        return row

    def test_a_question_comes_first_and_shows_its_last_lines(self):
        screen = 'old\n' * 20 + '\x1b[31m¿Publico la versión?\x1b[0m\x07\n\x1b]52;c;c3RvbGVu\x07 1. Sí\n'
        self.factories(one=dict(agents=[agent('working', 'w1:p2'), agent('blocked')], screens={'w1:p1': screen}))
        self.assertIn('waits for you', self.shows())
        said = self.sandbox('list')
        self.assertIn('dem-owner in workspace w1 asks:', said)
        self.assertIn('¿Publico la versión?', said)
        self.assertIn(' 1. Sí', said)
        for hidden in ('\x1b', '\x07', 'c3RvbGVu'):
            self.assertNotIn(hidden, said)
        self.assertLess(said.count('old'), 12)
        brief = self.sandbox('list', '--brief')
        self.assertIn('asks:', brief)
        self.assertNotIn('versión', brief)
        self.assertFalse([call for call in (self.base / 'calls').read_text().splitlines()[-3:] if '"read"' in call])

    def test_a_screen_that_cannot_be_read_still_says_who_waits(self):
        self.factories(one=dict(agents=[agent('blocked')]))
        said = self.sandbox('list')
        self.assertIn('waits for you', said)
        self.assertIn('its screen could not be read', said)

    def test_a_ticket_that_waits_shows_its_question_and_one_that_works_does_not(self):
        waits = dict(ticket='DEM-T-001', stands='waits for you', question='¿Subo el PR?\x1b[2J\n\n  yes: it goes on')
        self.factories(one=dict(agents=[], runs=[waits, dict(ticket='DEM-T-002', stands='works')]),
                       two=dict(agents=[agent('idle')], runs=[dict(ticket='DEM-T-003', stands='works')]))
        said = self.sandbox('list')
        self.assertIn('waits for you', self.shows('one'))
        self.assertIn('  DEM-T-001 asks:\n      ¿Subo el PR?\n        yes: it goes on\n', said)
        self.assertNotIn('DEM-T-002', said)
        self.assertIn(' works ', self.shows('two'))
        self.assertNotIn('Subo', self.sandbox('list', '--brief'))

    def test_a_run_that_nobody_goes_on_with_stands_still(self):
        self.factories(one=dict(agents=[], runs=[dict(ticket='DEM-T-001', stands='stands still')]), four=dict(running=False),
                       two=dict(agents=[agent('idle')], runs=[dict(ticket='DEM-T-002', stands='finished')]))
        said = self.sandbox('list')
        self.assertIn('stands still', self.shows('one'))
        self.assertIn('go on with `factory start DEM-T-001` in /factory/work/shop', said)
        self.assertIn('quiet', self.shows('two'))
        self.assertIn('is idle, and may have asked something', said)
        self.assertIn('exited', self.shows('four'))

    def test_what_cannot_be_read_is_unknown_and_not_quiet(self):
        self.factories(one=dict(agents=None), two=dict(agents=[agent('unknown')]), three=dict(agents=[agent('working')], runs=None))
        for name in ('one', 'two', 'three'):
            self.assertIn('unknown', self.shows(name))
        said = self.sandbox('list')
        self.assertIn('its Herdr does not say', said)
        self.assertIn('needs `factory-sandbox update`', said)

    def test_a_docker_that_does_not_answer_ends(self):
        with self.assertRaisesRegex(Refused, 'gave no answer in 0.1 seconds'):
            run('sleep', '30', seconds=0.1)
        self.assertEqual(run('echo', 'here', seconds=20), 'here\n')

    def test_the_first_state_that_applies_wins(self):
        def runs(*stands):
            return [dict(ticket='T', project='/p', question='', stands=one) for one in stands]

        def states(*names):
            return [dict(state=name, name='a', workspace='w') for name in names]
        for agents, tickets, state in (
                (states('blocked', 'unknown'), None, 'waits for you'), (states('working'), None, 'unknown'),
                (states('working', 'unknown'), [], 'works'), (states('idle', 'unknown'), [], 'unknown'),
                (states('idle'), runs('works', 'waits for you'), 'waits for you'), ([], runs('works', 'stands still'), 'works'),
                ([], runs('waits for DEM-T-002', 'finished'), 'works'),
                (states('idle'), runs('stands still'), 'stands still'), (states('idle'), runs('finished', 'stopped'), 'quiet'),
                ([], [], 'quiet'), (None, [], 'unknown')):
            with self.subTest(agents=agents, tickets=tickets):
                self.assertEqual(waiting.judge(agents, tickets)[0], state)


if __name__ == '__main__':
    unittest.main()
