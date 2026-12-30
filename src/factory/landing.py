"""From a finished ticket to the project's main branch (ADR-058, ADR-059).

A finished ticket has a list of things that still came up, one after the other: the main branch moved, or the checks on
GitHub fail. Each is worked off to its end before the next one is looked for, also after a restart."""
from contextlib import suppress
import json
import re
import time

from .others import fate
from .publish import run
from .record import Trouble, alone

GREEN = ('SUCCESS', 'NEUTRAL', 'SKIPPED')
PATIENCE = 600  # seconds in which GitHub has to know about a push and to start the checks


def left(torn):
    return (f' Git could not join these files and left both versions in them, in a merge that is not finished: {", ".join(torn)}. '
            'Join them so that what each side wants still holds, and commit that merge.' if torn else '')


def checks(about):
    """The checks of a pull request that have not ended, and those that failed, by their link."""
    open_, failed = [], {}
    for one in about['statusCheckRollup'] or ():
        name, link = one.get('name') or one.get('context'), one.get('detailsUrl') or one.get('targetUrl') or ''
        ended = one.get('conclusion') if 'conclusion' in one else one.get('state')  # Two kinds of checks, two forms.
        if ended in (None, '', 'PENDING', 'EXPECTED'):
            open_.append(name)
        elif ended not in GREEN:
            failed[link or name] = name
    return open_, failed


class Landing:
    def __init__(self, ticket):
        self.ticket, self.record, self.job = ticket, ticket.record, ticket.job

    def _work_off(self, head, look):
        """look says what has to be done with a commit, or None. Returns the commit that came out."""
        state = self.record.state
        while True:
            turn = state.get('after', 0) + 1
            name = f'after-{turn}'
            what = state['done'].get(name) or look(head)
            if not what:
                return head
            self.record.once(name, lambda: what)
            head = self._join(name, what['main'], head) if 'main' in what else self._correct(name, what['github'], head)
            state.update(after=turn, head=head)
            self.record.save()

    # The newest main branch.

    def on_top(self, head):
        """The ticket on top of what was merged meanwhile."""
        return self._work_off(head, lambda _: self._moved())

    def _moved(self):
        commit = self.ticket.branch.newer()
        return {'main': commit} if commit else None

    def _join(self, name, commit, head):
        """Joined, with the full checks again. It is read again if its own change is not the same any more."""
        t = self.ticket
        own = self.record.once(f'{name}-own', lambda: t.checks.own_change(head))
        torn = t.branch.join(name, commit)
        if torn:
            t.authors.write(name, 'builder', t.prompts.fill('join.md', TORN=left(torn)))
        joined = t.authors.settled(name, 'builder', t.thorough)
        if not torn and t.checks.own_change(joined) == own:
            return joined
        return self._read(name, joined, head, t.moved('change'))

    def _read(self, name, head, before, said):
        """The last readers look at what is new, and what they have corrected is checked again."""
        t = self.ticket
        read = t.review.rounds(f'{name}-review', 'code', t.last_readers(), {}, 'builder', t.quick, head, since=before,
                               families=t.know_all(), also=t.lists(last=True), said=said)
        self.record.state['report'] = f'{name}-report'  # The one from before is about another version.
        return read if read == head else t.finish(read, f'{name}-final')

    # The merge.

    def merge(self, head):
        """Merges the pull request if the owner allowed it: only the commit that was read and checked, only on the newest main
        branch, and only when the checks on GitHub are green."""
        if self._allowed() and self._wanted():
            self._work_off(head, self._try)

    def _allowed(self):
        return {'pull_request', 'merge'} <= {*self.record.allowed()}

    def _wanted(self):
        """Whoever allowed the merge did not know yet what the last reader or a proof would say."""
        faults = [f'Not met, says the last reader: {name}' for name in self.record.unmet()] + [
            f'Proven, and put off: {f["title"]} ({f.get("reason")})' for f in self.record.put_off() if f.get('blocks') and f.get('holds')]
        if not faults:
            return True
        return self.record.ask_owner(
            f'merge-with-{len(faults)}-faults', f'{self.job.ticket} may be merged, but it has faults that you should know '
            'first:\n- ' + '\n- '.join(faults) + '\nShould it be merged as it is?',
            {'yes': 'it is merged', 'no': 'the pull request stays open'})[0] == 'yes'

    def _try(self, head, pause=30):
        """Merges it as soon as that is right. Returns what has to be done first, or None if there is nothing more to do."""
        state, began, silent = self.record.state, time.monotonic(), None
        if f'pull-request-{head}' not in state['done']:
            self.ticket.publish(head)
        state['waits'] = ['the checks on GitHub']
        self.record.save()
        self.ticket.panes.stands(self.record.stands()[0])
        try:
            while True:
                with alone(self.record.folder.parent):  # Two tickets that merge at once would not know of each other.
                    try:
                        became, moved, about = fate(self.record.folder, self.job.project), self._moved(), self._view()
                        silent = None
                    except Trouble:  # GitHub may answer again in a while.
                        silent = silent or time.monotonic()
                        if time.monotonic() - silent > PATIENCE:
                            raise
                    else:
                        if became != 'open' or not self._allowed():
                            self.record.log({'merged': 'MERGED', 'gone': 'the pull request was closed'}.get(
                                became, 'merging is not allowed any more'), link=state['link'])
                            return None
                        if moved:
                            return moved
                        open_, failed = checks(about)
                        same = about['headRefOid'] == head  # GitHub needs a moment after a push.
                        if same and not open_ and failed and not failed.keys() & {*state.get('failed', ())}:
                            return {'github': failed}  # One that was looked at already is about to run again.
                        if state.get('asked') != head and self._ready(same, about, time.monotonic() - began > PATIENCE):
                            run('gh', 'pr', 'merge', state['link'], f'--{self.job.settings.merge}', '--match-head-commit', head,
                                cwd=self.job.project)
                            state['asked'] = head
                            continue
                now = time.monotonic()
                time.sleep(pause)
                self.record.rest(time.monotonic() - now)
        finally:
            state['waits'] = []
            self.record.save()

    def _view(self):
        return json.loads(run('gh', 'pr', 'view', self.record.state['link'], '--json', 'headRefOid,statusCheckRollup',
                              cwd=self.job.project))

    def _ready(self, same, about, late):
        open_, failed = checks(about)
        if not same:
            if late:
                raise Trouble(f'the pull request is at {about["headRefOid"][:12]}, which the factory did not check')
            return False
        if about['statusCheckRollup'] or not self.ticket.checks.git(f'ls-tree --name-only {self.job.start} .github/workflows/').strip():
            return not open_ and not failed
        if not late and 'merge-without-checks' not in self.record.owner['answers']:
            return False
        # Nobody can say whether checks that do not start would be green.
        word, _ = self.record.ask_owner('merge-without-checks', f'GitHub starts no checks for the pull request of {self.job.ticket}, '
                                        'although the project has some. Should it be merged without them?',
                                        {'yes': 'it is merged', 'no': 'it is not merged'})
        if word == 'no':
            raise Trouble('GitHub starts no checks for the pull request, and without them it is not merged')
        return True

    def _correct(self, name, failed, head):
        """The checks on GitHub fail although the same ones passed here. The orchestrator says what is done about it."""
        t = self.ticket
        told = self.record.once(f'{name}-log', lambda: self._logs(failed))
        times = sum('github' in what for key, what in self.record.state['done'].items() if re.fullmatch(r'after-\d+', key))
        way, words = t.orchestrator.ask(
            name, f'The checks on GitHub fail for {self.job.ticket}, although the project\'s full check passes here:\n\n{told}\n\n'
            'What should be done?', {'again': 'they run once more, for a cause outside the ticket such as a service that did not answer',
                                    'correct': 'the builder corrects the cause and gets your text'},
            owner_only=times > t.c.limits['helps'], free='correct')
        if way == 'again':
            self.record.once(f'{name}-again', lambda: self._again(failed))
        else:
            t.authors.write(name, 'builder', t.prompts.fill('github.md', PROBLEM=f'{told}\n\n{words}'))
        fixed = t.authors.settled(name, 'builder', t.thorough) if way == 'correct' else head
        self.record.state['failed'] = [*self.record.state.get('failed', ()), *failed]
        if fixed == head or t.checks.tests_only(head, fixed):
            return fixed
        return self._read(name, fixed, head, 'The checks on GitHub failed, and this corrects the cause.')

    def _logs(self, failed):
        out = []
        for link, name in failed.items():
            job, log = re.search(r'/job/(\d+)', link), ''
            with suppress(Trouble):  # A check of another service has its log there.
                log = run('gh', 'run', 'view', '--job', job[1], '--log-failed', cwd=self.job.project) if job else ''
            out.append(f'{name} ({link}). The end of its log:\n{log[-4000:] or "not available here"}')
        return '\n\n'.join(out)

    def _again(self, failed):
        for number in sorted({found[1] for link in failed if (found := re.search(r'/actions/runs/(\d+)', link))}):
            run('gh', 'run', 'rerun', number, '--failed', cwd=self.job.project)
        return True
