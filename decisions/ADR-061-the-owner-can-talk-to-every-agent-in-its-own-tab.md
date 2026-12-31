# ADR-061: The owner can talk to every agent in its own tab, and the agent itself says when it is done

## Status

Accepted

It replaces decision 1 of [ADR-057](ADR-057-herdr-shows-the-work-and-a-relay-sends-it-to-langfuse.md), and adds to its decision 4.

## Date

2026-12-31

## Context

ADR-057 showed the work of the agents in panes that only followed a file. The owner could watch, but not talk to an agent. They want to: to ask why it does something, or to correct it before it has gone far in a wrong direction. The first factory allowed that. It paid for it by reading screens, and much of its program tried to tell a quiet agent from one that is stuck.

Both harnesses can report by themselves what happens in a session that a person uses: Claude Code through its hooks, OMP through an extension. So nobody has to read a screen.

## Decision

1. **In a factory with a Herdr, each message to an agent opens the harness as a person uses it, in a tab of the ticket's workspace.** The message is given at the start. A later message to the same agent closes that tab and opens a new one with the same conversation. The program never types into a tab, because the owner may be writing there.
2. **The agent reports to a file:** that it began, what somebody typed, and that its turn has ended, with its last words and what it used. The rest of the program gets an answer as before.
3. **A turn that the owner took part in ends only with what the task asks for:** a JSON object, or a last line READY or STOPPED. If an agent only answered the owner, the program waits. After ten minutes without a message from them it opens the agent again and reminds it of its task. The time in which the owner reads and writes does not count against the agent's limit. The owner can press Esc, and it waits for them the same way; what the agent had said until then is not its answer.
4. **After its turn an agent stays open for ten minutes and only answers.** Of each ticket the last four stay, because each takes memory. OMP refuses its tools that change or run something, because its commit is being checked. Agents on Claude Code only read anyway. When the ticket ends or waits for the owner, all tabs of its agents close.
5. **The ticket's orchestrator hears what the owner typed,** with its next decision, and where they wrote it.
6. **Herdr still cannot hold up a ticket.** If it does not answer, or an agent does not begin within 90 seconds, for example because its screen shows a question that nobody expected, the message goes to a process without a tab, as before. One whose tab was closed is opened again, up to two times. Without a Herdr, such as on the owner's own machine, nothing changes.
7. **Claude Code's part of the trace is in the address that it reports to.** In a session that a person can use it ignores `TRACEPARENT`. The relay puts what comes to that address below the part. OMP takes `TRACEPARENT` in both.

**OMP starts none of the MCP servers that a project names.** Without a tab `--no-tools` sees to that. In a tab OMP does not take it together with the extension that reports, so `--only-mcp=none` does. The readers run as `factory`, who holds the logins, and read what the builder committed: a server named there would have run with these logins.

A folder for the agents that only read is in the records of the run. The factory records it as trusted, like the project's folder ([ADR-042](ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md)), because otherwise Claude Code asks about it in every tab. It holds only the messages of the program.

## Alternatives

- **Keep the processes and add a way to send them a message.** Both harnesses can take messages while they work without a screen. But the owner would need a program of the factory to write them, and would see plain lines instead of the harness that they know.
- **Type the next message into the open tab.** The conversation would stay in one place. But a text that the owner has begun would be sent together with it, and the program would have to find out whether the harness took it.
- **End the turn with the agent's first answer, whoever asked.** It is simpler. But a short answer to the owner would count as the result of the task, and the work would go on with it.
- **Let an agent change things after its turn.** The owner could correct small things directly. But the program checks a commit, the readers read it, and nobody would have checked what came later.
- **All agents in one tab, side by side.** All could be seen at once. But with four or five readers each gets too few lines to talk in. Herdr lists every agent with its state beside the tabs.

## Consequences

- A tab costs more memory than a process without a screen, a few hundred MB for each agent that is open, also after its turn.
- An agent on OMP reports as `builder`, who could write into that file that the owner said something. It cannot allow anything that way: only `factory allow` and `factory answer` do. The orchestrator is told in whose pane it was written.
- The program depends on more of the harnesses: hooks of Claude Code, events of OMP, and the form of Claude Code's transcripts, which it reads for the tokens. If a new version changes them, the agent does not begin or its count is missing. The image keeps both at fixed versions.
- A text that the owner has not sent yet is lost when the agent is opened again, because nothing reports it.
- What an agent uses for its answers after its turn is only in Langfuse, not in the program's own count.
- After a hard kill of the program its agents go on until the ticket starts again, which closes the old workspace. Until then the message of a builder stays in `/tmp`.
- `tmp/live/` holds only agents that worked without a tab. What the others did is in their own sessions and in Langfuse.
