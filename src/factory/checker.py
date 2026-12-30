"""The checker: an agent that neither wrote nor reviewed decides about every finding, and its decision counts."""
from .orchestrator import dump
from .proofs import kind_of, proper

DECISIONS = ('fix_now', 'later', 'wrong')
CLOSED = ('"closed" means that the product is right now, and that a proof which still fails expects more than is right.')
QUOTE = '"quote": in "path" and "content" the file and the exact text of the {what}, and in "example" {example}.'
PROOFS = {
    'design': 'A proof here is ' + QUOTE.format(
        what='rule that the design breaks',
        example='one concrete case: the starting state, what happens, and the wrong result'),
    'code': 'A proof is one of these. "test": in "path" and "content" a complete new test file, placed like {{EXAMPLE_TEST}}, '
            'that fails on this product and would pass on a correct one. "mutant": in "content" a unified diff (git apply) of '
            'product files that breaks an acceptance scenario while all existing tests still pass. Only for a document, '
            + QUOTE.format(what='untrue statement', example='what is true and where that can be seen')}


def only(item, *names):
    return {name: item.get(name) for name in names}


def deciding(ids, *more):
    """The check of an answer that must decide about exactly these findings. more: further decisions it may take."""
    def wrong(answer):
        given = [d for d in answer.get('decisions') or [] if isinstance(d, dict)]
        if sorted(str(d.get('id')) for d in given) == sorted(ids) \
                and all(d.get('decision') in (*DECISIONS, *more) and d.get('reason') and proper(d.get('proof')) for d in given):
            return None
        return (f'It must hold one decision ({", ".join((*DECISIONS, *more))}) with a reason, and a proof only as an object of texts, '
                f'for exactly these ids: {sorted(ids)}.')
    return wrong


def deciding_or_same(ids, earlier):
    """The same, where a finding may also be the same as another one."""
    def wrong(answer):
        given = {d.get('id'): d for d in answer.get('decisions') or [] if isinstance(d, dict)}
        if set(given) != ids:
            return f'It must hold a decision for exactly these ids: {sorted(ids)}.'
        for name, d in given.items():
            if d.get('decision') not in (*DECISIONS, 'same') or not d.get('reason'):
                return f'{name} needs one of the four decisions and a reason.'
            if not proper(d.get('proof')):
                return f'The proof of {name} must be an object whose values are texts.'
            if d['decision'] != 'same':
                continue
            other = d.get('same_as')
            if other == name or other not in ids | earlier:
                return f'"same_as" of {name} must be the id of another finding.'
            if other in ids and given[other].get('decision') == 'same':
                return f'"same_as" of {name} must point to a finding that is not itself "same".'
        return None
    return wrong


def final(item, known):
    """The decision that counts for a finding, also when it is the same as another one."""
    seen = set()
    while item['decision'] == 'same' and item['id'] not in seen:
        seen.add(item['id'])
        item = known[item['same_as']]
    return 'fix_now' if item['decision'] == 'same' else item['decision']


class Checker:
    def __init__(self, record, agents, prompts, proofs, orchestrator, job):
        self.record, self.agents, self.prompts, self.proofs = record, agents, prompts, proofs
        self.orchestrator, self.job = orchestrator, job

    def ask(self, step, session, text, wrong):
        return self.agents.ask(step, 'checker', session, text, wrong)

    def decided(self, step, kind, items, head, still=()):
        """Decides about every finding of a round. still: ids that a program sees open already.
        Returns what has to be corrected now."""
        if not items:
            return []
        ids = {f['id'] for f in items}
        earlier = {f['id']: f for f in self.record.findings if f['id'] not in ids}
        told = [{**only(f, 'id', 'by', 'blocks', 'title', 'rule', 'where', 'why', 'when', 'proof', 'holds'),
                 'output': f['output'][-1200:]} for f in items]
        before = [only(f, 'id', 'title', 'where', 'decision', 'reason') for f in earlier.values()]
        text = self.prompts.fill('checker.md', PROOF_FORMS=PROOFS[kind], FINDINGS=dump(told),
                                 EARLIER=dump(before) if before else 'none')
        answer = self.ask(f'{step}-checker', f'{step}-checker', text, deciding_or_same(ids, set(earlier)))
        by_id = {d['id']: d for d in answer['decisions']}
        for f in items:
            d = by_id[f['id']]
            f.update(decision=d['decision'], reason=d['reason'], same_as=d.get('same_as'))
            if d['decision'] == 'fix_now' and not f['holds'] and d.get('proof'):
                f['proof'] = d['proof']
        self.prove_wanted(step, items, head)
        known = {**earlier, **{f['id']: f for f in items}}
        for f in items:  # The same as something that was corrected in an earlier round: then it is open again.
            if f['decision'] == 'same' and f['same_as'] in set(earlier) - set(still) and final(f, known) == 'fix_now':
                f['decision'] = 'fix_now' if f['holds'] else 'later'
        for f in items:
            self.record.finding({**{name: value for name, value in f.items() if name != 'output'}, 'head': head})
        return [f for f in items if f['decision'] == 'fix_now']

    def prove_wanted(self, step, items, head):
        """What the checker wants corrected needs a proof too. It may correct a proof once; what stays unproven is for
        later."""
        for turn in (1, 2):
            open_ = [f for f in items if f['decision'] == 'fix_now' and not f['holds']]
            if not open_:
                return
            name = f'{step}-checker-proofs-{turn}'
            shown = self.record.once(name, lambda: self.proofs.run(open_, head, name))
            for f in open_:
                f['holds'], f['output'] = shown[f['id']]
            failed = {f['id']: f for f in open_ if not f['holds']}
            if not failed:
                return
            if turn == 2:
                for f in failed.values():
                    f.update(decision='later', unproven=True,
                             reason=f['reason'] + ' (Nobody could prove it, so it does not hold up this ticket.)')
                return
            again = self.ask(f'{step}-checker-second', f'{step}-checker', 'These proofs do not show the problem. Correct the '
                             'proof, or change the decision. Answer with the same form and only these ids.\n'
                             + dump([{'id': i, 'output': f['output'][-2500:]} for i, f in failed.items()]),
                             deciding(set(failed)))
            for d in again['decisions']:
                failed[d['id']].update(decision=d['decision'], reason=d['reason'],
                                       **({'proof': d['proof']} if d.get('proof') else {}))

    def disputed(self, step, author, items):
        """The author says that these findings are wrong or closed. The checker reads the evidence and decides again.
        Returns the ids that need no correction any more."""
        answer = self.ask(f'{step}-objection', f'{step}-checker', f'{self.opening(step)}The {author} was told to fix these '
                          'findings and answers that they are wrong or closed already ("objection"). Look at the evidence in '
                          f'the files and decide each one again, with fix_now, later, wrong or closed. {CLOSED} Answer with one '
                          'JSON object and only these ids: {"decisions":[{"id":"...","decision":"...","reason":"..."}]}\n'
                          + self.known(items, 'objection'), deciding({f['id'] for f in items}, 'closed'))
        return {f['id'] for f in items if self.settle(f, answer) != 'fix_now'}

    def opening(self, step):
        """What a checker has to know first, unless this conversation has begun."""
        return '' if f'{step}-checker' in self.record.state['sessions'] else self.prompts.fill('disputed.md') + '\n\n'

    def known(self, items, *more):
        """All that is known about these findings, for a checker who may not have seen them yet."""
        return dump([{**only(f, 'id', 'by', 'title', 'rule', 'where', 'why', 'when', 'proof', 'reason', *more),
                      'output': str(f.get('output') or '')[-1200:]} for f in items])

    def settle(self, f, answer):
        """What the checker decided in the end. What is closed counts as corrected."""
        given = next(d for d in answer['decisions'] if d['id'] == f['id'])
        f.update(decision='fix_now' if given['decision'] == 'closed' else given['decision'], reason=given['reason'],
                 settled_by='checker')
        self.record.finding(only(f, 'id', 'decision', 'reason', 'settled_by', 'objection'))
        return given['decision']

    def used_up(self, step, name, kind, open_, owner_only):
        """No rounds left: what does no serious harm is written down and the work goes on.
        Returns what still has to be corrected, and what the author is told."""
        ids = {f['id'] for f in open_}
        gaps = {f['id'] for f in open_ if kind == 'code' and kind_of(f) == 'mutant'}

        def wrong(answer):
            fault = deciding(ids, 'closed')(answer)
            if fault:
                return fault
            stay = {d['id'] for d in answer['decisions'] if d['decision'] == 'fix_now'}
            if stay & gaps:
                return ('The product is right in these, only a test is missing, so they cannot stay fix_now: '
                        f'{sorted(stay & gaps)}.')
            return None if not stay or answer.get('question') else 'When a finding stays fix_now it needs "question".'
        told = self.ask(f'{step}-used-up', f'{step}-checker', self.opening(step)
                        + self.prompts.fill('used-up.md', NAME=name, CLOSED=CLOSED) + '\n' + self.known(open_), wrong)
        still = [f for f in open_ if self.settle(f, told) == 'fix_now']
        if not still:
            self.record.log(f'{step}: written down, the work goes on', findings=[f['title'] for f in open_])
            return [], ''
        way, words = self.orchestrator.ask(
            f'{step}-open', f'After the last round of corrections this is still wrong in {self.job.ticket}:\n'
            f'{told["question"]}\n\n{dump([only(f, "id", "title", "where", "why", "when", "reason") for f in still])}',
            {'again': 'the author gets one more round, with your text',
             'later': 'the ticket goes on with this fault in it, written down'},
            owner_only=owner_only, only_owner=('later',))
        if way == 'later':
            for f in still:
                self.record.finding({'id': f['id'], 'decision': 'later', 'reason': 'The owner decided to do it later.',
                                     'settled_by': 'owner'})
            return [], ''
        return still, f'\n\n{words}'
