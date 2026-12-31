"""One ticket from start to pull request: design, review, build, checks, review, last reader, final check.

The program moves the ticket and runs every check. Agents write, review and judge. Where the program may not decide, it
asks the orchestrator, which follows the whole ticket and decides for the owner."""
import os
from pathlib import Path
import re
import shutil

from .agents import ORCHESTRATOR, Agents
from .authors import Authors
from .branch import Branch
from .checker import Checker
from .checks import Checks
from .landing import Landing
from .line import Line
from .orchestrator import Orchestrator
from .others import Others, fate
from .panes import Panes
from .place import Place
from .proofs import Proofs
from .prompts import Prompts
from .publish import issue, pull_request, summary
from .reading import Reading
from .record import GOING, Record, Trouble
from .review import CHANGED, Review, compared, listed
from .telemetry import Telemetry

SCOPES = {
    'epic': 'The epic has no architecture documents yet. Write the overview for the whole epic in {{OVERVIEW}}: its parts, '
            'what each is responsible for, how they talk to each other, and what is deliberately left out. Then design this '
            'ticket in full. For the other tickets of the epic say only what they must be able to rely on.',
    'ticket': 'The architecture documents of the epic are there. Design only what this ticket adds or changes, and correct '
              'any page that it makes wrong.'}


class Ticket:
    def __init__(self, job, folder, home):
        self.job, self.c = job, job.settings
        self.record = record = Record(folder)
        self.panes = Panes(job.ticket, record.log)
        self.telemetry = Telemetry(home.state.parent, {'ticket': job.ticket, 'project': Path(job.project).name})
        self.raw = folder / 'tmp'
        self.place, own = Place(self.raw, home.writer, Line(home.state.parent / 'line', record)), Place(self.raw)
        self.checks = Checks(record, self.place, job)
        self.branch = Branch(record, self.place, job, self.checks)
        self.others = Others(home, job, record, self.panes.stands)
        self.prompts = Prompts(job, folder)
        self.reading = Reading(self.raw / 'reading', self.place, self.checks, job)
        self.agents = Agents(record, job, self.place, own, self.reading.folder, self.panes, self.telemetry)
        self.orchestrator = Orchestrator(record, self.agents, self.prompts, job)
        proofs = Proofs(record, self.place, job, self.checks)
        self.checker = Checker(record, self.agents, self.prompts, proofs, self.orchestrator, job)
        self.authors = Authors(record, self.agents, self.prompts, self.checks, self.orchestrator, self.c.limits)
        self.review = Review(record, self.agents, self.prompts, self.checks, proofs, self.checker, self.authors,
                             self.orchestrator, self.reading, self.c)
        self.landing = Landing(self)

    def ready(self):
        """Everything a run needs, checked without a model: a copy for the ticket whose full check passes."""
        if self.c.seats[ORCHESTRATOR]['harness'] != 'claude':
            raise Trouble('the orchestrator needs the harness claude')
        self.branch.make()
        if self.checks.head() != self.job.start or self.checks.git('status --porcelain').strip():
            raise Trouble('the copy is not at the starting commit with a clean working tree')
        if not self.checks.scenarios():
            raise Trouble(f'{self.job.file} has no acceptance scenario')
        done = self.place.run(self.c.commands['full'], self.checks.copy('full', self.job.start), minutes=45, name='baseline',
                              heavy=True)
        if done.code:
            raise Trouble(f"the project's full check fails before any change; see {self.raw}/baseline.log")
        fault = self.checks.tools()
        if fault:
            raise Trouble(fault)
        # Only now the run keeps its start and its settings: until here a mistake in them can be corrected.
        self.job.save(self.record.folder / 'job.json')
        self.record.log('ready', start=self.job.start, scenarios=len(self.checks.scenarios()))
        return True

    def run(self):
        """The whole ticket. A finished one publishes what the owner allowed since."""
        state = self.record.state
        self.record.over()
        state.update(ended=False, waits=[])
        self.record.save()  # From here on the ticket counts as started, also if it is cut off and stopped.
        (self.record.folder / GOING).write_text(str(os.getpid()))
        self.panes.begin(self.record.folder / 'progress.txt')
        if not state.get('traced'):
            self.telemetry.head(state['run'], self.job.ticket, self.job.title)
            state['traced'] = True
        self.work()
        state['ended'] = True

    def stop(self):
        """The owner does not want it to go on now. What its agents did since the last finished step is lost."""
        self.agents.live.close()
        self.place.end_all()
        self.record.log('STOPPED, it can go on later')
        self.end()
        self.place.end_all()  # Whatever started in between.

    def end(self):
        """This program is done with it, for now or for good."""
        self.agents.live.close()
        self.telemetry.close()
        if self.record.since:
            self.record.missing(self.telemetry.lost)
            (self.record.folder / GOING).unlink(missing_ok=True)
        self.record.end()
        self.panes.end(self.record.stands()[0])

    def work(self):
        """A finished ticket does not go through its steps again, only through what came up since."""
        state = self.record.state
        if not state.get('head'):
            state['head'] = self.build()
            self.record.save()
        else:
            self.reading.show(self.checks.head())  # Whoever is asked something from here on may look at the files.
        head = self.landing.on_top(state['head'])
        self.record.once('finished', lambda: self.record.log('FINISHED', head=head) or head)
        self.orchestrator.report()
        self.publish(head)
        self.landing.merge(head)
        self.orchestrator.report()  # Another one, if somebody had to read the ticket again.
        shutil.rmtree(self.reading.folder, ignore_errors=True)

    def quick(self, head, step):
        return self.checks.build(head, step, thorough=False) if head != self.record.state['designed'] else NOTHING

    def thorough(self, head, step):
        """With the full check and the planted bugs: once on the build, once on the finished ticket, once on each main branch that
        it takes in, and never twice on one commit."""
        state = self.record.state
        # On a newer main branch the same commit is not accepted: that has to be joined, also if an agent left it undone.
        if [head, self.job.start] == state.get('accepted'):
            return None
        problem = self.checks.build(head, step) if head != state['designed'] else NOTHING
        if not problem:
            state['accepted'] = [head, self.job.start]
            self.others.hold(self.checks.code(head))
        return problem

    def build(self):
        """From the ticket to the commit that every reader and every check accepts."""
        state, once, start, readers = self.record.state, self.record.once, self.job.start, self.c.readers
        once('ready', self.ready)
        self.reading.show(start)
        designed = self.clear(self.design())

        state['designed'] = designed
        self.authors.write('build', 'builder', self.prompts.fill('build.md'))
        head = self.authors.settled('build', 'builder', self.thorough)
        facts = once('code-review-facts', lambda: self.checks.facts(head, 'code-review', designed))
        first = {**{who: self.prompts.fill('code-review.md', FACTS=facts) for who in readers['code']},
                 **{who: self.prompts.fill('before.md', FACTS=facts) for who in readers['before']}}
        head = self.review.rounds('code-review', 'code', {**readers['code'], **readers['before']}, first, 'builder', self.quick, head,
                                  also=self.lists())
        head, latest = self.second_look(head, self.quick)
        facts = once('last-reader-facts', lambda: self.checks.facts(head, 'last-reader', designed))
        text = '\n\n'.join([self.prompts.fill('code-review.md', FACTS=facts), self.prompts.fill('last-reader.md'), *latest])
        head = self.review.rounds('last-reader', 'code', self.last_readers(), {who: text for who in readers['last']},
                                  'builder', self.quick, head, families=self.know_it('code-review'), also=self.lists(last=True))
        return self.finish(head)

    def design(self):
        """The reviewed design. The first ticket of an epic designs the whole of it."""
        self.authors.write('design', 'architect', self.prompts.fill('architect.md', SCOPE=SCOPES['epic' if self.whole_epic() else 'ticket']))
        head = self.authors.settled('design', 'architect', self.designs)
        readers = self.c.readers['design']
        return self.review.rounds('design-review', 'design', readers, {who: self.prompts.fill('design-review.md') for who in readers},
                                  'architect', self.designs, head)

    def whole_epic(self):
        return self.checks.show(self.job.start, self.c.overview) is None

    def designs(self, head, step):
        return self.checks.design(head, self.whole_epic())

    def clear(self, head):
        """The design once nobody else changes its files. If the main branch has another version of one of them by then, the
        design is checked against that, and only then something is built on it."""
        turn, once = 0, self.record.once
        while True:
            turn += 1
            name = f'clear-{turn}'
            waited = once(f'{name}-waited', lambda: self.others.wait(self.checks.planned(head)))
            commit = once(f'{name}-main', lambda: self.branch.newer(None if waited else self.checks.planned(head)))
            if not commit:
                return head
            told = self.branch.join(name, commit)
            self.reading.show(self.checks.head())
            text = self.prompts.fill('design-again.md', WHO=', '.join(waited) or 'another ticket', TOLD=told)
            self.authors.write(name, 'architect', text)
            before, head = head, self.authors.settled(name, 'architect', self.designs)
            readers = self.c.readers['design']
            head = self.review.rounds(f'{name}-review', 'design', readers, {}, 'architect', self.designs, head, since=before,
                                      families=dict.fromkeys(readers, 'design-review'), said=self.moved('design'))

    def second_look(self, head, check):
        """The orchestrator may still have something corrected that the checker put off, or that works differently now.
        Returns the commit, and what the last reader is told about it."""
        self.reading.show(head)
        chosen = self.record.once('second-look-chosen', self.orchestrator.second_look)
        if not chosen:
            return head, []
        for item in chosen:
            self.record.finding(item)
        self.record.log('second look: corrected after all', findings=[item['title'] for item in chosen])
        before = head
        said, dropped, head, still, unsure = self.review.corrected('second-look', 'code', 'builder', chosen, check, head)

        def listed_as(*without):
            return '\n'.join(f'- {item["title"]} ({item["where"]}): {item["reason"]}'
                             + (' Its proof does not run any more, so look closely.' if item['id'] in unsure else '')
                             for item in chosen if item['id'] not in without)
        if still or not self.checks.tests_only(before, head):  # Whoever knows the old behaviour says what is different now.
            readers = self.c.readers['before']
            head = self.review.rounds('second-look', 'code', readers, {}, 'builder', check, head, since=before,
                                      families=self.know_it('code-review'), also=self.lists(), still=still,
                                      said=f'These had to be corrected after all:\n{listed_as(*dropped)}\n\n{said}')
        lines = listed_as(*(f['id'] for f in self.record.findings if f.get('decision') != 'fix_now'))
        return head, [self.prompts.fill('latest.md', LATEST=lines)] if lines else []

    def last_readers(self):
        """The last reader, and after a correction also whoever compares with the old behaviour."""
        return {**self.c.readers['last'], **self.c.readers['before']}

    def know_it(self, family):
        """Readers whose conversation goes on."""
        return dict.fromkeys(self.c.readers['before'], family)

    @staticmethod
    def moved(what):
        return MOVED.format(what=what)

    def know_all(self):
        """The same for all of the last readers."""
        return {**dict.fromkeys(self.c.readers['last'], 'last-reader'), **self.know_it('code-review')}

    def lists(self, last=False):
        """What a reader has to list, and what it is asked for again after corrections."""
        scenarios = (self.answered, 'Give the list "scenarios" again in full too, as it is now.')
        return {**dict.fromkeys(self.c.readers['before'], (compared, CHANGED)),
                **(dict.fromkeys(self.c.readers['last'], scenarios) if last else {})}

    def answered(self, answer):
        """The last reader has to answer for every scenario of the ticket."""
        def plain(text):
            return re.sub(r'\s+', ' ', str(text)).strip().lower()
        given = answer.get('scenarios') or []
        if not isinstance(given, list) or not all(isinstance(s, dict) for s in given):
            return 'It must hold a list "scenarios", each an object with "scenario" and "met".'
        given = {plain(s.get('scenario')): s for s in given}
        missing = [name for name in self.checks.scenarios() if plain(name) not in given]
        if missing:
            return f'"scenarios" must hold every acceptance scenario of the ticket with its exact title. Missing: {missing}.'
        fresh = {name for name, s in given.items() if s.get('met') is not True} - {plain(name) for name in self.record.unmet()}
        if fresh and not answer.get('findings'):
            return f'A scenario that is not met needs a finding that says what is wrong: {sorted(fresh)}.'
        return listed(answer)

    def finish(self, head, name='final'):
        """The full check and the planted bugs on the finished ticket. A correction that changes the product is read once
        more."""
        turn = 0
        while True:
            turn += 1
            before, head = head, self.authors.settled(f'{name}-{turn}', 'builder', self.thorough)
            if head == before or self.checks.tests_only(before, head):
                return head
            read = self.review.rounds(f'{name}-recheck-{turn}', 'code', self.last_readers(), {}, 'builder', self.quick, head,
                                      since=before, families=self.know_all(), also=self.lists(last=True))
            if read == head:
                return head
            head = read

    def publish(self, head):
        """What the owner allows is looked up each time, because they can take it back meanwhile."""
        state, allowed, once, later = self.record.state, self.record.allowed, self.record.once, self.record.put_off()
        became, said = fate(self.record.folder, self.job.project) if state.get('link') else 'open', 'READY, NOT PUBLISHED'
        if became != 'open':  # Somebody merged or closed it, so nothing is added to it and no other one is opened.
            said = f'NOT PUBLISHED AGAIN, the pull request was {"merged" if became == "merged" else "closed"}'
        elif 'pull_request' in allowed():
            state['link'] = once(f'pull-request-{head}', lambda: pull_request(self.place, self.job, head, summary(self.job, self.record)))
            self.record.save()  # Other tickets read it there.
            said = 'PUBLISHED'
        for f in later:
            if 'issues' in allowed():
                made = once(f'issue-{f["id"]}', lambda: issue(self.job, f, state.get('link'), state['run']))
                self.record.finding({'id': f['id'], 'issue': made})
        self.record.log(said, head=head, link=state.get('link'),
                        issues_not_filed=sum(f'issue-{f["id"]}' not in state['done'] for f in later))
        self.place.run(f'rm -rf {self.job.work}/tmp', '/')

    def status(self):
        state, lines, kinds = self.record.state, self.record.lines(), {}
        for f in self.record.findings:
            kinds[f.get('decision')] = kinds.get(f.get('decision'), 0) + 1
        return {'ticket': self.job.ticket, 'minutes': round(state['minutes']), 'steps_done': len(state['done']),
                'decided_for_the_owner': len(state.get('decided', [])), 'waiting': state.get('waiting'),
                'waits_for': state.get('waits', []), 'findings': kinds,
                'planted_bugs_noticed': state.get('score'), 'tokens': self.record.tokens(),
                'allowed': self.record.allowed(), 'missing_in_langfuse': state.get('missing', 0), 'last': lines[-1] if lines else None}


NOTHING = 'Nothing is committed since the design.'
MOVED = ('Other tickets were merged meanwhile, and their change was taken in. FIX.patch shows it together with what is different in '
         'the {what} of this ticket since you last read it. Judge only this ticket, by its text as it is now: whether it still holds with the new code.')
