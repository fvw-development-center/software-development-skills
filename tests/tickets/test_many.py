"""Many tickets of one project at the same time (ADR-058)."""
import json
import time
from types import SimpleNamespace
from unittest import mock
import unittest

from factory import line, others, runs
from factory.__main__ import main
from factory.line import Line
from factory.others import Others, fate
from factory.record import MERGED, Record, Trouble
from factory.settings import Home
from support.ticket_play import ADR, GOOD, NOTE, Play, sh

THIRD = {'src/third.py': 'def third(n): return n // 3\n',
         'test/unit/test_third.py': 'import unittest\nfrom src.third import third\nclass T(unittest.TestCase):\n'
                                    '    def test_third(self): self.assertEqual(third(10), 3)\n'}
OTHER = '# Proof\n\n## TOY-T-002\n\n| Scenario | Test |\n|---|---|\n| Third | `test/unit/test_third.py` |\n\nFiles: `src/third.py`\n'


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
        record.state.update(claim={'at': at, 'files': list(files), 'builds': builds}, **state)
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
        with self.when_it_waits(lambda: None, lambda: self.merged({**THIRD, 'docs/architecture/proof.md': OTHER})):
            ticket = self.play()
        self.assertEqual(self.stood, ['waits for TOY-T-002'] * 2)
        after = self.calls[self.calls.index('design-review-1-a'):]
        self.assertEqual([step for step in after if not step.startswith('design-review')][:4],
                         ['clear-1.1', 'clear-1-review-1-a', 'clear-1-review-1-b', 'build.1'])
        self.assertIn('TOY-T-002 changed files', self.told['clear-1.1'])
        self.assertIn('Other tickets were merged', self.told['clear-1-review-1-a'])
        self.assertEqual(ticket.job.start, sh('git rev-parse main', self.project))
        proof = ticket.checks.show(ticket.checks.git("rev-parse ':/^Take in main'").strip(), 'docs/architecture/proof.md')
        self.assertIn('## TOY-T-002', proof)  # Git kept the lines of both.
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
        self.assertEqual(ticket.record.state['accepted'], ticket.checks.head())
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
        self.do('after-1.1', {'src/half.py': GOOD + third})
        ticket = self.play()
        self.assertEqual(self.calls[done], 'after-1.1')
        self.assertEqual(set(self.calls[done + 1:]), {'after-1-review-1-c', 'after-1-review-1-o'})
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
        self.assertEqual(ticket.branch.join('after-1', ticket.branch.newer()), [])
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
            self.github['one'] = 'MERGED'
            self.assertEqual(main(['start', 'toy-t-002'], self.project), 0)
        self.assertEqual(went, ['TOY-T-001', 'TOY-T-002'])
        self.assertEqual(Record(folder).stands()[0], 'merged')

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


if __name__ == '__main__':
    unittest.main()
