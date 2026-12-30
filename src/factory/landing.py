"""From a finished ticket to the project's main branch (ADR-058, ADR-059).

A finished ticket has a list of things that still came up, one after the other: the main branch moved, or the checks on
GitHub fail. Each is worked off to its end before the next one is looked for, also after a restart."""
from contextlib import suppress
import hashlib
import json
import re
import time

from .checker import final
from .others import fate
from .proofs import kind_of
from .publish import run
from .record import Trouble, alone

GOOD = {'pass', 'skipping', 'success', 'skipped', 'neutral'}  # what GitHub calls a check or a workflow run that is in order
PATIENCE = 600  # seconds in which GitHub has to know about a push, to start the checks, and to run a failed one again
LONG = 3600  # seconds after which a merge that GitHub accepted should have happened
CALM = 120  # seconds for which all has to stay green where no workflow run says whether more checks are to come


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
        told = t.branch.join(name, commit)
        t.reading.show(t.checks.head())  # If the builder does not know how to go on, somebody has to look at them.
        if told:
            t.authors.write(name, 'builder', t.prompts.fill('join.md', TOLD=told))
        joined = t.authors.settled(name, 'builder', t.thorough)
        if not told and t.checks.own_change(joined) == own:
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
        if self._allowed():
            self._work_off(head, self._try)

    def _allowed(self):
        return {'pull_request', 'merge'} <= {*self.record.allowed()}

    def _consent(self, key, question):
        """The owner's word about this merge. Record.allowed takes a no for good."""
        return self.record.ask_owner(f'merge-{key}', question, {
            'yes': 'it is merged', 'no': 'the pull request stays open, and the factory may not merge it any more'})[0] == 'yes'

    def _wanted(self):
        """Whoever allowed the merge did not know yet what a last reader or a proof would say. A yes is for these faults
        and this text of the ticket only. A bug that the tests would miss, or a remark on a document, is no fault of the
        product, so the pull request only lists those. A test counts too if its finding is called the same as one of them."""
        known = {f['id']: f for f in self.record.findings}
        faults = [f'Not met, says the last reader: {name}' for name in self.record.unmet()] + [
            f'Shown by a test, and put off: {f["title"]} ({str(f.get("reason"))[:300]})' for f in known.values()
            if f.get('holds') and kind_of(f) == 'test' and final(f, known) == 'later']
        told, exactly = '\n- '.join(faults), json.dumps([
            faults, [f['id'] for f in self.record.put_off()], self.ticket.checks.wording(self.job.start).split()])
        return not faults or self._consent(
            f'with-faults-{hashlib.sha256(exactly.encode()).hexdigest()[:12]}', f'{self.job.ticket} may be merged, but it has faults '
            f'that you should know first:\n- {told}\nShould it be merged as it is?')

    def _try(self, head, pause=30):
        """Merges it as soon as that is right. Returns what has to be done first, or None if there is nothing more to do."""
        state, began, silent, green, told = self.record.state, time.monotonic(), None, None, False
        if f'pull-request-{head}' not in state['done']:
            self.ticket.publish(head)
        state['waits'] = ['the checks on GitHub']
        self.record.save()
        self.ticket.panes.stands(self.record.stands()[0])
        try:
            while True:
                with alone(self.record.folder.parent):  # Two tickets that merge at once would not know of each other.
                    now = time.monotonic()
                    try:
                        became = fate(self.record.folder, self.job.project)
                        moved, about = became == 'open' and self._moved(), became == 'open' and self._view(head)
                        silent = None
                    except Trouble:  # GitHub may answer again in a while.
                        silent, green = silent or now, None
                        if now - silent > PATIENCE:
                            raise
                    else:
                        if became != 'open' or not self._allowed() or not self._wanted():
                            self.record.log({'merged': 'MERGED', 'gone': 'the pull request was closed'}.get(
                                became, 'merging is not allowed any more'), link=state['link'])
                            return None
                        if moved:
                            return moved
                        late = now - began > PATIENCE
                        if about['failed'] and not about['open'] and (late or about['failed'].keys() - self._seen(head)):
                            return {'github': about['failed']}
                        green = (green or now) if self._green(head, about, late) else None
                        if about['open'] and now - began > LONG and not told:
                            told = True
                            self.record.log('GitHub is still busy with these checks', checks=about['open'])
                        commit, when = state.get('asked') or (None, 0)
                        if commit == head:  # Where GitHub merges one after the other, this takes a while.
                            if time.time() - when > LONG:
                                state['asked'] = None
                                raise Trouble('GitHub took the request to merge an hour ago, but the pull request is still open')
                        elif green is not None and now - green >= (pause if about['runs'] else CALM):
                            run('gh', 'pr', 'merge', state['link'], f'--{self.job.settings.merge}', '--match-head-commit', head,
                                cwd=self.job.project)
                            state['asked'] = [head, time.time()]
                            self.record.save()
                            continue
                time.sleep(pause)
                self.record.rest(time.monotonic() - now)
        finally:
            state['waits'] = []
            self.record.save()

    def _seen(self, head):
        """The failures of this commit about which something was done already. They stay in sight until they run again."""
        return {link for commit, link in self.record.state.get('failed', ()) if commit == head}

    def _view(self, head):
        """What GitHub shows for the pull request: the checks and workflow runs that have not ended, and those that failed, by
        their link. All have to end, and of one that ran several times only the newest result counts."""
        def ask(*command):
            return json.loads(run('gh', *command, cwd=self.job.project))
        link = self.record.state['link']
        about = ask('pr', 'view', link, '--json', 'headRefOid,baseRefName,statusCheckRollup')
        every, runs, open_, failed = [], {}, [], {}
        if about['headRefOid'] == head:
            for one in ask('pr', 'checks', link, '--json', 'name,bucket,link') if about['statusCheckRollup'] else ():
                if one['bucket'] == 'pending':
                    open_.append(one['name'])
                elif one['bucket'] not in GOOD:
                    failed[one['link'] or one['name']] = one['name']
            if self._workflows():
                every = ask('run', 'list', '--commit', head, '--limit', '1000', '--json',
                            'workflowDatabaseId,event,workflowName,status,conclusion,url')
        for one in every:  # The newest comes first.
            runs.setdefault((one['workflowDatabaseId'], one['event']), one)
            if one['status'] != 'completed':
                open_.append(one['workflowName'])
        for one in runs.values():
            if one['status'] == 'completed' and one['conclusion'] not in GOOD and not any(
                    link.startswith(f'{one["url"]}/') for link in failed):
                failed[one['url']] = one['workflowName']  # Such as one that could not start.
        return {'head': about['headRefOid'], 'base': about['baseRefName'], 'runs': len(runs), 'open': open_, 'failed': failed}

    def _workflows(self):
        return bool(self.ticket.checks.git(f'ls-tree --name-only {self.job.start} .github/workflows/').strip())

    def _green(self, head, about, late):
        """Whether nothing on GitHub speaks against the merge at this moment."""
        if about['base'] != self.job.settings.base:
            raise Trouble(f'the pull request goes into {about["base"]}, and it was checked for {self.job.settings.base}')
        if about['head'] != head:
            if late:
                raise Trouble(f'the pull request is at {about["head"][:12]}, which the factory did not check')
            return False  # GitHub needs a moment after a push.
        if about['open'] or about['failed']:
            return False
        if about['runs'] or not self._workflows():
            return True
        # Nobody can say whether checks that do not start would be green.
        key = f'without-checks-{head[:12]}'
        return (late or f'merge-{key}' in self.record.owner['answers']) and self._consent(
            key, f'GitHub starts no workflow for the pull request of {self.job.ticket}, although the project has some. Should it be '
            'merged without them?')

    def _correct(self, name, failed, head):
        """The checks on GitHub fail although the same ones passed here. The orchestrator says what is done about it."""
        t = self.ticket
        told = self.record.once(f'{name}-log', lambda: self._logs(failed) + (
            '\n\nThis was decided about before, and nothing has run again since.' if failed.keys() <= self._seen(head) else ''))
        t.reading.show(head)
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
        self.record.state['failed'] = [*self.record.state.get('failed', ()), *([head, link] for link in failed)]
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
            try:
                run('gh', 'run', 'rerun', number, '--failed', cwd=self.job.project)
            except Trouble as why:  # Then the same failure comes up again in a while.
                self.record.log('GitHub does not run it again', why=str(why))
        return True
