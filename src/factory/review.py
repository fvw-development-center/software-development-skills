"""Rounds of review: independent readers, proofs, the checker, corrections, and another look."""
from concurrent.futures import ThreadPoolExecutor

from .checker import only
from .orchestrator import dump
from .proofs import kind_of, proper


def listed(answer):
    """What is wrong with a list of findings, or None."""
    found = answer.get('findings')
    if not isinstance(found, list) or not named(found, 'title'):
        return 'It must hold a list "findings", each with its own "id" and a "title".'
    if not all(proper(f.get('proof')) for f in found):
        return 'A "proof" must be an object whose values are texts. Leave it out where you have none.'
    return None


def named(items, *names):
    """Whether each item is an object with an id of its own and these texts."""
    return all(isinstance(item, dict) and all(isinstance(item.get(name), str) and item[name] for name in ('id', *names))
               for item in items) and len({item['id'] for item in items}) == len(items)


def compared(answer):
    """The reader of the old behaviour also names every difference, those that the design asks for too."""
    found = answer.get('changed')
    if not isinstance(found, list) or not named(found, 'what'):
        return ('It must hold a list "changed", each with its own "id" and "what", with every old behaviour that is '
                'different now. The list may be empty.')
    return listed(answer)


CHANGED = ('Give the list "changed" again in full too, as the product is now: without what the corrections restored, with '
           'what they made different.')
UNDONE = ('\n\nYou were asked for these already. Either nothing was committed for them, or a program ran the proof again and '
          'it still shows the problem ("output"). Correct them. If you are sure that one is closed, because its proof expects more than is '
          'right, object with your evidence.')


class Review:
    def __init__(self, record, agents, prompts, checks, proofs, checker, authors, orchestrator, reading, settings):
        self.record, self.agents, self.prompts, self.checks = record, agents, prompts, checks
        self.proofs, self.checker, self.authors = proofs, checker, authors
        self.orchestrator, self.reading, self.settings = orchestrator, reading, settings

    def rounds(self, name, kind, readers, first, author, check, head, since=None, families=None, also=None, still=(),
               said=''):
        """Until nothing has to be corrected. readers: who -> seat; first: who -> its first text, where a reader without one
        joins after the first correction; check: what the program asks of a corrected commit; since: the commit that the
        readers know already; families: who -> the reading whose conversation goes on; also: who -> the check of its answers
        and what it is asked for again after corrections; still: findings that are open already; said: by the author.
        Returns the commit that came out."""
        families, also, still = {**dict.fromkeys(readers, name), **(families or {})}, also or {}, list(still)
        most, rooms = self.settings.limits['rounds'], {who: f'{families[who]}-{who}' for who in readers}
        mine, unsure, asked, everybody, turn = {}, {}, set(readers if since else first), True, 0
        while True:
            turn += 1
            step = f'{name}-{turn}'
            self.reading.show(head, since)
            self.orchestrator.in_time()
            texts = {who: self.again(families[who], mine.get(who), unsure.get(who), said, also.get(who)) if since else first[who]
                     for who in readers if who in asked and since != head}  # Nobody reads the same commit twice.
            everybody = everybody and (turn == 1 or not texts)
            with ThreadPoolExecutor() as pool:
                jobs = {who: pool.submit(self.agents.ask, f'{step}-{who}', readers[who], rooms[who], text,
                                         also[who][0] if who in also else listed) for who, text in texts.items()}
                answers = {who: job.result() for who, job in jobs.items()}
            for who in also.keys() & answers.keys():
                self.record.told(who, answers[who])
            # What a program still saw stays open, whatever the readers say.
            open_ = still + self.checker.decided(step, kind, self.reported(step, answers, head, readers, rooms, since is None), head,
                                                 {f['id'] for f in still})
            self.record.log(f'{step}: result', findings=sum(len(answer['findings']) for answer in answers.values()),
                            fix_now=[f['title'] for f in open_])
            guidance = ''
            if open_ and turn > most:
                open_, guidance = self.checker.used_up(step, name, kind, open_, owner_only=turn > most + 1)
            if not open_:
                return head
            before = head
            said, dropped, head, still, lost = self.corrected(step, kind, author, open_, check, head, turn >= most, guidance)
            left = [f for f in open_ if f['id'] not in dropped]
            if not left and head == before:  # Everything was dropped after an objection.
                return head
            if kind == 'code' and all(kind_of(f) == 'mutant' for f in left) and self.checks.tests_only(before, head) \
                    and not lost and not self.record.unmet():
                # Gaps in the tests, closed with tests alone: a program saw it, so nobody has to read again.
                self.record.log(f'{step}: only tests changed', another_round=bool(still))
                if not still:
                    return head
            mine, unsure = ({who: [f['id'].removeprefix(f'{step}-{who}-') for f in some if f.get('by') == who] for who in readers}
                            for some in (left, [f for f in left if f['id'] in lost]))
            # Everybody looks at the first corrections; later only who still had something open, and who keeps a list.
            since, asked = before, {who for who in readers if everybody or mine[who] or who in also} or set(readers)

    def corrected(self, step, kind, author, items, check, head, last=False, guidance=''):
        """The author corrects these findings, and gets once more what a program still sees. Returns what it said, the ids
        that were dropped, the commit, what is still open, and the ids whose proof could not be run again."""
        said, dropped, open_, unsure, before = [], set(), items, set(), head
        for name in (step, f'{step}-again'):
            # A checker who has to judge an objection sees what the author did.
            words, gone = self.authors.correct(name, author, open_, self.checker, last, guidance,
                                               lambda: self.reading.show(self.checks.head(), before))
            tried, head = head, self.authors.settled(f'{name}-fix', author, check)
            said, dropped, guidance = [*said, words], dropped | gone, UNDONE
            if head == tried:
                open_ = [f for f in open_ if f['id'] not in gone]
            else:  # Also those that were closed already: this correction can have opened them again.
                open_, unsure = self.undone(name, kind, [f for f in items if f['id'] not in dropped], head)
            if not open_:
                break
        return '\n'.join(said), dropped, head, open_, unsure

    def undone(self, step, kind, items, head):
        """Which of these a program still sees after a correction, because their proof holds, and the ids of those whose
        proof does not run any more, which only a reader can judge."""
        ran = [f for f in items if kind == 'code' and f.get('holds') and kind_of(f) in ('test', 'mutant')]
        if not ran:
            return [], set()
        name = f'{step}-proofs-again'
        shown = self.record.once(name, lambda: self.proofs.run(ran, head, name, again=True))
        return ([{**f, 'output': shown[f['id']][1]} for f in ran if shown[f['id']][0]],
                {f['id'] for f in ran if shown[f['id']][0] is None})

    def again(self, family, mine, unsure, said, also):
        """The text for a reader who sees the corrections."""
        settled = [only(f, 'id', 'title', 'decision', 'reason') for f in self.record.findings
                   if f.get('decision') in ('later', 'wrong') and f['id'].startswith(f'{family}-')]
        return self.prompts.fill('recheck.md', MINE=dump(mine) if mine else 'none, but look at the changes',
                                 UNSURE=f' The proof of {dump(unsure)} does not run any more, so only you can tell.' if unsure else '',
                                 ALSO=also[1] if also else '', SAID=said[-6000:], SETTLED=dump(settled) if settled else 'none')

    def reported(self, step, answers, head, readers, rooms, first):
        """The findings of this round with the result of their proofs. A proof that fails may be corrected once. In the first
        reading, what was lost since the ticket began has to have worked before; later it can also be new."""
        items = [{**f, 'id': f'{step}-{who}-{f["id"]}', 'by': who, 'blocks': bool(f.get('blocks')),
                  'as_before': who in self.settings.readers['before'], 'worked': first and who in self.settings.readers['before']}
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
