# Factories in containers

Each project's factory runs in a container of its own, with its own Docker, home, network and Langfuse project, so several can work on different repositories without reaching each other on this machine. On GitHub, [each acts as you](#github-login). The design and its limits are in [ADR-042](../decisions/ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md) and [ADR-056](../decisions/ADR-056-the-program-comes-with-the-container-and-the-builder-is-another-user.md).

These containers hold the new factory, the program `factory` of [ADR-055](../decisions/ADR-055-a-small-program-and-a-deputy-of-the-owner-take-a-ticket-to-its-pull-request.md). The one that `install-software-factory` puts into a project is the first factory, which the new one will replace.

**Not ready for unattended work yet.** `factory-sandbox` makes the containers, connects you to them and gives each factory its logins. There are no backups yet ([#194](https://github.com/fvw-development-center/software-development-skills/issues/194)): push what you want to keep.

## Before the first one

- A Linux host on x86-64 with Docker, Compose, OpenSSH and [Sysbox](https://github.com/nestybox/sysbox) 0.7.2. With Docker 29.5 or later, Sysbox needs `"features": {"time-namespaces": false}` in `/etc/docker/daemon.json`.
- OMP 19.1.1 or later, signed in to `openai-codex` on that host, Claude Code and `gh` installed there, and a systemd user session, which keeps the model gateway running. `loginctl enable-linger` keeps it running after you log out.
- Update every factory installed directly on that host. An older one that starts recreates the shared Langfuse without the containers' networks; running `software-factory-langfuse` from an updated installation or checkout restores them.
- Python 3.11 or later with PyYAML, as for a factory installed on the host.
- Run the commands from a checkout of this repository. `factory-sandbox` is never installed.

## Make one and connect to it

```sh
src/sandbox/factory-sandbox create sales            # --memory 8g --cpus 4 unless you say otherwise
src/sandbox/factory-sandbox attach sales            # its Herdr
src/sandbox/factory-sandbox attach sales bash       # or any command
src/sandbox/factory-sandbox list
src/sandbox/factory-sandbox stop sales
src/sandbox/factory-sandbox start sales
src/sandbox/factory-sandbox update sales            # this checkout's factory; stop it first
src/sandbox/factory-sandbox delete sales            # for good, once you type its name
```

The first `create` builds the image, which downloads about 1 GB: the harnesses, Herdr, Bun, `gh` and Docker at fixed versions, and the rest, such as Git and Python, from Ubuntu 24.04. `create` also starts this machine's Langfuse and gives the factory a project of its own in it. Then it gives the factory its [model logins](#model-logins) and its [GitHub login](#github-login), and you approve one for Claude Code and one for GitHub in the browser. If one of these last steps fails the factory stays, and `factory-sandbox telemetry sales` or `factory-sandbox login sales` repeats it.

To have your project in it, [bring it](#bring-a-project-in), also as part of `create`. A project that is only on GitHub can be cloned in the factory instead, into a folder of `/factory/work`: only `/factory` survives a new container, and only there the factory looks for projects. Detach from Herdr as usual, and the factory goes on working. After `stop`, a crash or a reboot of the host, use `start`: every ticket that was under way goes on from its last finished step, and the orchestrators open again. Workspaces that you made yourself in its Herdr are gone. Containers do not start by themselves with the host.

`update` gives a stopped factory a new container from this checkout. Its data, port and limits stay. The earlier container comes back if the new one does not start; after an update that was killed, `start` or `update` puts it right. What you installed by hand outside `/factory` is gone, so [put it in the image](#add-the-projects-own-tools). For a project with its own tools, add `--project PATH` or `--image IMAGE`.

`delete` removes the container, its network and its data: the clone with everything you have not pushed, the run records, the logins and the Docker data. Its traces stay in Langfuse, and you withdraw its Claude Code token yourself. Its [GitHub login](#github-login) is deleted here but stays valid on GitHub.

## Work on a ticket

`factory-sandbox attach sales` opens its Herdr. Each project has a workspace there, such as **shop: orchestrator**, with an agent that you talk to. It writes tickets with you, starts the ones you name, tells you when one is finished or has a question, and knows the records of all of them. Claude Code does not ask there whether you trust the project's folder: you chose it by bringing it, and the container holds nothing but this factory ([ADR-042](../decisions/ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md)). For a project that you cloned there by hand, open it with `factory up`.

**For something new, tell it what you want.** It asks you one question at a time, writes down what it understood, and makes tickets only after you have confirmed exactly that text ([ADR-060](../decisions/ADR-060-the-intake-is-a-conversation-with-the-orchestrator-by-the-project-s-own-rules.md)). If your project has its own rules and templates for that, it follows them. It writes in the `tickets` folder of your `factory.json` and other notes of the project without asking.

It may start and stop tickets and read their records by itself. **What you have to decide it asks you once, in the conversation**: to publish a result, to give a run up, to commit or push, to change anything on GitHub. Your yes covers every step that it named, and Claude Code does not ask again for each command. It works in its auto mode, where a model holds each command against what you said and refuses what you did not agree to. It asks you only if that mode is not available or has refused several times. If you use the factory without a container, Claude Code asks you each time.

Each ticket that runs has a workspace of its own, such as **SHOP-T-001: works**. Its first tab shows the progress, and every agent has a tab, such as **build.1: builder**, with Claude Code or OMP as you know them ([ADR-061](../decisions/ADR-061-the-owner-can-talk-to-every-agent-in-its-own-tab.md)).

**You can talk to an agent there.** Type while it works, or press Esc to interrupt it. It answers you and then goes on with its task. If it only answered, the ticket waits for you, and after ten minutes without a message from you the agent is opened again and reminded of its task. A text that you have not sent by then is lost. The orchestrator of the ticket hears what you typed too. When an agent is done its tab says so and stays for ten more minutes, or until four others are done after it: you can ask it something, but it changes nothing any more, because its work is being checked. To have something changed then, tell your orchestrator. If you close the tab of an agent at work it opens again; `factory stop` stops a ticket.

You can do the same yourself, in any pane:

```sh
cd /factory/work/shop
factory ready SHOP-T-001                 # checks that a run can start, without any model
factory allow SHOP-T-001 pull_request    # without it the result stays in the factory; see below
factory start SHOP-T-001                 # also to go on after an interruption
factory answer SHOP-T-001 "yes, ..."     # if it has a question; then start it again
factory talk SHOP-T-001 "..."            # ask its own orchestrator, or tell it something
factory stop SHOP-T-001                  # it does not go on now, but can later
factory drop SHOP-T-001                  # give the run up, such as after you changed the ticket
factory status SHOP-T-001
factory desk                             # opens your orchestrator again after you closed it
```

A ticket goes on when you detach, and also when you close the pane that you started it from.

The project describes itself in a [`factory.json`](factory-json.md). The factory reads it, like the ticket, from the main branch on GitHub. `factory` alone prints all commands.

**You decide what gets out, for each ticket.** Tell your orchestrator, or use `factory allow` with one or more of these. `factory forbid` takes them back.

| Allowed | The factory |
|---|---|
| `pull_request` | pushes the ticket's branch and opens its pull request |
| `issues` | files an issue for each finding that was put off |
| `merge` | merges the pull request. Needs `pull_request` |

It merges only the version that was read and checked, on the newest main branch, when all checks on GitHub have ended and are green. If they fail, it has the cause corrected or asks you. It also asks you first if:

- a scenario is not met, or a test shows a fault of the product that was put off;
- the project has workflows, but GitHub starts none of them within ten minutes.

If you say no, or close the pull request, the factory does not merge it later. To change your mind, allow `merge` again or open the pull request again. If your repository demands a person's review, you merge.

**Many tickets can run at the same time.** Name them all to your orchestrator, or start them with one `factory start`. There is no fixed number.

- A ticket that depends on an unfinished one starts after that is merged. Say so in its note, in a line such as `Dependencies: SHOP-T-001`, before it starts. A run that has begun does not look at it again. If the ticket that it depends on has no run in this factory, or its run was given up, the factory takes it for finished and says so.
- If the designs of two tickets change the same file, the later one waits before it builds, until the other is merged. `factory list` and its workspace say `waits for SHOP-T-001`. **The merge of the other one lets it go on,** yours or the factory's. Then its design is checked again with the new code.
- After a merge, start the finished tickets whose pull requests are still open once more, or let your orchestrator do it. They take in the change, repeat their checks and update the pull request. Those that the factory may merge do it by themselves.
- Full test suites and planted bugs of all tickets wait in one line. One runs for every 4 processors and 4 GB that the container has, so give a factory for many tickets more of both.
- Agents run tests whenever they want, so the tests must be able to run twice at once: no fixed ports or container names.

**Two users work there.** The program, its records and the logins belong to `factory`. The agents that write code, and the project's own commands, run as `builder`, in copies under `/factory/copies`, and cannot open the home of `factory`. This stops mistakes, not an attack: `builder` may use the container's Docker, because tests need it, and could read everything in the container through it. So put a factory only on repositories you trust with the tokens you give it.

The memory and processor limits, and one of 16384 processes, cover the factory and the containers of its tests together. The proxies of your Docker configuration are not passed on, because they may hold a login.

## See the work in Langfuse

Each factory sends what its agents do to a project of its own in this machine's Langfuse, at http://localhost:3037: every prompt, answer, tool use and token count. A run of a ticket is one trace with the ticket's name, and below it is a part for each message to an agent, such as `build.1: builder`. **It holds the full texts, so treat it as private as the code.** The user `builder` never gets the key.

If Langfuse does not answer, the ticket goes on. `factory status` and the ticket's report say how much is missing there. The program counts tokens by itself too, so that number is always complete.

Input, output and cached input are the same in both. Langfuse's *total* and cost for Claude are too high, because it counts what Claude Code writes to its cache twice.

## Bring a project in

```sh
src/sandbox/factory-sandbox create sales --project ~/code/shop    # its image, a factory and the project in it
src/sandbox/factory-sandbox bring sales ~/code/shop               # into a factory that runs
```

`bring` copies every local branch and tag with its history, pushed or not, to `/factory/work/shop`. Then it sets `origin` if the factory's login can use it, says so if the project has no `factory.json` yet, and opens its orchestrator. **It only reads your checkout, and runs nothing of it.** Work there stays yours: `bring` is for the first time, and later changes travel through GitHub.

It names what stays, without contents: uncommitted and untracked files, ignored files such as `.env`, stashes, notes, submodules and local Git settings. Each ticket works in fresh copies of what is committed, so an ignored file does not reach it. If the tests need an `.env`, let [`commands.setup`](factory-json.md) write one with values that are only for tests, and never a real login.

**Work under way is not moved**, and `bring` does not look for it: tickets start over in the container, from the project's main branch. Finish or give up what the first factory has open before you bring its project.

A failure leaves nothing of the project. Only one project is brought at a time.

## See who waits for you

`list` shows for each running factory the first of these that applies:

| Shows | When |
|---|---|
| `waits for you` | a ticket has a question for you, or an agent asks something. Below the table is the question, or the last lines of the agent's screen |
| `unknown` | its agents, a project or its records could not be read |
| `works` | a ticket or an agent works |
| `stands still` | nobody works and a ticket is unfinished. Below the table is the command that goes on with it |
| `quiet` | none of these. An agent that is idle is named below the table, because it may have asked something in plain text |

`list --brief` shows neither questions nor screens, for a shared screen or a log. It reads and changes nothing in the factory.

## Model logins

```sh
src/sandbox/factory-sandbox login sales             # all; or one: login sales omp, claude or github
src/sandbox/factory-sandbox models sales            # allow the models its projects name
src/sandbox/factory-sandbox withdrawn               # after you withdrew old Claude Code tokens
```

- **OMP** uses this machine's own login, which never enters a container. `factory-sandbox` runs OMP's credential broker and model gateway on `127.0.0.1:3039` and `127.0.0.1:3038`, as services of your systemd session, and forwards the second into each factory over SSH. Each factory has a client of its own there, limited to a list of models.
- **Claude Code** gets a token of its own per factory, good for a year. You approve it in the browser. It is stored only in the factory. The user `builder` does not get it, so the seats that write need `omp`.

The list of models starts as those this checkout's factory uses by itself. When a project's `factory.json` names others, `models` shows them and asks you. It adds only models the gateway offers, and takes none away.

`login` replaces a login that expired or may have leaked. For these two it refuses while a ticket works, because its agents would go on with the old one. Your orchestrator does too: close it with `/exit` and use `factory desk` afterwards. Claude Code has no command to withdraw a token, so do that in the settings of your Claude account. `list` shows the ones that wait, with the date and time you opened the approval, until you confirm with `withdrawn`. An approval you gave up is there too, because only your account shows whether it made a token. If a login is cut just as the factory receives its token, `list` asks you to repeat it before you withdraw any.

After a reboot of the host, `start` also brings back the gateway and the forward. If the agents on OMP stop answering, repeat `start` and see `journalctl --user -u software-factory-gateway`. All factories and the host spend the same subscriptions.

## GitHub login

Each factory has its own login of `gh`, which Git uses too. `factory-sandbox` runs `gh auth login` on this machine, apart from your own login: it shows a code, you type it on the page of GitHub that opens, and nothing else is needed. The login is stored only in the factory, and only its user `factory` can read it. If the factory has no `user.name` and `user.email` for its commits, it gets those of your account, with GitHub's address that hides your email.

- **It opens every repository your account can write to**, not only the project's. GitHub offers no narrower login of this kind. Where you administer a repository or an organization, it can also change their settings, such as webhooks, invitations and the members of teams. It cannot delete repositories.
- **It acts as you.** Pull requests carry your name, and GitHub does not let you approve them. The commits of a ticket carry the name `Software Factory`. The program publishes only what you allowed with `factory allow`, but the login itself can merge and push to any branch, so protect `main` with a [ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets) that does not exempt you. That stops mistakes, not a hostile agent: whoever administers the repository can change the ruleset, and the login can too.
- **An agent that gets at this login can end every login of `gh` you have, on this machine too**, by asking GitHub to revoke its own, and perhaps by publishing it. If your `gh` stops working, log in again and look at what the factories did.
- **It cannot push new changes to `.github/workflows`**, only files that are already so in another branch. A ticket may not change `.github/` unless the project's settings allow it, and GitHub refuses the push. Push it yourself, and do not give the login more permissions: a factory that can change the checks could weaken the ones that hold it.
- **GitHub keeps ten logins of `gh` with the same permissions** for each account. An eleventh ends one that was never used or was used longest ago, which can be that of another factory or, if yours has just these permissions, your own.

`factory-sandbox login sales github` replaces it, also while the factory works, and `delete` deletes it with the factory's data. **Neither ends it on GitHub**, which has no way to end one login of `gh` alone. If one may have leaked, revoke **GitHub CLI** in [your authorized applications](https://github.com/settings/applications). That ends the login of every factory and of `gh` on all your machines, so then log in again in each.

## Add the project's own tools

`create --project` builds the image by itself for a project of Node, and `factory-sandbox image --project PATH` builds only the image and prints its name. It reads the committed files:

- **Node** from `.nvmrc` or `.node-version`, else `engines.node`: an exact version, a major, or major and minor.
- **pnpm** from `packageManager` in `package.json`, at an exact version. **npm** is the one inside that Node.

This machine downloads both from nodejs.org and the npm registry and checks them against their checksums. From pnpm 12 on that is two files, and a hash in `packageManager` covers only the first; the program itself is checked against the registry. Anything else, such as a range, Yarn, or a lock file of pnpm without `packageManager`, is refused with what to change. A project with only npm's lock file needs no `packageManager`, only the version of Node.

For other tools, build an image from the one `factory-sandbox image` names, and pass it to `create`, also with `--project`:

```sh
base=$(src/sandbox/factory-sandbox image)
printf 'FROM %s\nRUN apt-get update && apt-get install -y nodejs\n' "$base" | docker build --tag sales-factory -
src/sandbox/factory-sandbox create sales --image sales-factory
```

Keep the image's entry point and user, and put no credentials in it. Its `ENV` lines do not reach the tickets, so `export` such settings in a file `/etc/profile.d/NAME.sh`. A factory keeps the image it was made with until you `update` it; `create` refuses an image built from another version of this checkout's.

## Connect with your own Herdr or SSH

`attach` runs the container's own Herdr, so the versions always match, and uses none of your SSH settings. For a saved machine in Herdr, or an editor over SSH, add the factory to your `~/.ssh/config`. `list` shows its port; after the first `attach`, your key and the factory's host key are in `${XDG_STATE_HOME:-~/.local/state}/software-factory/`, as `sandbox-key` and `sandbox-host-NAME`:

```
Host sales
    HostName 127.0.0.1
    Port 14200
    User factory
    IdentityFile ~/.local/state/software-factory/sandbox-key
    IdentitiesOnly yes
    HostKeyAlias sales
    UserKnownHostsFile ~/.local/state/software-factory/sandbox-host-sales
```
