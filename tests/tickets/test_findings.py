"""What happens to a finding: its proof is run, the checker decides, the author corrects, the readers look again."""
import unittest

from factory.publish import summary
from factory.record import Waiting
from support.ticket_play import GOOD, MINUS, NEW, OLD, Play


class FindingsTest(Play):
    def test_findings_are_proven_decided_corrected_and_looked_at_again(self):
        self.finds('code-review-1-a', self.finding(proof=self.a_test()))
        self.finds('code-review-1-b', *(self.finding(name, False) for name in ('N1', 'N2', 'N3')))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'fix_now', 'breaks it'),
                     ('code-review-1-b-N1', 'same', 'same cause', {'same_as': 'code-review-1-a-F1'}),
                     ('code-review-1-b-N2', 'later', 'nice to have'),
                     ('code-review-1-b-N3', 'fix_now', 'a real gap',
                      {'proof': self.a_test('minus', 'self.assertEqual(half(-3), 0)')}))
        self.do('code-review-1-fix.1', {'src/half.py': GOOD.replace('n == 0', 'n < 0'), 'test/unit/test_half.py': MINUS})
        ticket = self.play()
        self.assertIn('Findings corrected: 2\n- Left for later: 1\n  - title N2 (src/half.py:1). Why later: nice to have',
                      summary(ticket.job, ticket.record))
        self.assertEqual({f['id'][14:]: f['decision'] for f in ticket.record.findings},
                         {'a-F1': 'fix_now', 'b-N1': 'same', 'b-N2': 'later', 'b-N3': 'fix_now'})
        self.assertIn('code-review-1-b-N3', self.told['code-review-1-fix.1'])
        self.assertNotIn('b-N2', self.told['code-review-1-fix.1'])
        self.assertIn('nice to have', self.told['code-review-2-b'])
        self.assertIn('"F1"', self.told['code-review-2-a'])
        self.assertNotIn('title F1', self.told['last-reader-1-c'])

    def test_a_proof_that_does_not_hold_may_be_corrected_once(self):
        passing = self.a_test(body='self.assertEqual(half(8), 4)')
        quote = {'kind': 'quote', 'path': 'AGENTS.md', 'content': 'A rule that is not there.'}
        self.finds('design-review-1-a', self.finding(proof=quote))
        self.finds('design-review-1-proofs-a')
        self.decides('design-review-1-checker', ('design-review-1-a-F1', 'wrong', 'no such rule'))
        self.finds('code-review-1-a', self.finding(proof=passing))
        self.finds('code-review-1-proofs-a', self.finding('code-review-1-a-F1', proof=passing))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'later', 'unproven'))
        self.assertEqual([(f['decision'], f['holds']) for f in self.play().record.findings],
                         [('wrong', False), ('later', False)])

    def test_the_checker_decides_alone_also_when_the_builder_disputes(self):
        self.finds('code-review-1-a', self.finding(proof=self.a_test()),
                   self.finding('F2', proof=self.a_test('two', 'self.assertEqual(half(-5), 0)')))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'later', 'rare'), ('code-review-1-a-F2', 'fix_now', 'yes'))
        self.says['code-review-1-fix.1'] = 'OBJECTION code-review-1-a-F2: the ticket has no negative numbers\nREADY'
        self.decides('code-review-1-objection', ('code-review-1-a-F2', 'wrong', 'true, none'))
        ticket = self.play()
        self.assertEqual([(f['decision'], f.get('settled_by')) for f in ticket.record.findings],
                         [('later', None), ('wrong', 'checker')])
        self.assertIn('the ticket has no negative numbers', self.told['code-review-1-objection'])
        self.assertNotIn('code-review-2-a', self.calls)
        self.assertIn('(proven, src/half.py:1). Why later: rare', summary(ticket.job, ticket.record))

    def test_a_gap_in_the_tests_that_tests_alone_close_needs_no_new_round(self):
        self.finds('code-review-1-a', self.finding(proof=self.mutant()))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'fix_now', 'untested'))
        self.do('code-review-1-fix.1', {
            'test/unit/test_half.py': NEW + '    def test_seven(self): self.assertEqual(half(7), 3)\n'})
        ticket = self.play()
        self.assertNotIn('code-review-2-a', self.calls)
        log = (ticket.record.folder / 'log.jsonl').read_text()
        self.assertEqual(log.count('planted bugs"'), 2)
        self.assertIn('"another_round": false', log)

    def test_a_gap_that_stays_open_gets_a_new_round(self):
        self.finds('code-review-1-a', self.finding(proof=self.mutant()))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'fix_now', 'untested'))
        self.do('code-review-1-fix.1', {
            'test/unit/test_half.py': NEW + '    def test_two(self): self.assertEqual(half(2), 1)\n'})
        self.play()
        self.assertIn('code-review-2-a', self.calls)

    def test_what_worked_before_is_shown_and_its_proof_runs_on_the_old_code(self):
        self.build(**{'src/math.py': 'def add(a, b): return a + b + 1\n',
                      'test/unit/test_math.py': OLD.replace(', 3)', ', 4)')})
        self.says['code-review-1-o'] = {'compared': ['adding'], 'changed': [], 'findings': [
            self.finding(proof={'kind': 'test', 'path': 'test/unit/test_old.py', 'content': OLD})]}
        self.decides('code-review-1-checker', ('code-review-1-o-F1', 'fix_now', 'worked before'))
        self.build('code-review-1-fix.1', **{'src/math.py': 'def add(a, b): return a + b\n', 'test/unit/test_math.py': OLD})
        self.play()
        self.assertRegex(self.told['code-review-1-checker'], r'on the code before this ticket: [^"]*OK')
        self.assertNotIn('worked before ticket', self.told['code-review-1-a'])


class LastRoundTest(Play):
    def open_after_the_last_round(self, turns):
        self.settings['limits']['rounds'] = 1
        for turn in turns:
            step = f'code-review-{turn}'
            self.finds(f'{step}-a', self.finding(proof=self.a_test(f'n{turn}')))
            self.decides(f'{step}-checker', (f'{step}-a-F1', 'fix_now', 'yes'))
            self.do(f'{step}-fix.1', {'src/half.py': GOOD + f'# try {turn}\n'})
            self.says[f'{step}-used-up'] = {'decisions': [{'id': f'{step}-a-F1', 'decision': 'fix_now', 'reason': 'common'}],
                                            'question': f'Negative numbers go wrong, try {turn}.'}

    def test_a_serious_fault_after_the_last_round_gets_one_more_round_and_then_the_owner(self):
        self.open_after_the_last_round((1, 2, 3))
        self.way('code-review-2-open', 'again', 'look at the sign')
        with self.assertRaisesRegex(Waiting, 'Negative numbers go wrong, try 3.'):
            self.play()
        self.assertIn('look at the sign', self.told['code-review-2-fix.1'])
        before = list(self.calls)
        with self.assertRaises(Waiting):
            self.play()
        self.assertEqual(self.calls, before)
        self.answer('later')
        last = self.play().record.findings[-1]
        self.assertEqual((last['decision'], last['settled_by']), ('later', 'owner'))
        self.assertEqual(self.calls.count('build.1'), 1)

    def test_the_orchestrator_cannot_deliver_a_serious_fault(self):
        self.open_after_the_last_round((1, 2))
        self.way('code-review-2-open', 'later')
        self.says['code-review-2-open-orchestrator-again'] = {'decision': 'ask_owner', 'text': 'Is that fine?',
                                                              'recommendation': 'no'}
        with self.assertRaisesRegex(Waiting, r'Is that fine\?\nThe orchestrator recommends: no'):
            self.play()
        self.assertIn('must be one of', self.told['code-review-2-open-orchestrator-again'])

    def test_what_does_no_serious_harm_is_written_down_and_nobody_waits(self):
        self.settings['limits']['rounds'] = 0
        self.settings['readers']['design'] = {}
        self.finds('code-review-1-a', self.finding(proof=self.a_test(), when='32 clicks in a row'),
                   self.finding('F2', proof=self.mutant()))
        both = [f'code-review-1-a-{name}' for name in ('F1', 'F2')]
        self.decides('code-review-1-checker', *((name, 'fix_now', 'x') for name in both))
        self.says['code-review-1-used-up'] = {
            'decisions': [{'id': name, 'decision': 'fix_now', 'reason': 'r'} for name in both], 'question': 'q'}
        self.decides('code-review-1-used-up-again', *((name, 'later', 'nobody does that') for name in both))
        ticket = self.play()
        self.assertIn('only a test is missing', self.told['code-review-1-used-up-again'])
        self.assertEqual([(f['decision'], f['settled_by']) for f in ticket.record.findings], [('later', 'checker')] * 2)
        for step in ('code-review-1-checker', 'code-review-1-used-up'):
            self.assertIn('32 clicks in a row', self.told[step])
        self.assertIn('the work goes on', (ticket.record.folder / 'log.jsonl').read_text())
        self.assertNotIn('code-review-1-fix.1', self.calls)


class SecondLookTest(Play):
    """What the orchestrator may still have corrected before the last reader starts."""
    CHANGE = {'id': 'C1', 'what': 'Adding is refused at a stop', 'before': 'it was finished', 'now': 'it is cut off',
              'asked_by': 'only the design'}

    def put_off(self):
        self.finds('code-review-1-a', self.finding(proof=self.a_test()))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'later', 'rare'))
        self.says['code-review-1-o'] = {'compared': ['adding'], 'changed': [self.CHANGE], 'findings': []}

    def test_it_sees_what_was_put_off_and_every_change_and_may_leave_both(self):
        self.put_off()
        ticket = self.play()
        for text in ('title F1', 'rare', 'Adding is refused at a stop', 'only the design'):
            self.assertIn(text, self.told['second-look'])
        self.assertNotIn('second-look-fix.1', self.calls)
        self.assertIn('Adding is refused at a stop', self.told['report'])
        self.assertIn('Works differently than before: 1\n  - Adding is refused at a stop. Asked for by: only the design',
                      summary(ticket.job, ticket.record))

    def test_the_builder_corrects_what_it_names_and_the_last_reader_is_told(self):
        self.put_off()
        self.says['second-look'] = {'correct': [
            {'id': 'code-review-1-a-F1', 'reason': 'people do halve -1'},
            {'id': 'code-review-1-o-C1', 'reason': 'the ticket never asked for that'}]}
        self.do('second-look-fix.1', {'src/half.py': GOOD.replace('n == 0', 'n < 0'), 'test/unit/test_half.py': MINUS})
        ticket = self.play()
        self.assertEqual([(f['decision'], f['settled_by']) for f in ticket.record.findings], [('fix_now', 'orchestrator')] * 2)
        for step in ('second-look-fix.1', 'last-reader-1-c'):
            self.assertIn('people do halve -1', self.told[step])
            self.assertIn('the ticket never asked for that', self.told[step])
        self.assertIn('+    if n < 0', (sum_of := self.told_change(ticket)), sum_of)
        before = list(self.calls)
        self.play()
        self.assertEqual(self.calls, before)

    def told_change(self, ticket):
        return ticket.checks.git(f'diff {ticket.job.start} HEAD')

    def test_the_checker_looks_at_an_objection_with_the_facts_it_needs(self):
        self.put_off()
        self.says['second-look'] = {'correct': [{'id': 'code-review-1-a-F1', 'reason': 'people do halve -1'}]}
        self.says['second-look-fix.1'] = 'OBJECTION code-review-1-a-F1: the ticket has no negative numbers\nREADY'
        self.decides('second-look-objection', ('code-review-1-a-F1', 'wrong', 'true, none'))
        ticket = self.play()
        self.assertIn('tickets/TOY-T-001-halve.md', self.told['second-look-objection'])
        self.assertEqual(ticket.record.findings[0]['decision'], 'wrong')
        self.assertNotIn('corrected last', self.told['last-reader-1-c'])

    def test_only_what_is_on_the_lists_can_be_named(self):
        self.put_off()
        self.says['second-look'] = {'correct': [{'id': 'X', 'reason': 'more work'}]}
        self.says['second-look-again'] = {'correct': []}
        self.play()
        self.assertIn("not ['X']", self.told['second-look-again'])

    def test_the_reader_of_the_old_behaviour_must_name_the_changes(self):
        self.finds('code-review-1-o')
        self.play()
        self.assertIn('"changed"', self.told['code-review-1-o-again'])

    def test_the_report_points_at_what_should_not_have_been_put_off(self):
        self.put_off()
        self.says['report'] = {'report': 'Halving works.', 'look_at': ['code-review-1-a-F1']}
        self.assertIn('worth a look:\n- title F1', (self.play().record.folder / 'report.md').read_text())


if __name__ == '__main__':
    unittest.main()
