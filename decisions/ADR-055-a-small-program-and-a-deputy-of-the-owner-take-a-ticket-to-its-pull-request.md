# ADR-055: A small program and a deputy of the owner take a ticket to its pull request

## Status

Accepted

It replaces the ticket delivery of the first factory (`src/bin/factorylib`, its extension and its orchestrator skills). Until the new one has passed its trial on a real ticket, both are here, and only the first one is installed. The last version with the first factory alone has the tag `first-factory`.

## Date

2026-12-30

## Context

The first factory lets agents run the workflow: a ticket orchestrator dispatches workers, records rounds and closes gates through a CLI that checks every record. The CLI grew to 33,000 lines to keep agents from breaking the workflow, and agents spend much of their time satisfying it.

The same two tickets of a real service were built with the first factory, with a list of steps followed by hand, and with a program that runs the steps and starts agents only to write, review and judge:

| | Minutes | Tokens written | Planted bugs noticed |
|---|---|---|---|
| First ticket, first factory | 353 | 841,573 | 60% |
| First ticket, by hand | 72 | 104,544 | 81% |
| First ticket, program | 114 | 191,223 | 88% |
| Second ticket, by hand | 102 | 106,863 | 74% |
| Second ticket, program | 162 | 259,042 | 84% |

The second ticket was never built with the first factory. New readers then looked for faults in all of them: the program's results were about as good as the others and not free of faults. By hand is fastest, but its second ticket missed the 80% that the project asks for, and nothing refused it.

## Options

**Who moves the ticket**

- **A: An agent, held by checks,** as in the first factory. It can handle what nobody foresaw, but each check needs records, recovery and rules for the agent.
- **B: A program.** It cannot skip a step or argue about one, and a restart goes on from the last finished step. What it does not foresee has to go to somebody.
- **C: Nobody:** one agent gets the ticket and a list. It is cheapest, and the quality depends on what that agent leaves out.

**Who answers what the program may not decide**

- **D: The owner.** The work waits for them, often for something they would leave to others.
- **E: An agent that sees one question at a time.** It lacks what happened before.
- **F: One agent that follows the whole ticket** and knows what the owner wants and keeps for themselves.

**Who has the last word on a finding**

- **G: The reviewer who made it.** One delivery had 24 rounds that way.
- **H: A checker who neither wrote nor reviewed,** as in [ADR-051](ADR-051-a-checker-decides-what-blocks-a-review.md).
- **I: The checker, and one look by the agent of option F** at what stays as it is.

## Decision

**B, F and I.** `src/factory/` takes one ticket through these steps, and `prompts/` says what each agent is told:

1. **Design.** An architect writes documents only: decision records, interfaces, and a table with a proof for each acceptance scenario. Two reviewers from different model families read them.
2. **Build.** One builder writes tests, code and documentation. The program runs the project's full check on a clean copy, sees that no new test file passes on the old code, and plants small bugs in the changed files. The fast tests must notice at least 80% of them, on every ticket.
3. **Code review** by the same two families, and by a reader who only compares with what worked before.
4. **Second look.** The orchestrator sees what the checker put off, and everything that works differently than before, also where the design asks for it. It may have some of it corrected after all, once. The reader who compares with the old behaviour then says again what is different, as after every correction of the product. In a trial a fault that somebody would meet had been put off, and a loss that the design asked for reached nobody.
5. **Last reader,** who has seen nothing yet, answers for every scenario.
6. **End.** The checks run again if the ticket changed since, the orchestrator writes a report, and the program opens the pull request if the owner allowed it.

A finding needs a proof that a program can run or check. The checker decides: correct now, later, wrong, or the same as another one. After a correction the program runs the proof again, and what it still sees stays open until the checker finds that the proof expected too much. **How likely a problem is counts as much as how wrong it is.** What will hardly ever happen is written down, listed in the pull request, and the work goes on.

**What holds the agents** is not a record they fill in:

- The program refuses a commit that changes a guard, the settings, a scenario of the ticket or the history.
- A ticket works in a copy without a remote. The project's code and the agents that write can run as a user who opens neither the records of the run nor the logins. The others only read.
- The orchestrator only chooses among the ways the program offers. It cannot deliver a serious fault, publish, or give itself more time twice.
- The settings (`factory.json`) are read from the commit the ticket starts from, and a run keeps them. A ticket whose note has a status starts only when that is Ready or In Progress.

**The code is small on purpose.** It is one package, in which each module owns one concern, and it is not split into the contexts of [ADR-001](ADR-001-incremental-domain-model.md). A rule belongs in the program only if it can be checked without judgment.

## Consequences

- Positive: about a third of the first factory's time and a quarter of its tokens on the one ticket both have built.
- Positive: the whole delivery can be read in an hour, and its tests play complete tickets in seconds.
- Negative: it was tried on two tickets of one TypeScript project. Another language needs its own tool to plant bugs, with a report in the common JSON format.
- Negative: the orchestrator has decided only in trials with made-up questions.
- Negative: the checker can put off something that matters. The second look, the report and the pull request make that visible; they do not prevent it.
- Negative: the separate user stops mistakes, not an attack: tests that need Docker give that user the rights of Docker.
- Negative: until the first factory is removed, this repository holds two.
