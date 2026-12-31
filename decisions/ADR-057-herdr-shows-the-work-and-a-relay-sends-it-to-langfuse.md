# ADR-057: Herdr shows the work, and a relay sends it to Langfuse

## Status

Accepted, but decision 1 is replaced and decision 4 is extended by [ADR-061](ADR-061-the-owner-can-talk-to-every-agent-in-its-own-tab.md)

It replaces the part of [ADR-042](ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md) about closing the panes of an earlier start, and for the new factory [ADR-031](ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md).

## Date

2026-12-30

## Context

In the first factory an agent *is* a pane: Herdr says whether it works, and the factory reads its screen, its session and its process. Much of that program exists to find out whether a pane that shows nothing new is still working, has asked something or is gone.

The new factory ([ADR-055](ADR-055-a-small-program-and-a-deputy-of-the-owner-take-a-ticket-to-its-pull-request.md)) starts agents as processes that end with their answer. That is reliable, but the owner saw nothing of the work, had nobody to talk to about tickets in general, and Langfuse got nothing.

## Decision

1. **Panes only show.** An agent stays a process of the program. Its events are written to a file as plain lines, and a pane follows that file. Each ticket has a workspace with its progress and a pane for each agent at work. Nothing the program decides depends on Herdr, and a failure there is ignored.
2. **An orchestrator for each project is the first pane.** It is Claude Code in a conversation with the owner: it writes tickets with them, starts them and follows them. It may start and stop tickets and read the records without asking. Publishing, and anything that counts as said by the owner, needs the owner's yes in the conversation. **In a container that yes is enough.** It starts there at once and in Claude Code's auto mode, and no rule makes Claude Code ask for a command: the owner had agreed in the conversation and was then asked again for the commit, the push, the pull request and the merge. A model looks at each command instead. It lets through what the owner agreed to, and refuses `factory allow`, `answer`, `talk` and `drop` for what they did not say. That is weaker than a question for each command, because a model can judge wrongly. The container holds only this factory, and a merge can be reverted, though others may have seen it. On the owner's own machine Claude Code asks each time. The records of the runs are closed to its file tools in both. It is not the orchestrator of a ticket, which decides inside one run and only when the program asks.
3. **Tickets go on by themselves.** `factory start` puts each run in a process of its own. A run that was cut off leaves a mark, and after a start of the container `factory up` goes on with it and opens the orchestrators. Herdr starts empty, because the processes of its old panes are gone. The host calls `factory up` only after the way to the models is open.
4. **Agents send their telemetry to a relay inside the program.** It listens on this container only, answers at once, adds the key of the factory and passes everything on. So `builder` never holds that key. A run is one trace. The program adds a part for each message to an agent, with the whole text and answer, and what OMP and Claude Code report themselves goes below it, through `TRACEPARENT`.
5. **Langfuse can never hold a ticket up.** What does not arrive is tried again a few times and then counted. `factory status` and the ticket's report say how much is missing.

## Alternatives

- **Agents in panes again, with the program reading the screens.** The owner could type to an agent in the middle of its work. But then the program must again tell a quiet agent from one that is stuck, which cost the first factory most of its code and many of its faults.
- **Give the agents Langfuse's key.** It needs no relay. But an agent that runs any command could read the key and with it all traces of the factory.
- **Send only what the program itself knows.** It is simpler, and token counts would be complete. But the single model calls and tool uses would be missing, and those show why something was slow or went wrong.
- **One orchestrator for everything, inside and outside of a run.** It would know all. But its conversation would grow with every ticket, and a question of one ticket would wait for another one.

## Consequences

- The owner cannot type to an agent at work. They tell the ticket's orchestrator with `factory talk`, and it hears it with its next decision.
- The settings for telemetry are in the agents' environment, so commands that they run get them too. A product with OpenTelemetry of its own may send its test traces to the relay. The program's own checks run without these settings.
- Any program in the container can send to the relay while a ticket runs, and could write misleading traces, but not read any.
- A workspace that the owner makes in the container's Herdr is gone after a stop, like its processes.
- The program counts tokens from the agents' own output, so its numbers are there without Langfuse, and the two can be compared.
