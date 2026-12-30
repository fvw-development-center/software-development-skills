"""The agents that write: the architect and the builder, until the program accepts their commit."""
import re
import uuid

from .orchestrator import dump


class Authors:
    def __init__(self, record, agents, prompts, checks, orchestrator, limits):
        self.record, self.agents, self.prompts, self.checks = record, agents, prompts, checks
        self.orchestrator, self.limits = orchestrator, limits
        self.tasks = {}  # seat -> the whole of what it was asked for at first

    def write(self, step, seat, task):
        """Work for an author until it is ready. If it stops, somebody has to say how it goes on. Returns all it said."""
        said, turn, text, whole = [], 0, task, self.tasks.setdefault(seat, task)
        while True:
            turn += 1
            key = f'{step}.{turn}'
            self.orchestrator.in_time()
            session = self.record.state.get('writers', {}).get(seat, seat)
            done = self.agents.write(key, seat, session, text)
            said.append(done['said'])
            if done['ready']:
                return '\n'.join(said)
            way, words = self.orchestrator.ask(
                f'{key}-stopped', f'The {seat} stopped before it was ready (exit {done["exit"]}). The end of what it said:\n\n'
                f'{done["said"][-4000:]}\n\nHow should it go on?',
                {'continue': 'it goes on and gets your text', 'restart': 'a new agent takes over and gets your text'},
                owner_only=turn > self.limits['helps'], free='continue')
            if way == 'restart':
                self.record.once(f'{key}-restart', lambda: self.replace(seat))
                now = '' if whole == task else f'\n\nMost of that is done. What is left to do now:\n\n{task}'
                text = (f'{whole}{now}\n\nAn earlier agent started on this and stopped. Look at git status and git log for '
                        f'what it left. {words}')
            else:
                text = f'You stopped before you were ready. {words}\nGo on, and end with READY, or STOPPED: and the reason.'

    def replace(self, seat):
        self.record.state.setdefault('writers', {})[seat] = f'{seat}-{uuid.uuid4().hex[:6]}'
        return True

    def settled(self, step, seat, check):
        """The commit that the program accepts, after corrections if they are needed. check(head, step) says what is
        wrong with a commit."""
        turn = 0
        while True:
            turn += 1
            name = f'{step}-check-{turn}'

            def look():
                head = self.checks.head()
                return {'head': head, 'problem': check(head, name)}
            result = self.record.once(name, look)
            problem = result['problem']
            if not problem:
                return result['head']
            self.record.log(f'{step}: refused', turn=turn, problem=problem[:300])
            if turn > 2:
                problem += '\n\n' + self.orchestrator.ask(
                    f'{step}-refused-{turn}', f'The program has refused the commit of the {seat} {turn} times. The last '
                    f'reason:\n\n{problem[:6000]}\n\nHow should it go on?',
                    {'continue': 'it corrects its commit and gets your text'},
                    owner_only=turn > 2 + self.limits['helps'], free='continue')[1]
            self.write(f'{step}-repair-{turn}', seat, self.prompts.fill('repair.md', PROBLEM=problem))

    def correct(self, step, seat, items, checker, last=False, guidance='', show=lambda: None):
        """The author corrects these findings. An objection goes to the checker, who then reads what show puts there.
        Returns what the author said and the ids that were dropped."""
        given = dump([{name: f.get(name) for name in ('id', 'title', 'rule', 'where', 'why', 'proof', 'reason', 'output')}
                      for f in items])
        said = self.write(f'{step}-fix', seat, self.prompts.fill(
            'fix.md', FINDINGS=given + guidance, LAST=' This is the last round.' if last else ''))
        short = [f['id'].rsplit('-', 1)[-1] for f in items]
        objected = [{**f, 'objection': words} for f, brief in zip(items, short)
                    if (words := objection(said, f['id']) or short.count(brief) == 1 and objection(said, brief))]
        if not objected:
            return said, set()
        show()
        dropped = checker.disputed(step, seat, objected)
        stands = [f for f in objected if f['id'] not in dropped]
        if stands:
            said += '\n' + self.write(
                f'{step}-fix-anyway', seat, 'Your objection was looked at, and these findings stand. Fix them now, commit, '
                'and end with READY.\n\n' + dump([{name: f[name] for name in ('id', 'title', 'reason')} for f in stands]))
        return said, dropped


def objection(said, name):
    found = re.search(rf'^\W*OBJECTION\W+{re.escape(name)}\b\W*(.+(?:\n(?!\W*OBJECTION|READY).+)*)', said, re.M)
    return found[1][:3000] if found else None
