"""Many tickets of one project at the same time (ADR-058)."""
from contextlib import nullcontext
import json
import shutil
import time
from types import SimpleNamespace
from unittest import mock
import unittest

from factory import line, others, runs
from factory.__main__ import main
from factory.harness import HARNESSES
from factory.line import Line
from factory.others import Others, fate
from factory.record import GOING, MERGED, Record, Trouble, Waiting
from factory.settings import Home
from support.ticket_play import ADR, GOOD, MINUS, NOTE, TABLE, Play, sh

THIRD = {'src/third.py': 'def third(n): return n // 3\n',
         'test/unit/test_third.py': 'import unittest\nfrom src.third import third\nclass T(unittest.TestCase):\n'
                                    '    def test_third(self): self.assertEqual(third(10), 3)\n'}
SECTION = '\n## TOY-T-002\n\n| Scenario | Test |\n|---|---|\n| Third | `test/unit/test_third.py` |\n\nFiles: `src/third.py`\n'
OTHER = '# Proof\n' + SECTION
PROVEN = TABLE % '`test/unit/test_half.py` test_half'


def clock(module, sleep):
    """Only this module sleeps in another way."""
    return mock.patch.object(module, 'time', SimpleNamespace(time=time.time, monotonic=time.monotonic, sleep=sleep))


class ManyTest(Play):
    def setUp(self):
        super().setUp()
        self.github = {}
        patch = mock.patch.object(others, 'run', lambda *command, cwd: self.answers(command[3]))
        patch.start()
        self.addCleanup(patch.stop)

    def answers(self, link):
        if link not in self.github:
            raise Trouble('gh pr view: no network')
        return self.github[link]

    def other(self, name='TOY-T-002', files=('src/half.py',), at=1, builds=True, **state):
        """The run of another ticket, which does nothing here."""
        folder = self.root / 'runs/toy' / name.lower()
        record = Record(folder)
        (folder / 'project').write_text(str(self.project))
        record.state.update({'ended': False, 'claim': {'at': at, 'files': list(files), 'builds': builds}, **state})
        record.save()
        return folder

    def merged(self, files, link='two'):
        """Another ticket reaches the main branch."""
        for path, text in files.items():
            (self.project / path).parent.mkdir(parents=True, exist_ok=True)
            (self.project / path).write_text(text)
        sh('git add -A && git commit -qm other', self.project)
        self.github[link] = 'MERGED'

    def when_it_waits(self, *then):
        """What happens each time that a ticket waits for another one."""
        left = list(then)

        def slept(_):
            self.stood.append(Record(self.root / 'runs/toy/toy-t-001').stands()[0])
            left.pop(0)()
        self.stood = []
        return clock(others, slept)

    def held(self, ticket, path):
        return ticket.checks.show(ticket.checks.head(), path)

    def test_a_ticket_waits_for_the_one_that_changes_the_same_file_and_checks_its_design_again(self):
        self.other(link='two')
        self.github['two'] = 'OPEN'
        self.build(**{'docs/architecture/proof.md': PROVEN + SECTION.replace('`test/unit/test_third.py`', '')})
        self.do('build-repair-1.1', {'docs/architecture/proof.md': PROVEN + SECTION})  # The builder had lost its test.
        with self.when_it_waits(lambda: None, lambda: self.merged({**THIRD, 'docs/architecture/proof.md': OTHER})):
            ticket = self.play()
        self.assertIn("proof.md has lost what others wrote there: ['TOY-T-002: Third, with its test']", self.told['build-repair-1.1'])
        self.assertEqual(self.stood, ['waits for TOY-T-002'] * 2)
        after = self.calls[self.calls.index('design-review-1-a'):]
        after = [step for step in after if not step.startswith('design-review')]
        self.assertEqual([after[0], *sorted(after[1:3]), after[3]],
                         ['clear-1.1', 'clear-1-review-1-a', 'clear-1-review-1-b', 'build.1'])
        self.assertIn('TOY-T-002 changed something', self.told['clear-1.1'])
        self.assertIn('Other tickets were merged', self.told['clear-1-review-1-a'])
        self.assertEqual(ticket.job.start, sh('git rev-parse main', self.project))
        proof = ticket.checks.show(ticket.checks.git("rev-parse ':/^Take in main'").strip(), 'docs/architecture/proof.md')
        self.assertIn('## TOY-T-002', proof)  # Git kept the lines of both.
        self.assertIn('## TOY-T-002', self.held(ticket, 'docs/architecture/proof.md'))
        self.assertIn('Halve a number', proof)
        self.assertEqual(ticket.checks.code(ticket.checks.head()), ['src/half.py', 'test/unit/test_half.py'])
        told = [one for one in ticket.record.lines() if one['step'] == 'waits until these are merged']
        self.assertEqual([one['tickets'] for one in told], [{'TOY-T-002': ['src/half.py']}])
        done = len(self.calls)
        self.play()
        self.assertEqual(len(self.calls), done)  # All of it was done already.

    def test_a_ticket_with_other_files_does_not_wait_and_its_real_files_count_too(self):
        self.other(files=['src/third.py'], link='two')
        self.build(**{'src/more.py': 'MORE = 1\n'})
        ticket = self.play()
        self.assertNotIn('clear-1.1', self.calls)
        self.assertEqual(ticket.record.state['claim']['files'], ['src/half.py', 'src/more.py', 'test/unit/test_half.py'])

    def test_the_main_branch_decides_whether_the_design_is_checked_again(self):
        """Not whether this program saw the wait: it can be stopped, or the other ticket is merged before it looks."""
        does = self.does['design.1']
        for how in ('stopped while it waited', 'merged during the design', 'another file'):
            with self.subTest(how):
                self.calls.clear()
                self.does['design.1'] = does
                folder = self.other(link='two')
                self.github['two'] = 'OPEN'
                half = {'src/half.py' if how != 'another file' else 'src/quarter.py': 'def third(n): return n // 3\n',
                        'test/unit/test_third.py': THIRD['test/unit/test_third.py'].replace(
                            'src.third', 'src.half' if how != 'another file' else 'src.quarter')}
                self.build(**{'src/half.py': GOOD + half.get('src/half.py', '')})
                if how == 'stopped while it waited':
                    with self.when_it_waits(mock.Mock(side_effect=KeyboardInterrupt)), self.assertRaises(KeyboardInterrupt):
                        self.play()
                    self.merged(half)
                else:
                    agent = self.agent

                    def late(message, place, agent=agent, half=half):
                        if message.step == 'design.1':
                            self.merged(half)
                        return agent(message, place)
                    patch = mock.patch.dict(HARNESSES, claude=late)
                    patch.start()
                    self.addCleanup(patch.stop)
                self.play()
                self.assertEqual('clear-1.1' in self.calls, how != 'another file')
                self.assertLess(self.calls.index('clear-1-review-1-a' if how != 'another file' else 'design-review-1-a'),
                                self.calls.index('build.1'))
                for one in (folder, self.root / 'runs/toy/toy-t-001'):
                    shutil.rmtree(one)
                sh('git rm -q src/half.py src/quarter.py test/unit/test_third.py --ignore-unmatch && git commit -qm gone', self.project)

    def test_a_new_text_is_noticed_before_the_build_and_a_new_status_is_not(self):
        note, does = self.project / 'tickets/TOY-T-001-halve.md', self.agent

        def edits(message, place):
            if message.step == 'design.1':
                note.write_text(change + note.read_text())
                self.commit()
            return does(message, place)
        for change, asked in (('---\nstatus: Ready\n---\n', False), ('Round down.\n\n', True)):
            with self.subTest(asked), mock.patch.dict(HARNESSES, claude=edits):
                with self.assertRaises(Waiting) if asked else nullcontext():
                    self.play()
                self.assertEqual('build.1' in self.calls, not asked)
            self.calls.clear()
            shutil.rmtree(self.root / 'runs/toy/toy-t-001')

    def test_a_ticket_whose_file_has_another_name_says_so(self):
        self.moves_during('design.1')

    def test_it_says_so_too_if_the_file_moves_after_the_design(self):
        self.moves_during('build.1')

    def moves_during(self, step):
        does = self.agent

        def moves(message, place):
            if message.step == step:
                sh('git mv tickets/TOY-T-001-halve.md tickets/TOY-T-001-half.md && git commit -qm moved', self.project)
            return does(message, place)
        with mock.patch.dict(HARNESSES, claude=moves), self.assertRaisesRegex(Trouble, 'Give it its old name again'):
            self.play()

    def test_what_a_correction_changes_is_claimed_too(self):
        self.finds('code-review-1-a', self.finding(proof=self.a_test()))
        self.decides('code-review-1-checker', ('code-review-1-a-F1', 'fix_now', 'likely'))
        self.do('code-review-1-fix.1', {'src/half.py': 'def half(n):\n    return max(n, 0) // 2\n', 'test/unit/test_half.py': MINUS,
                                        'src/more.py': 'MORE = 1\n'})
        self.assertIn('src/more.py', self.play().record.state['claim']['files'])

    def test_a_file_to_which_every_ticket_adds_makes_none_wait_and_is_joined(self):
        self.merged({'CHANGELOG.md': '# Changes\n'})
        self.other(files=['CHANGELOG.md'], link='two')
        self.design(**{'docs/architecture/proof.md': (TABLE % '').replace('Files:', 'Files: `CHANGELOG.md`,')})
        self.build(**{'CHANGELOG.md': '# Changes\n- half\n'})
        self.play()
        self.merged({'CHANGELOG.md': '# Changes\n- third\n'})
        done = len(self.calls)
        ticket = self.play()
        self.assertEqual(self.calls[done:], [])
        self.assertEqual(sorted(self.held(ticket, 'CHANGELOG.md').split('\n')[1:3]), ['- half', '- third'])

    def test_the_owner_is_asked_if_the_text_of_the_ticket_is_another_one_now(self):
        self.play()
        note = self.project / 'tickets/TOY-T-001-halve.md'
        note.write_text(note.read_text().replace('Scenario:', '- [[docs/adr/ADR-009-later]]\n\nScenario:'))
        self.merged({'src/late.py': 'LATE = 1\n'})
        self.play()  # A link is no other text.
        note.write_text(note.read_text().replace('Then 4', 'Then 5'))
        self.commit()
        with self.assertRaisesRegex(Waiting, 'text of TOY-T-001 has changed'):
            self.play()
        self.answer('yes')
        done = len(self.calls)
        self.play()
        self.assertEqual(self.calls[done], 'after-2.1')  # The builder reads it again, and so do the last readers.
        self.assertIn('has changed too, and the new one counts', self.told['after-2.1'])
        self.assertIn('after-2-review-1-c', self.calls[done:])
        note.write_text(note.read_text().replace('Halve a number', 'Round up'))
        self.commit()
        with self.assertRaises(Waiting):
            self.play()
        self.answer('yes')
        self.do('after-3.1', {'docs/architecture/proof.md': PROVEN.replace('Halve a number', 'Round up')})
        self.says['after-3-review-1-c'] = {'scenarios': [{'scenario': 'Round up', 'met': True}], 'findings': []}
        ticket = self.play()
        self.assertEqual((ticket.record.stands()[0], ticket.checks.scenarios()), ('finished', ['Round up']))

    def test_who_waits_for_whom(self):
        self.commit()
        ticket = self.ticket()
        ticket.record.state['claim'] = {'at': 5}

        def first():
            return list(ticket.others.ahead(['src/half.py']))
        for about, waits in (({'builds': True, 'at': 9}, True), ({'builds': False, 'at': 9}, False),
                             ({'builds': False, 'at': 1}, True), ({'files': ['src/other.py']}, False),
                             ({'link': 'closed'}, False), ({'link': 'done'}, False)):
            self.github.update(closed='CLOSED', done='MERGED')
            with self.subTest(about):
                folder = self.other(**about)
                self.assertEqual(first(), ['TOY-T-002'] if waits else [])
                self.assertEqual(ticket.record.state['claim']['builds'], not waits)
                (folder / 'state.json').unlink()
        self.assertTrue((folder / MERGED).exists())  # GitHub is not asked again.
        self.assertEqual(fate(folder, self.project), 'merged')

    def test_a_ticket_goes_on_waiting_while_github_does_not_answer(self):
        folder = self.other(link='two')
        self.github['two'] = 'OPEN'
        with self.when_it_waits(self.github.clear, lambda: (folder / MERGED).touch()):
            ticket = self.play()
        self.assertEqual(ticket.record.stands()[0], 'finished')
        self.assertNotIn('clear-1.1', self.calls)  # Nothing new is on the main branch.
        self.assertIn('no network', (ticket.record.folder / 'progress.txt').read_text())

    def test_the_time_in_which_a_ticket_waits_does_not_count(self):
        ticket = self.ticket()
        ticket.record.since -= 600
        ticket.record.rest(540)
        self.assertAlmostEqual(ticket.record.minutes(), 1, 1)

    def test_a_finished_ticket_takes_in_what_was_merged_and_is_checked_again(self):
        ticket = self.play()
        first, done = ticket.checks.head(), len(self.calls)
        self.merged({**THIRD, 'docs/architecture/proof.md': OTHER})
        ticket = self.play()
        self.assertEqual(self.calls[done:], [])  # Its own change is the same, so nobody reads it again.
        self.assertNotEqual(ticket.checks.head(), first)
        self.assertIn('after-1-check-1: full check', [one['step'] for one in ticket.record.lines()])
        self.assertIn('third', self.held(ticket, 'src/third.py'))
        self.assertEqual(ticket.record.state['accepted'], [ticket.checks.head(), ticket.job.start])
        ticket.record.state['link'] = 'one'
        ticket.record.save()
        self.github['one'] = 'MERGED'
        head = ticket.checks.head()
        self.merged({'src/late.py': 'LATE = 1\n'})
        self.assertEqual(self.play().checks.head(), head)  # What is merged stays as it is.
        self.assertEqual(ticket.record.stands()[0], 'merged')

    def test_a_ticket_that_git_cannot_join_is_joined_by_the_builder_and_read_again(self):
        self.play()
        done = len(self.calls)
        third = THIRD['src/third.py']
        self.merged({'src/half.py': third, 'test/unit/test_third.py': THIRD['test/unit/test_third.py'].replace('src.third', 'src.half')})
        self.says['after-1.1'] = 'READY'  # It is not: the merge is still open.
        self.do('after-1-repair-1.1', {'src/half.py': GOOD + third})
        ticket = self.play()
        self.assertEqual(self.calls[done:done + 2], ['after-1.1', 'after-1-repair-1.1'])
        self.assertIn('working tree is not clean', self.told['after-1-repair-1.1'])
        self.assertEqual(set(self.calls[done + 2:]), {'after-1-review-1-c', 'after-1-review-1-o', 'after-1-report'})
        self.assertIn('both versions in them, in a merge that is not finished: src/half.py', self.told['after-1.1'])
        self.assertEqual(self.held(ticket, 'src/half.py'), GOOD + third)

    def test_what_breaks_the_ticket_on_the_new_main_branch_goes_to_the_builder(self):
        self.play()
        self.merged({'guards/rule': 'strict', 'test/unit/test_all.py': THIRD['test/unit/test_third.py'].replace('src.third', 'src.half')})
        self.do('after-1-repair-1.1', {'src/half.py': GOOD + THIRD['src/third.py']})
        self.play()
        self.assertIn('full check fails', self.told['after-1-repair-1.1'])
        self.assertIn('after-1-review-1-c', self.calls)

    def test_a_decision_record_with_a_number_that_is_taken_is_refused(self):
        ticket = self.copied()
        self.merged({'docs/adr/ADR-001-other.md': ADR, 'docs/README.md': '# Index\n[[adr/ADR-001-other]]\n'})
        sh(self.does['design.1'], ticket.job.repo)
        self.assertIsNone(ticket.checks.design(ticket.checks.head(), False))
        self.assertEqual(ticket.branch.join('after-1', ticket.branch.newer()), '')
        self.assertIn('ADR-001-half.md has the number of docs/adr/ADR-001-other.md', ticket.checks.design(ticket.checks.head(), False))

    def test_a_design_has_to_name_its_files(self):
        ticket = self.copied()
        table = 'docs/architecture/proof.md'
        sh(self.does['design.1'], ticket.job.repo)
        good = (ticket.place.run(f'cat {table}', ticket.job.repo)).out
        self.assertEqual(ticket.checks.planned(ticket.checks.head()), ['src/half.py', 'test/unit/test_half.py'])
        for line in ('', 'Files: none', 'Files: `src/*.py`', 'Files: `src/`', 'Files: `/src/a.py`', 'Files: `docs/README.md`'):
            with self.subTest(line):
                self.do('wrong', {table: good.split('Files:')[0] + line + '\n'})
                sh(self.does['wrong'], ticket.job.repo)
                self.assertIn('begins with "Files:"', ticket.checks.design(ticket.checks.head(), False))

    def test_a_ticket_starts_only_after_those_that_it_depends_on(self):
        note = NOTE.replace('T-001', 'T-002')
        (self.project / 'tickets/TOY-T-002-double.md').write_text(note + '- Dependencies: the function, see\n  - [[TOY-T-001-halve]]\n')
        self.commit()
        went = []
        with mock.patch.object(runs, 'go_on', lambda *run: went.append(run[2]) or True):
            self.assertEqual(main(['start', 'toy-t-001', 'toy-t-002'], self.project), 1)
            self.assertEqual(went, [])
            self.assertEqual(main(['start', 'toy-t-001'], self.project), 0)
            folder = self.other('TOY-T-001', link='one')
            self.github['one'] = 'OPEN'
            self.assertEqual(main(['start', 'toy-t-002'], self.project), 1)
            checked = self.root / 'runs/toy/toy-t-002'
            with mock.patch('factory.ticket.Ticket.ready', lambda one: one.job.save(checked / 'job.json') or True):
                self.assertEqual(main(['ready', 'toy-t-002'], self.project), 0)
            cut = Record(checked)
            self.assertFalse(cut.begun())
            cut.state['writing'] = 'design.1'
            self.assertTrue(cut.begun())  # An architect that was cut off may have committed something.
            self.assertEqual(main(['start', 'toy-t-002'], self.project), 1)  # That it was checked changes nothing.
            self.merged({'src/late.py': 'LATE = 1\n'}, 'one')
            self.assertEqual(main(['start', 'toy-t-002'], self.project), 0)
            self.assertFalse((checked / 'job.json').exists())  # It starts from the commit that holds the other one.
            self.assertEqual(Record(checked).state['done'], {})
        self.assertEqual(went, ['TOY-T-001', 'TOY-T-002'])
        self.assertEqual(Record(folder).stands()[0], 'merged')

    def test_a_finished_ticket_that_was_only_checked_here_holds_nobody_up(self):
        (self.project / 'tickets/TOY-T-002-double.md').write_text(NOTE.replace('T-001', 'T-002') + '- Dependencies: TOY-T-001, as ADR-002 says\n')
        self.commit()
        folder, went = self.root / 'runs/toy/toy-t-001', []
        with mock.patch('factory.ticket.Ticket.ready', lambda one: one.job.save(folder / 'job.json') or True):
            self.assertEqual(main(['ready', 'toy-t-001'], self.project), 0)
        self.assertEqual(main(['allow', 'toy-t-001', 'pull_request'], self.project), 0)
        self.assertEqual(main(['list'], self.project), 0)
        self.assertEqual(json.loads(self.print.call_args.args[0])['stands'], 'not started')
        runs.wait(Home.here(), self.project)
        self.assertIn('nothing new', self.print.call_args.args[0])
        with mock.patch.object(runs, 'go_on', lambda *run: went.append(run[2]) or True):
            self.assertEqual(main(['start', 'toy-t-002'], self.project), 0)
            self.assertIn('depends on TOY-T-001, which has no run here', self.print.call_args.args[0])
            kept = []

            def cut_off(*_):
                kept.append(json.loads((folder / 'state.json').read_text()))
                raise KeyboardInterrupt
            with mock.patch('factory.ticket.Panes.begin', cut_off), self.assertRaises(KeyboardInterrupt):
                main(['run', 'toy-t-001'], self.project)  # Started, and cut off before an agent did anything.
            self.assertIn('ended', kept[0])  # It was on disk already, for a program that ends without a word.
            self.assertFalse((folder / GOING).exists())
            self.assertEqual(main(['start', 'toy-t-002'], self.project), 1)
        self.assertEqual(went, ['TOY-T-002'])

    def test_a_merge_is_told(self):
        self.commit()
        self.other(link='two', ended=True)
        self.github['two'] = 'OPEN'
        for stands in ('finished', 'merged'):
            with clock(runs, lambda _: self.github.update(two='MERGED')):
                runs.wait(Home.here(), self.project, look=-1)
            self.assertEqual(json.loads(self.print.call_args.args[0])['stands'], stands)
        runs.wait(Home.here(), self.project)
        self.assertIn('nothing new', self.print.call_args.args[0])


class LineTest(Play):
    def test_as_many_at_once_as_the_container_has_room_for(self):
        control = self.root / 'control'
        control.mkdir()
        (control / 'memory.max').write_text('8589934592\n')
        (control / 'cpu.max').write_text('200000 100000\n')
        self.assertEqual(line.limits(control), (2, 8 * 2 ** 30))
        for given, places in (((4, 8 * 2 ** 30), 1), ((12, 8 * 2 ** 30), 2), ((1, 2 ** 30), 1), ((16, 64 * 2 ** 30), 4)):
            with self.subTest(given), mock.patch.object(line, 'limits', lambda given=given: given):
                self.assertEqual(line.places(), places)
        (control / 'memory.max').write_text('max\n')
        (control / 'cpu.max').write_text('max 100000\n')
        self.assertEqual(line.limits(control), line.limits(self.root / 'nothing'))

    def test_who_finds_no_place_waits_for_one(self):
        record, order = self.ticket().record, []
        one, two = Line(self.root / 'line', record), Line(self.root / 'line', record)
        with mock.patch.object(line, 'places', lambda: 1):
            first = one.turn()
            first.__enter__()

            def slept(_):
                order.append('waited')
                first.__exit__(None, None, None)
            with clock(line, slept), two.turn():
                order.append('its turn')
            with one.turn():
                order.append('free again')
        self.assertEqual(order, ['waited', 'its turn', 'free again'])
        self.assertEqual([one['step'] for one in record.lines()], ['waits in line for the full checks'])

    def test_time_in_line_counts_once_and_not_while_the_ticket_waits_for_itself(self):
        record, now = self.ticket().record, [100.0]
        rested = []
        record.rest = rested.append
        mine = Line(self.root / 'line', record)
        with mock.patch.object(line, 'places', lambda: 1):
            for who, counted in ((Line(self.root / 'line', record), [5.0]), (mine, [])):
                rested.clear()
                first = who.turn()
                first.__enter__()

                def slept(_, first=first):
                    now[0] += 5
                    first.__exit__(None, None, None)
                with mock.patch.object(line, 'time', SimpleNamespace(monotonic=lambda: now[0], sleep=slept)), mine.turn():
                    self.assertEqual(rested, counted)


if __name__ == '__main__':
    unittest.main()
