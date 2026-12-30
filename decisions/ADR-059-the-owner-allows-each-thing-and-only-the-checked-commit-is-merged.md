# ADR-059: The owner allows each thing, and only the checked commit is merged

## Status

Accepted

For the new factory it replaces [ADR-045](ADR-045-the-owner-s-standing-permissions-are-a-project-record-the-factory-asks.md). It goes on where [ADR-058](ADR-058-tickets-run-side-by-side-and-only-the-same-file-makes-one-wait.md) ends.

## Date

2026-12-30

## Context

With several tickets at once, a ticket that waits for another one waits for its merge. If only a person merges, the work stops each time until they look. But a merge is the first thing that others see and that is hard to take back, so it must not happen because an agent thought it was wanted, or on a version that nobody checked.

## Decision

1. **Three permissions, each for one ticket:** `pull_request`, `issues` for what is left, and `merge`, which needs `pull_request`. `factory allow` gives them and `factory forbid` takes them back, also while the ticket runs. Without any of them the result stays in the factory.
2. **No agent can give itself one.** They are in the run's records, which `builder` cannot open. The orchestrator of a ticket and the readers have no tool to run or write anything. The project's orchestrator uses `factory allow` only for what the owner said in their conversation: in a container a model checks that, and elsewhere Claude Code asks the owner each time ([ADR-057](ADR-057-herdr-shows-the-work-and-a-relay-sends-it-to-langfuse.md)). It may forbid without asking.
3. **The program merges, not an agent,** and only if all of this is true at the same moment:
   - the pull request is at the commit that was read and checked. GitHub gets that commit's name with the merge and refuses any other;
   - this commit is on top of the newest main branch. If that moved, it is taken in and checked first, as in ADR-058. Two tickets of the project never merge at the same moment;
   - all workflow runs and checks for this commit on GitHub have ended and are green, twice in a row. A project without workflows has to stay green for two minutes, because nobody announces the checks of other services. If the project has workflows and none starts within ten minutes, the owner is asked, for this commit only;
   - the pull request still goes into the branch that the ticket was checked with;
   - the permission is still there.
4. **Known faults are asked about.** If the last reader does not see a scenario met, or if a test shows a fault of the product and it was put off, the owner is asked before the merge, because they did not know that when they allowed it. A yes counts for exactly these faults. A bug that the tests would miss and a remark on a document are only listed in the pull request: in the first trial on GitHub six of the seven faults asked about were such bugs and the other one such a remark, and every ticket stood still for them. **A no is for good,** until the owner allows the merge again, and a pull request that they closed is neither merged nor opened anew.
5. **Failing checks on GitHub** go to the ticket's orchestrator with the end of their log. It has them run once more, or has the builder correct the cause. If nothing runs again within ten minutes, that is the next failure. After the usual number of such decisions the owner is asked. A correction goes through the full checks, and the last readers if it changes more than tests.
6. **What still comes up after a ticket is finished is worked off one by one,** and one that was cut off goes on first. The steps before that are not looked at again.

## Alternatives

- **Permissions for the whole project.** They save a question for each ticket. But the owner would decide about tickets that do not exist yet. This can be added when it is missed.
- **GitHub's own automatic merge.** It waits for the checks by itself. But it does not know when the main branch moved, unless the repository demands that, which not every plan allows.
- **A merge queue of GitHub.** It does what point 3 does, on GitHub's machines. Not every repository has it. Where one is switched on, the factory's request puts the pull request there and waits.
- **Merge without the newest main branch if Git sees no conflict.** It is faster with many tickets. But then nobody has run the tests on what is on the main branch afterwards.

## Consequences

- With merging allowed, tickets that wait for each other go on without the owner.
- Each merge makes every other finished ticket take it in, and run its full checks and those on GitHub again. Many finished tickets are merged one after the other, and with slow checks that takes long.
- Somebody else can push to the main branch in the seconds between the last look and the merge. Only a rule of the repository can prevent that.
- If the repository asks for a person's review, GitHub refuses the merge, and the ticket says so and stands still.
- The checks on GitHub are as good as the project's workflows. A project without any is merged on the factory's own checks. If workflows skip some pull requests, for example by path, the factory asks each time.
