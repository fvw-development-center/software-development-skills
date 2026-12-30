"""The orchestrator: one agent that follows the whole ticket in one conversation and decides for the owner.

The program asks it where it may not decide by itself. It only reads, so what it may do is what the program lets its
answer do: choose one of the given ways, with a text for the agent, or pass the question to the owner. Every decision
is kept."""
import json

from .agents import ORCHESTRATOR
from .record import now


def dump(value):
    return json.dumps(value, indent=1, ensure_ascii=False)


class Orchestrator:
    def __init__(self, record, agents, prompts, job):
        self.record, self.agents, self.prompts, self.job = record, agents, prompts, job
        self.limits = job.settings.limits

    # Decisions the program may not take.

    def ask(self, key, question, choices, owner_only=False, only_owner=(), free=None):
        """choices: word -> what it means; only_owner: words the orchestrator may not use; free: the word that any other
        answer of the owner stands for. Returns the word and the text for the agent."""
        def may():
            return not owner_only and len(self.record.state.get('decided', [])) < self.limits['decisions']
        if key not in self.record.owner['answers'] and self.record.once(f'{key}-may-decide', may):
            told = self._decide(key, question, {word: means for word, means in choices.items() if word not in only_owner})
            if told['decision'] != 'ask_owner':
                self.record.once(f'{key}-decided', lambda: self.keep(key, question, told))
                return told['decision'], f'The orchestrator decided this for the owner of the project: {told["text"]}'
            question = f'{told["text"]}\nThe orchestrator recommends: {told["recommendation"]}'
        word, said = self.record.ask_owner(key, question, choices, free)
        return word, f'The owner of the project says: {said}'

    def _decide(self, key, question, ways):
        form = {'decision': ' | '.join((*ways, 'ask_owner')), 'text': 'what the agent is told, or the question for the owner',
                'reason': 'why, in one or two sentences', 'costs': 'what this gives up',
                'recommendation': 'only with ask_owner'}

        def wrong(answer):
            if answer.get('decision') not in (*ways, 'ask_owner'):
                return f'"decision" must be one of {[*ways, "ask_owner"]}.'
            needed = ('text', 'recommendation') if answer['decision'] == 'ask_owner' else ('text', 'reason', 'costs')
            empty = [name for name in needed if not str(answer.get(name) or '').strip()]
            return f'These must not be empty: {empty}.' if empty else None
        listed = '\n'.join(f'- {word}: {means}' for word, means in ways.items())
        return self.consult(f'{key}-orchestrator', f'{question}\n\nWhat you can decide:\n{listed}\n'
                            '- ask_owner: the ticket waits until the owner answers', form, wrong)

    def keep(self, key, question, told):
        line = {'at': now(), 'key': key, 'question': question[-1500:],
                **{name: str(told[name]) for name in ('decision', 'text', 'reason', 'costs')}}
        self.record.state.setdefault('decided', []).append(line)
        self.record.log('the orchestrator decided for the owner',
                        **{name: line[name] for name in ('key', 'decision', 'reason', 'costs')})
        return True

    def in_time(self):
        if 'finished' in self.record.state['done']:
            return
        used, limit = self.record.minutes(), self.limits['ticket_minutes']
        rounds = int(used // limit)
        if rounds:
            self.ask(f'time-{rounds}', f'{self.job.ticket} has used {round(used)} minutes, which is its limit. Should it go '
                     f'on for another {limit}?', {'yes': 'it goes on'}, owner_only=rounds > 1)

    # What it may still change before the last reader starts.

    def second_look(self):
        """The findings and changed behaviour that it wants corrected after all, each with its reason."""
        # What the owner themselves decided stays decided.
        put_off = {f['id']: f for f in self.record.put_off() if f.get('settled_by') != 'owner'}
        changes = {c['id']: c for c in self.record.changes()}
        if not put_off and not changes:
            return []

        def wrong(answer):
            given = answer.get('correct')
            if not isinstance(given, list) or not all(isinstance(g, dict) and isinstance(g.get('reason'), str) for g in given):
                return 'It must hold a list "correct"; each entry has an "id" and a "reason". The list may be empty.'
            unknown = [g.get('id') for g in given if g.get('id') not in {**put_off, **changes}]
            return f'"correct" may only hold ids from the two lists, not {unknown}.' if unknown else None
        shown = [{name: f.get(name) for name in ('id', 'title', 'where', 'why', 'when', 'blocks', 'holds', 'reason')}
                 for f in put_off.values()]
        told = self.consult('second-look', self.prompts.fill('second-look.md') + f'\n\nPut off by the checker:\n{dump(shown)}'
                            f'\n\nWorks differently than before:\n{dump(list(changes.values()))}',
                            {'correct': [{'id': '...', 'reason': 'what goes wrong for whom, and what the builder should reach'}]},
                            wrong)
        return [self._wanted(g, put_off.get(g['id']), changes.get(g['id'])) for g in told['correct']]

    def _wanted(self, given, finding, change):
        item = finding or {'id': change['id'], 'title': change['what'], 'rule': change.get('before'),
                           'where': change.get('asked_by') or 'not said', 'why': change.get('now'), 'holds': False}
        return {**item, 'decision': 'fix_now', 'reason': given['reason'], 'settled_by': ORCHESTRATOR}

    # Its conversation.

    def consult(self, step, event, form, wrong):
        """One message: who it is the first time, and each time what happened since the last one."""
        def text():
            state = self.record.state
            first, seen, heard = not state.get('met'), state.get('seen', 0), state.get('heard', 0)
            lines, said = self.record.lines(), self.record.said()
            state.update(met=True, seen=len(lines), heard=len(said))
            return self.message(first, lines[seen:], said[heard:], event, form)
        return self.agents.ask(step, ORCHESTRATOR, ORCHESTRATOR, self.record.once(f'{step}-text', text), wrong)

    def message(self, first, lines, said, event, form=None):
        parts = [self.prompts.fill('orchestrator.md')] if first else []
        parts.append('What happened since you last heard from the program:\n' + (news(lines) or 'nothing yet'))
        if said:
            parts.append('What the owner told you since then. It counts more than what they want in general:\n'
                         + '\n'.join(f'- {s["at"]}: {s["text"]}' for s in said))
        parts.append(event)
        if form:
            parts.append('Answer with one JSON object and nothing else:\n' + dump(form))
        return '\n\n'.join(parts)

    def report(self):
        """At the end it tells the owner what came out, and which of the points that were put off deserve a look."""
        later = [{name: f.get(name) for name in ('id', 'title', 'where', 'when', 'blocks', 'holds', 'reason')}
                 for f in self.record.put_off()]
        ids = {f['id'] for f in later}

        def wrong(answer):
            if not isinstance(answer.get('report'), str) or not answer['report'].strip():
                return '"report" must be a text.'
            unknown = [i for i in answer.get('look_at') or [] if i not in ids]
            return f'"look_at" may only hold ids from the list, not {unknown}.' if unknown else None
        told = self.consult(self.record.state.get('report', 'report'), f'{self.prompts.fill("report.md")}\n\nPut off:\n{dump(later)}\n\nWorks differently '
                            f'than before:\n{dump(self.record.changes())}\n\nScenarios that the last reader does not see '
                            f'met:\n{dump(self.record.unmet())}\n\nWhat you decided for the owner:\n'
                            f'{dump(self.record.state.get("decided", []))}', {'report': '...', 'look_at': ['ids']}, wrong)
        titles = ''.join(f'\n- {f["title"]} ({f["where"]})' for f in later if f['id'] in (told.get('look_at') or []))
        unmet = ''.join(f'\n- {name}' for name in self.record.unmet())
        (self.record.folder / 'report.md').write_text(
            (f'Not met, says the last reader:{unmet}\n\n' if unmet else '') + told['report'].strip() + (f'\n\nPut off, but worth a look:{titles}' if titles else '') + '\n')

    def talk(self, text, owner=True):
        """The owner talks to it, or the orchestrator of the project asks it something; also while the run goes on. It answers
        from a copy of its conversation, so the run is not disturbed. Only what the owner said reaches its next decision."""
        state, said = self.record.state, self.record.said()
        if owner:
            self.record.hear(text)
        waiting = state.get('waiting') if owner else None
        event = self.prompts.fill('talk.md' if owner else 'ask.md', SAID=text)
        if waiting:
            event += (f'\n\nThe ticket waits for their answer to this: {waiting["question"]}\nThey answer it with: '
                      f'factory answer {self.job.ticket} "..."\n{self.record.ways()}')
        return self.agents.aside(ORCHESTRATOR, ORCHESTRATOR, self.message(
            not state.get('met'), self.record.lines()[state.get('seen', 0):], said[state.get('heard', 0):], event))


def news(lines, most=5000):
    """The log in short. The start of an agent says nothing that its end does not."""
    out = []
    for line in lines:
        if line['step'].endswith(' starts'):
            continue
        more = {k: v for k, v in line.items() if k not in ('at', 'minute', 'step', 'model', 'exit', 'tokens_written')}
        told = f' {json.dumps(more, ensure_ascii=False)[:300]}' if more else ''
        out.append(f'- minute {line["minute"]}: {line["step"]}{told}')
    text = '\n'.join(out)
    return text if len(text) <= most else '(earlier lines are in log.jsonl)\n' + text[-most:].split('\n', 1)[-1]
