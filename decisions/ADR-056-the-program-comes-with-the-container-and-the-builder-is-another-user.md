# ADR-056: The program comes with the container, and the builder is another user

## Status

Accepted

It replaces the parts of [ADR-047](ADR-047-a-project-enters-its-container-with-one-command-and-a-ticket-brought-there-can-start-over.md) about the installed factory: carrying it over, looking for unfinished runs, `--leave-runs` and installing dependencies. The rest of ADR-047 and of [ADR-042](ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md) stays.

## Date

2026-12-30

## Context

The first factory is installed into each project, some 200 files with a manifest, an updater and rules about local changes. The new one ([ADR-055](ADR-055-a-small-program-and-a-deputy-of-the-owner-take-a-ticket-to-its-pull-request.md)) is one small program, and every factory has a container of its own anyway.

In the first factory every agent runs as the same user. An agent that writes code can open the run's records, the owner's answers and the logins of GitHub and the models.

## Decision

1. **The program is part of the container's image.** The project holds only its `factory.json`. `factory-sandbox update NAME` moves a stopped factory to this checkout's image: a new container with the same data, port and limits. The old container is kept until the new one is ready, and comes back if that fails.
2. **The agents that write, and the project's own commands, run as the user `builder`.** The records and the logins belong to `factory`, and `builder` cannot open that home. It can read the program, and not change it. Each ticket works in copies under `/factory/copies`, which belong to `builder`.
3. **`builder` gets the factory's model login for the gateway**, which opens only the models that you allowed, and which `factory-sandbox login` replaces for both. It gets none for GitHub and none for Claude Code. So a seat that writes runs on OMP.
4. **`bring` copies the Git history, and nothing of an installed factory.** It no longer looks for unfinished work: the new program starts every ticket from a commit and keeps its records in the container. It no longer installs dependencies either, because each ticket's copy does that itself with `commands.setup`.

## Alternatives

- **Install the program into each project, as before.** Then each project can stay on its own version, but every update needs the manifest and its rules again. A container keeps its image until it is updated, which gives the same freedom.
- **A container for each agent.** This separates better. But tests need Docker, so each would need a Docker of its own, and a start costs more time and memory.
- **Give `builder` no Docker.** Then it could not run the tests of projects that need containers, which is what it is asked to do before it says it is finished.

## Consequences

- **This stops mistakes, not an attack.** `builder` may use the container's Docker, and through it could read everything in the container. The container itself still separates factories from each other and from the host.
- A factory's image is named after the content of this checkout, so `update` after a change here builds a new one.
- What an update does not keep: anything outside `/factory`, such as a package installed by hand. Put that in the project's own image.
- Projects with the first factory still installed can be brought. Its files travel only where Git tracks them, and the new program ignores them.
