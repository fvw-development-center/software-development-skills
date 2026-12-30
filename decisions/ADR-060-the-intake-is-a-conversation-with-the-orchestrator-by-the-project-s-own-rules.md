# ADR-060: The intake is a conversation with the orchestrator, by the project's own rules

## Status

Accepted

It adds to [ADR-057](ADR-057-herdr-shows-the-work-and-a-relay-sends-it-to-langfuse.md). For the new factory it replaces the skill `socratic-requirements-intake`, which calls the program of the first factory.

## Date

2026-12-30

## Context

The first factory had an intake: an agent asks one question at a time, writes down what it understood, has exactly that text confirmed, and only then makes tickets. Its skill numbers and checks the notes with commands, and the confirmation goes through a form that ties it to the text. The orchestrator of the new factory wrote tickets with the owner, but without a note of what they wanted and without a confirmation. Projects keep their own rules and templates for intakes in their repository.

## Decision

1. **The orchestrator of the project does the intake.** Its instructions hold the steps: read, ask, write the note, have it confirmed, cut it into tickets, number, hand over.
2. **The project's own rules and templates come first.** The factory brings no form of its own, only the points that a note needs where a project has none.
3. **Only a yes to the text itself confirms it.** The question, the owner's words and the date stay in the note. The orchestrator commits and pushes only after the owner agreed to it in the conversation, so nothing gets to GitHub that they did not see. In a container Claude Code does not ask a second time ([ADR-057](ADR-057-herdr-shows-the-work-and-a-relay-sends-it-to-langfuse.md)).
4. **No program checks the notes or gives the numbers.** `factory ready` checks what a run needs of a ticket.

## Alternatives

- **Commands for numbers, checks and the confirmation, as before.** They refuse a wrong number or a changed text for certain. But they tie the factory to the notes of one kind of project, and one owner with one orchestrator seldom gives a number twice.
- **Ship the old skill unchanged.** Most of it is good, but a third of it calls commands that the new factory does not have.
- **No intake, only tickets.** It is shorter. But then nothing says what the owner wanted when a ticket and their wish come apart.

## Consequences

- An orchestrator can take a wrong number or forget a step, and only the owner or a later reader notices.
- A change to a confirmed note is not noticed by a program. Git shows it.
- Two people who do intakes at the same time in different clones can give the same number.
