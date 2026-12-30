"""What a program decides without a model: commits, proofs, settings and what is published."""
from dataclasses import fields
import json
import unittest
from unittest import mock

from factory import publish
from factory.harness import parsed
from factory.record import Trouble
from factory.settings import COMMANDS, READERS, SEATS, Settings
from support import ROOT
from support.ticket_play import ADR, GOOD, NEW, NOTE, OLD, SETTINGS, TABLE, Play, sh

BUILD = {'src/half.py': GOOD, 'test/unit/test_half.py': NEW, 'docs/README.md': '[[proof]]\n',
         'docs/architecture/proof.md': TABLE % '`test/unit/test_half.py`'}


class CommitTest(Play):
    """Each way in which a commit is refused."""

    def refusal(self, files, extra='true', design=False):
        ticket = self.copied()
        self.do('x', files, extra=extra)
        sh(self.does['x'], ticket.job.repo)
        head = ticket.checks.head()
        return ticket.checks.design(head, False) if design else ticket.checks.build(head, 'x')

    def test_a_good_commit_passes(self):
        self.assertIsNone(self.refusal(BUILD))

    def test_a_guard_or_the_settings_were_changed(self):
        self.assertIn('Protected', self.refusal({**BUILD, 'guards/rule': 'strict but not\n'}))

    def test_the_settings_are_protected_without_being_named(self):
        self.assertIn("Protected files changed: ['factory.json']", self.refusal({**BUILD, 'factory.json': '{}\n'}))

    def test_a_scenario_was_changed(self):
        self.assertIn("These were changed or added: ['Given 9 Then 5', 'Given 9 Then 4']",
                      self.refusal(BUILD, extra="sed -i 's/Then 4/Then 5/' tickets/TOY-T-001-halve.md"))

    def test_links_may_follow_a_last_line_without_an_end(self):
        note = self.project / 'tickets/TOY-T-001-halve.md'
        note.write_text(note.read_text().rstrip())
        self.assertIsNone(self.refusal(BUILD, extra="printf '\\n\\n- [[proof]]\\n' >> tickets/TOY-T-001-halve.md"))

    def test_a_protected_file_became_a_link(self):
        self.assertIn('Protected', self.refusal(BUILD, extra='ln -sf ../mutate.py guards/rule'))

    def test_a_scenario_whose_title_is_part_of_another_one_needs_its_own_row(self):
        (self.project / 'tickets/TOY-T-001-halve.md').write_text(NOTE + '\nScenario: Halve\n')
        self.assertIn('for the scenario "Halve"', self.refusal(BUILD))

    def test_the_tool_for_planted_bugs_does_not_work_with_the_change(self):
        self.settings['commands']['mutation'] = '! test -e src/half.py && python3 mutate.py {files}'
        self.assertIn('did not work with your change', self.refusal(BUILD))

    def test_a_tool_that_fails_halfway_gives_no_score(self):
        mutants = json.dumps({'files': {'src/half.py': {'mutants': [{'status': 'Killed'}, {'status': 'RuntimeError'}]}}})
        self.settings['commands']['mutation'] = f"echo '{mutants}' > report.json; ! test -e src/half.py"
        self.assertIn('did not work with your change', self.refusal(BUILD))

    def test_a_tool_that_ends_with_an_error_and_plants_nothing_gives_no_score(self):
        self.settings['commands']['mutation'] = 'echo \'{"files": {}}\' > report.json; ! test -e src/half.py'
        self.assertIn('did not work with your change', self.refusal(BUILD))

    def test_history_was_rewritten(self):
        ticket = self.copied()
        sh('git commit -q --amend -m other', ticket.job.repo)
        self.assertIn('rewritten', ticket.checks.build(ticket.checks.head(), 'x'))

    def test_a_file_was_left_uncommitted(self):
        ticket = self.copied()
        sh('git commit -q --allow-empty -m x && touch left', ticket.job.repo)
        self.assertIn('not clean', ticket.checks.build(ticket.checks.head(), 'x'))

    def test_the_commits_are_on_another_branch(self):
        ticket = self.copied()
        sh('git switch -q -c mine && git commit -q --allow-empty -m x', ticket.job.repo)
        self.assertIn('must be on the branch factory/toy-t-001', ticket.checks.build(ticket.checks.head(), 'x'))

    def test_no_test_at_all(self):
        self.assertIn('no tests', self.refusal({'src/half.py': GOOD, 'docs/README.md': '[[proof]]\n',
                                                'docs/architecture/proof.md': TABLE % '`test/unit/test_math.py`'}))

    def test_a_new_test_passes_on_the_old_code(self):
        self.assertIn('pass on the old code', self.refusal({**BUILD, 'test/unit/test_more.py': OLD}))

    def test_the_full_check_fails(self):
        self.assertIn('full check fails', self.refusal({**BUILD, 'src/half.py': GOOD + '# FORBIDDEN\n'}))

    def test_too_few_planted_bugs_are_noticed(self):
        weak = NEW.replace('self.assertEqual(half(9), 4)', 'self.assertIsNotNone(half(9))')
        problem = self.refusal({**BUILD, 'test/unit/test_half.py': weak})
        self.assertIn('% of 2 planted bugs', problem)
        self.assertIn('src/half.py:3, Operator, *', problem)

    def test_the_proof_table_names_no_real_test(self):
        self.assertIn('names no test file', self.refusal({**BUILD, 'docs/architecture/proof.md': TABLE % ''}))

    def test_the_proof_table_names_a_test_that_is_not_there(self):
        self.assertIn('does not exist', self.refusal(
            {**BUILD, 'docs/architecture/proof.md': TABLE % '`test/unit/test_gone.py`'}))

    def test_a_design_without_a_row_a_link_or_a_cost(self):
        problem = self.refusal({'docs/adr/ADR-002-x.md': ADR.replace('## Consequences', '## Other'),
                                'docs/architecture/proof.md': '# Proof\n'}, design=True)
        for part in ('no row', 'ADR-002-x.md is not linked', "['Consequences']"):
            self.assertIn(part, problem)

    def test_a_design_that_changes_code(self):
        self.assertIn('only change documents', self.refusal(
            {'src/half.py': GOOD, 'docs/architecture/proof.md': TABLE % '', 'docs/README.md': '[[proof]]\n'}, design=True))


class FactsTest(Play):
    def facts(self):
        ticket = self.copied()
        sh(self.does['build.1'], ticket.job.repo)
        head = ticket.checks.head()
        self.assertIsNone(ticket.checks.red(head, 'x'))
        return ticket.checks.facts(head, 'x', ticket.job.start)

    def test_they_say_what_was_run_and_what_not(self):
        self.build(**{'test/unit/test_math.py': OLD + '    def test_more(self): self.assertEqual(add(0, 0), 0)\n',
                      'test/unit/test_wrong.py': OLD.replace(', 3)', ', 9)')})
        said = self.facts()
        self.assertIn('on the new product: all pass', said)
        self.assertIn('Planted bugs that the fast tests notice: none could be planted.', said)
        self.assertIn("fail there: ['test/unit/test_wrong.py']", said)
        self.assertRegex(said, r"cannot run there[^:]*: \['test/unit/test_half.py'\]")
        self.assertRegex(said, r"nobody ran on the old code: \['test/unit/test_math.py'\]")

    def test_the_old_tests_run_on_the_new_product_also_where_they_lie_beside_it(self):
        """And a folder for tests that is still to come stops nothing."""
        self.settings['test_support'] = ['test/', 'e2e/', 'src/tests/']
        for name in ('__init__.py', 'test_beside.py'):
            path = self.project / 'src/tests' / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(OLD if name.startswith('test') else '')
        self.settings['commands']['tests'] = 'python3 -m unittest src.tests.test_beside'
        self.build(**{'src/math.py': 'def add(a, b): return 9\n', 'src/tests/test_beside.py': OLD.replace(', 3)', ', 9)')})
        self.assertIn('on the new product: some fail', self.facts())


class ProofTest(Play):
    def proof(self, proof):
        ticket = self.copied()
        if ticket.checks.head() == ticket.job.start:
            sh(self.does['build.1'], ticket.job.repo)
        result = ticket.review.proofs.run([{'id': 'x', 'title': 't', 'proof': proof}], ticket.checks.head(), 'p')['x']
        self.assertEqual(sh('git status --porcelain', ticket.job.repo), '')
        return result

    def test_a_test_that_fails_holds_and_one_that_passes_does_not(self):
        self.assertTrue(self.proof(self.a_test())[0])
        self.assertFalse(self.proof(self.a_test(body='self.assertEqual(half(2), 1)'))[0])

    def test_a_test_may_not_replace_another_or_lie_elsewhere(self):
        self.assertIn('exists already', self.proof(self.a_test('half'))[1])
        self.assertIn('must match', self.proof({**self.a_test(), 'path': '../test/unit/test_x.py'})[1])

    def test_a_change_of_the_product_holds_only_if_the_tests_miss_it(self):
        self.assertTrue(self.proof(self.mutant(7))[0])
        self.assertIn('notice', self.proof(self.mutant(9))[1])

    def test_a_change_of_a_test_is_no_proof(self):
        self.assertIn('may change only', self.proof(
            {'kind': 'mutant', 'content': '--- a/test/__init__.py\n+++ b/test/__init__.py\n@@ -0,0 +1 @@\n+x = 1\n'})[1])

    def test_a_quote_must_be_in_the_file(self):
        quote = {'kind': 'quote', 'path': 'AGENTS.md', 'content': 'Never lose a  remainder silently'}
        self.assertTrue(self.proof(quote)[0])
        self.assertFalse(self.proof({**quote, 'content': 'Always lose a remainder'})[0])

    def test_a_new_test_beside_the_code_is_run_on_the_old_code(self):
        self.settings['test_support'] = ['test/']
        self.build(**{'src/test_beside.py': OLD})
        ticket = self.copied()
        sh(self.does['build.1'], ticket.job.repo)
        self.assertIn("pass on the old code, so they do not prove the new behaviour: ['src/test_beside.py']",
                      ticket.checks.red(ticket.checks.head(), 'x'))

    def test_no_proof(self):
        self.assertFalse(self.proof({})[0])


class ReadingTest(Play):
    def test_readers_see_the_result_the_change_and_the_product_as_it_was(self):
        ticket = self.copied()
        self.build(**{'src/math.py': 'def add(a, b): return b + a\n'})
        sh(self.does['build.1'], ticket.job.repo)
        ticket.reading.show(ticket.checks.head())
        folder = ticket.reading.folder
        self.assertIn('b + a', (folder / 'src/math.py').read_text())
        self.assertIn('a + b', (folder / 'BEFORE/src/math.py').read_text())
        self.assertIn('+def half(n)', (folder / 'CHANGE.patch').read_text())
        self.assertFalse((folder / '.git').exists() or (folder / 'FIX.patch').exists())

    def test_a_link_to_a_file_outside_is_not_shown(self):
        ticket = self.copied()
        sh('ln -s /etc/passwd src/leak && git add -A && git commit -qm x', ticket.job.repo)
        with self.assertRaisesRegex(Trouble, 'cannot be shown'):
            ticket.reading.show(ticket.checks.head())


class SettingsTest(unittest.TestCase):
    def test_the_guide_shows_a_file_that_works_and_names_every_setting(self):
        guide = (ROOT / 'handbook/factory-json.md').read_text()
        example = guide.split('```json\n')[1].split('```')[0]
        settings = Settings.read(example)
        self.assertRegex(settings.proof_example, settings.new_test)
        self.assertRegex(settings.proof_example, settings.test_file)
        for name in (*(one.name for one in fields(Settings)), *COMMANDS, *SEATS, *READERS):
            self.assertIn(f'`{name}`', guide)

    def faults(self, **changes):
        with self.assertRaises(Trouble) as refused:
            Settings.read(json.dumps({**SETTINGS, **changes}))
        return str(refused.exception)

    def test_what_a_project_leaves_out_follows_from_the_rest(self):
        settings = Settings.read(json.dumps(SETTINGS))
        self.assertEqual((settings.proof_table, settings.index, settings.base, settings.limits['rounds']),
                         ('docs/architecture/proof.md', 'docs/README.md', 'main', 2))
        self.assertIn('factory.json', settings.protected)
        self.assertEqual(settings.seats['opus']['model'], 'claude-opus-5-6')

    def test_a_mistake_is_named(self):
        self.assertIn('produkt is not a setting', self.faults(produkt=['src/']))
        self.assertIn('product is missing', self.faults(product=[]))
        self.assertIn('commands.full is missing', self.faults(commands={}))
        self.assertIn("seats that do not exist: ['nobody']", self.faults(readers={'last': {'c': 'nobody'}}))
        self.assertIn("needs names of its own, not ['astra']", self.faults(readers={'before': {'astra': 'red'}}))
        self.assertIn('readers.last needs a reader', self.faults(readers={'last': {}}))
        self.assertIn('readers.code needs two different models', self.faults(readers={'code': {'a': 'red', 'b': 'red'}}))
        with self.assertRaisesRegex(Trouble, 'not JSON'):
            Settings.read('{')


class PublishTest(Play):
    def setUp(self):
        super().setUp()
        self.remote = self.root / 'remote.git'
        sh(f'git init -q --bare {self.remote}', self.root)
        self.commit()
        sh(f'git remote add origin {self.remote} && git push -q origin main && git fetch -q', self.project)
        self.gh, real = [], publish.run

        def run(*command, cwd, given=None):
            if command[0] != 'gh':
                return real(*command, cwd=cwd, given=given)
            if command[1:3] == ('issue', 'list'):
                return json.dumps([{'url': 'https://github.test/issue/old', 'body': text} for made, text in self.gh
                                   if made[1:3] == ('issue', 'create')])
            self.gh.append((command, given))
            return '' if command[2] == 'list' else f'https://github.test/{command[1]}/{len(self.gh)}'
        patch = mock.patch.object(publish, 'run', run)
        patch.start()
        self.addCleanup(patch.stop)

    def allowed(self, *what):
        ticket = self.ticket()
        ticket.record.allow(what)
        ticket.record.end()
        return self.play()

    def test_the_commits_arrive_as_they_were_checked(self):
        ticket = self.allowed('pull_request')
        pushed = sh('git rev-parse factory/toy-t-001', self.remote)
        self.assertEqual(pushed, ticket.checks.head())
        create = self.gh[-1]
        self.assertEqual(create[0][:3], ('gh', 'pr', 'create'))
        self.assertIn('TOY-T-001: Halve numbers', create[0])
        self.assertIn('Planted bugs that the fast tests notice: 100', create[1])

    def test_the_projects_own_branches_stay_and_its_hooks_do_not_run(self):
        sh('git branch factory/toy-t-001 && printf "#!/bin/sh\\necho ran >> ../ran\\n" > .git/hooks/reference-transaction && '
           'chmod +x .git/hooks/reference-transaction', self.project)
        before = sh('git rev-parse factory/toy-t-001', self.project)
        self.allowed('pull_request')
        self.assertEqual(sh('git -c core.hooksPath=/dev/null rev-parse factory/toy-t-001', self.project), before)
        self.assertFalse((self.root / 'ran').exists())

    def test_nothing_is_pushed_if_the_branch_is_not_at_the_checked_commit(self):
        ticket = self.copied()
        sh('git commit -q --allow-empty -m more', ticket.job.repo)
        with self.assertRaisesRegex(Trouble, 'nothing was pushed'):
            publish.pull_request(ticket.place, ticket.job, ticket.job.start, 'body')
        self.assertEqual(sh('git branch --format="%(refname:short)"', self.remote), 'main')

    def test_what_is_left_becomes_issues_only_if_allowed(self):
        self.finds('code-review-1-a', self.finding(proof=self.a_test(), why='ask @someone'))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'later', 'rare'))
        ticket = self.allowed('pull_request', 'issues')
        command, text = self.gh[-1]
        self.assertEqual(command[:3], ('gh', 'issue', 'create'))
        self.assertNotIn('@someone', text)
        self.assertIn('**Proof** (test, test/unit/test_zero.py)', text)
        self.assertTrue(ticket.record.findings[0]['issue'])
        # GitHub made it, and the run broke off before it could write that down.
        self.assertEqual(publish.issue(ticket.job, ticket.record.findings[0], None, ticket.record.state['run']),
                         'https://github.test/issue/old')


class SmallTest(unittest.TestCase):
    def test_json_in_an_answer(self):
        self.assertEqual(parsed('So {x}: {"a": {"b": 1}} done'), {'a': {'b': 1}})
        self.assertIsNone(parsed('nothing'))


if __name__ == '__main__':
    unittest.main()
