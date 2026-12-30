"""Rounds of review: independent readers, proofs, the checker, corrections, and another look."""
from concurrent.futures import ThreadPoolExecutor

from .checker import only
from .orchestrator import dump
from .proofs import kind_of


def listed(answer):
    """What is wrong with a list of findings, or None."""
    found = answer.get('findings')
    if isinstance(found, list) and all(isinstance(f, dict) and f.get('id') and f.get('title') for f in found) \
            and len({f['id'] for f in found}) == len(found):
        return None
    return 'It must hold a list "findings", each with its own "id" and a "title".'


def compared(answer):
    """The reader of the old behaviour also names every difference, those that the design asks for too."""
    found = answer.get('changed')
    if not isinstance(found, list) or not all(isinstance(c, dict) and c.get('id') and c.get('what') for c in found) \
            or len({c['id'] for c in found}) != len(found):
        return ('It must hold a list "changed", each with its own "id" and "what", with every old behaviour that is '
                'different now. The list may be empty.')
    return listed(answer)


class Review:
    def __init__(self, record, agents, prompts, checks, proofs, checker, authors, orchestrator, reading, settings):
        self.record, self.agents, self.prompts, self.checks = record, agents, prompts, checks
        self.proofs, self.checker, self.authors = proofs, checker, authors
        self.orchestrator, self.reading, self.settings = orchestrator, reading, settings

    def rounds(self, name, kind, readers, first, author, check, head, since=None, family=None, wrong=None):
        """Until nothing has to be corrected. readers: who -> seat; first: who -> its first text; check: what the program
        asks of a corrected commit; family: whose conversations go on; wrong: the check of a reader's first answer.
        Returns the commit that came out."""
        family, most, wrong = family or name, self.settings.limits['rounds'], wrong or {}
        rooms, mine, asked, said, turn = {who: f'{family}-{who}' for who in readers}, {}, set(readers), '', 0
        while True:
            turn += 1
            step = f'{name}-{turn}'
            self.reading.show(head, since)
            self.orchestrator.in_time()
            texts = {who: self.again(family, mine.get(who), said) if since else first[who] for who in readers if who in asked}
            with ThreadPoolExecutor() as pool:
                jobs = {who: pool.submit(self.agents.ask, f'{step}-{who}', readers[who], rooms[who], text,
                                         listed if since else wrong.get(who, listed)) for who, text in texts.items()}
                answers = {who: job.result() for who, job in jobs.items()}
            self.record.changes([{**c, 'id': f'{step}-{who}-{c["id"]}'} for who, answer in answers.items()
                                 for c in answer.get('changed') or [] if not since])
            open_ = self.checker.decided(step, kind, self.reported(step, answers, head, readers, rooms), head)
            self.record.log(f'{step}: result', findings=sum(len(answer['findings']) for answer in answers.values()),
                            fix_now=[f['title'] for f in open_])
            guidance = ''
            if open_ and turn > most:
                open_, guidance = self.checker.used_up(step, name, kind, open_, owner_only=turn > most + 1)
            if not open_:
                return head
            said, dropped = self.authors.correct(step, author, open_, self.checker, turn >= most, guidance)
            before, head = head, self.authors.settled(f'{step}-fix', author, check)
            left = [f for f in open_ if f['id'] not in dropped]
            if head == before:  # Everything was dropped after an objection.
                return head
            if kind == 'code' and self.closed(step, left, before, head):
                return head
            mine = {who: [f['id'].removeprefix(f'{step}-{who}-') for f in left if f['by'] == who] for who in readers}
            # After the first correction everybody looks at the changes; later only who still had something open.
            since, asked = before, ({who for who in readers if mine[who]} if turn > 1 else set()) or set(readers)

    def again(self, family, mine, said):
        """The text for a reader who sees the corrections."""
        settled = [only(f, 'id', 'title', 'decision', 'reason') for f in self.record.findings
                   if f.get('decision') in ('later', 'wrong') and f['id'].startswith(f'{family}-')]
        return self.prompts.fill('recheck.md', MINE=dump(mine) if mine else 'none, but look at the changes',
                                 SAID=said[-6000:], SETTLED=dump(settled) if settled else 'none')

    def reported(self, step, answers, head, readers, rooms):
        """The findings of this round with the result of their proofs. A proof that fails may be corrected once."""
        items = [{**f, 'id': f'{step}-{who}-{f["id"]}', 'by': who, 'blocks': bool(f.get('blocks')),
                  'as_before': who in self.settings.readers['before']}
                 for who, answer in answers.items() for f in answer['findings']]

        def run(name, some):
            return self.record.once(name, lambda: self.proofs.run(some, head, name)) if some else {}
        shown = run(f'{step}-proofs', [f for f in items if f['blocks'] or (f.get('proof') or {}).get('content')])
        for f in items:
            f['holds'], f['output'] = shown.get(f['id'], (False, ''))
        for who in answers:
            failed = {f['id']: f for f in items if f['by'] == who and f['blocks'] and not f['holds']}
            if not failed:
                continue

            def wrong(answer, ids=frozenset(failed)):
                if listed(answer):
                    return listed(answer)
                return None if all(f['id'] in ids for f in answer['findings']) else f'It may hold only these ids: {sorted(ids)}.'
            answer = self.agents.ask(
                f'{step}-proofs-{who}', readers[who], rooms[who], 'These proofs did not show the problem. If the proof was '
                'wrong, correct it; if the finding was, set "blocks" to false. Answer with one JSON object of the same form '
                'that holds only these findings, with these ids.\n'
                + dump([{**only(f, 'id', 'title'), 'output': f['output'][-2500:]} for f in failed.values()]), wrong)
            for f in answer['findings']:
                failed[f['id']].update({**f, 'blocks': bool(f.get('blocks'))})
            shown = run(f'{step}-proofs-{who}-second', [f for f in failed.values() if f['blocks']])
            for f in failed.values():
                f['holds'], f['output'] = shown.get(f['id'], (False, f['output']))
        return items

    def closed(self, step, items, before, head):
        """Gaps in the tests that were closed with tests alone need no new round: a program sees whether the tests now
        notice the change."""
        if any(kind_of(f) != 'mutant' for f in items) or not self.checks.tests_only(before, head):
            return False
        shown = self.record.once(f'{step}-closed', lambda: self.proofs.run(items, head, f'{step}-closed'))
        done = not any(holds for holds, _ in shown.values())
        self.record.log(f'{step}: only tests changed', another_round=not done)
        return done
