# ADR-058: Tickets run side by side, and only the same file makes one wait

## Status

Accepted

It adds to [ADR-055](ADR-055-a-small-program-and-a-deputy-of-the-owner-take-a-ticket-to-its-pull-request.md) what happens when a project has several tickets at once.

## Date

2026-12-30

## Context

Every ticket already works in a copy of its own and in a process of its own, so nothing keeps several from running together. Three things go wrong if they simply do:

- Two tickets change the same code in different ways. Each one is right alone, and the second has to be done again after the first is merged.
- Each was checked against a main branch that no longer exists when it is merged.
- A full test suite or a run with planted bugs uses the whole container. Several at once run out of memory or time, and a planted bug whose tests only took too long counts as noticed.

What a ticket will change is not known when it starts. It is known quite well once it has a design.

## Decision

1. **There is no fixed number.** The project's orchestrator starts together all tickets that the owner named, except those that depend on an unfinished one or are likely to change the same files. The first part of that is also checked: `factory start` refuses a ticket whose note names, under its dependencies, one that is not merged and was started here, or is to start with it. A ticket that was only checked with `factory ready` counts as one without a run, like one whose run was given up: it may have been finished before this factory came. The start then says so.
2. **Each design lists the files that the ticket will change,** in a line "Files:" below its table of proofs. The program refuses a design without it, and the reviewers of the design look for files that are missing.
3. **A ticket waits before it builds, if its files overlap.** It claims its files under a lock for the project. It waits for a ticket that has begun to build, and for one that claimed first. Who builds never waits again, so nobody can wait in a circle. Each time the full checks accept a commit, the files that really changed count too.
4. **The wait ends with the other ticket's merge,** or when that is given up, ended by the owner, or its pull request is closed. Then the main branch is joined into the ticket's branch, the architect checks the design against the new code, and the reviewers of the design read it again. The same happens if nobody had to wait, but the main branch has a newer version of one of the files. The time of waiting does not count for the ticket's limit.
5. **At its end each ticket takes in what was merged meanwhile** and repeats its full check and planted bugs. If Git joined everything and the ticket's own change outside the documents is still the same, nobody reads it again. Otherwise the last readers do. If the text of the ticket itself is another one now, the owner is asked whether the run goes on with the new one; then the builder and the last readers read it again. `factory start` does the same for a finished ticket whose pull request is still open.
6. **Heavy checks stand in one line for the whole container:** full checks, all tests, planted bugs, and the reviewers' proofs that need all tests. One runs for every 4 processors and 4 GB that the container may use, and at least one.
7. **Documents never make a ticket wait.** Every ticket adds to the table of proofs, to the index and to files such as a change log (`shared` in `factory.json`), so Git keeps the lines of both sides there. A commit that loses another ticket's section or a link that was there is refused. A decision record whose number was taken meanwhile is refused, and the agent gives it another one. The overview is an exception while there is none: only one ticket designs the whole.

## Alternatives

- **A fixed number of tickets at once.** It is simple and limits the use of the subscriptions. But it holds up tickets that disturb nobody, and lets two run that do.
- **Compare folders or parts of the architecture instead of files.** It would also find two changes that contradict each other in different files. But most tickets of a small project would wait for each other. The full checks on the joined code, and the readers after a conflict, are there for those cases.
- **Never wait, and join at the end.** Nothing is held up. But the second ticket is then built, reviewed and checked on code that is replaced, and joining it is work without a design.
- **Let the orchestrator of the project decide about each wait.** It knows more than file names. But it would have to be there at that moment, and its answer could not be checked.
- **Slots for the agents too.** Models work elsewhere, and their services say themselves when it is too much.

## Consequences

- A ticket that waits stands until the owner merges the other one. The project's orchestrator tells them so.
- The list is only as good as the design. A file that is missing there shows as a conflict at the end, which costs one more round for the ticket that is merged later.
- Two tickets that contradict each other in different files are found only by the full checks, or not at all if no test covers it.
- The builder's commits run the project's full check through its hook, outside of the line. With many tickets these can still run at the same time.
- The agents' own test runs are not in line either. A project's tests must be able to run twice at once in one container: no fixed ports or container names.
- If the program is killed, a heavy check that it had started may go on for a while without a place in the line.
- Each merge makes every finished ticket repeat its checks, so many open pull requests cost time with each one that is merged.
