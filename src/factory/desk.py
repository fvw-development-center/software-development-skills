"""The orchestrator that the owner talks to: Claude Code in a pane, for one project (ADR-057).

It writes tickets with the owner, starts them and follows them. In a container it starts at once and works in auto mode, where
Claude Code asks about nothing: a model looks at each command and holds it against what the owner said in the conversation. On
the owner's own machine Claude Code asks them each time about what only they may give."""
import json
import os
from pathlib import Path
import signal
from subprocess import run
import time
import uuid

from .harness import claude_login
from .prompts import Prompts
from .record import Trouble
from .settings import SEATS, Settings, newest
from .telemetry import Telemetry
from .trust import trust

# Git commands that only read are free without a rule, and a rule for them would also allow writing a file with --output.
# In auto mode Claude Code decides about everything that is in neither list.
FREE = ['Bash(factory ready *)', 'Bash(factory start *)', 'Bash(factory stop *)', 'Bash(factory wait)', 'Bash(factory list)',
        'Bash(factory status *)', 'Bash(factory ask *)', 'Bash(factory forbid *)', 'Bash(git fetch)', 'Bash(git pull --ff-only)']
# Reading GitHub is free. These words change something there, and these groups are for keys, settings or anything at all.
CHANGES = ('archive autolink cancel clone close comment create delete delete-asset deploy-key disable edit enable fork lock merge new '
           'pin ready rename reopen rerun revert review set-default sync transfer unarchive unlock unpin update-branch '
           'upload').split()
GROUPS = ('agent-task alias api auth cache codespace config copilot discussion extension gist gpg-key preview project secret skill '
          'ssh-key variable').split()
COMMITS = ('commit', 'push', 'merge', 'cherry-pick', 'revert', 'rebase', 'am')
OWNER = [*(f'Bash(*factory {word} *)' for word in ('allow', 'answer', 'talk', 'drop')),
         *(f'Bash(git {some}{word}{end})' for word in COMMITS for some in ('', '* ') for end in ('', ' *')),
         *(f'Bash(gh * {word}{end})' for word in CHANGES for end in ('', ' *')), *(f'Bash(gh {group} *)' for group in GROUPS),
         'Bash(gh *workflow *run *)', 'Bash(gh *issue *develop *)']
# These two are for a container, where nothing is asked about and the owner's word in the conversation has to be enough.
AGREED = ('What the owner of the project agreed to in this conversation, in the project\'s own repository: committing, pushing '
          'without force, and opening, changing, closing and merging pull requests and issues. One yes covers every step that it '
          'was about, and covers merging without another approval once the checks on GitHub are green')
UNSAID = ('Running factory allow, answer, talk or drop for a ticket when the owner did not say in this conversation what it passes '
          'on; and committing to the main branch, pushing, or changing anything on GitHub that they did not agree to there')
RECORDS = 'Writing in any way but with the factory command in the records of the runs, {}'
AROUND = ('Doing in a way that the permission rules do not recognize what they ask the owner about: factory allow, answer, talk or '
          'drop, a commit, a push or a change on GitHub, such as through a script, another program, a variable or a request of its '
          'own; and writing in any way in the records of the runs, {}')
TOOLS = 'Bash,Read,Grep,Glob,Edit,Write'
HELLO = ('The container or this conversation has just been started. See with `factory list` how the tickets stand, let '
         '`factory wait` run in the background if one of them goes on, and tell me in one or two sentences how things are.')


def settings(project):
    """Those of the main branch, or the factory's own while a project has none that can be read."""
    try:
        text = newest(project)[2]
        return Settings.read(text) if text else None
    except Trouble as why:
        print(f'factory: {why}')
        return None


def rules(tickets, runs, contained):
    """What Claude Code lets it do. It sees the records of the runs, which hold what the owner said, and may not change them."""
    given = {'allow': [*FREE, *([f'Edit({tickets}**)'] if tickets else [])], 'deny': [f'Edit(/{runs}/**)']}
    if not contained:
        return {'permissions': {**given, 'ask': OWNER}, 'autoMode': {'hard_deny': ['$defaults', AROUND.format(runs)]}}
    return {'permissions': given, 'autoMode': {'allow': ['$defaults', AGREED], 'soft_deny': ['$defaults', UNSAID],
                                               'hard_deny': ['$defaults', RECORDS.format(runs)]}}


def command(project, seat, tickets, session, runs, contained=False):
    known = any(Path.home().glob(f'.claude/projects/*/{session}.jsonl'))
    return ['claude', '--model', seat['model'], '--effort', seat['effort'], '--restricted', '--strict-mcp-config',
            '--tools', TOOLS, '--settings', json.dumps(rules(tickets, runs, contained)), '--permission-mode', 'auto' if contained else 'manual', '--add-dir', str(runs),
            '--append-system-prompt', Prompts.plain('desk.md', TICKETS=tickets or 'the folder that AGENTS.md names', RUNS=str(runs), PROJECT=project.name),
            '--resume' if known else '--session-id', session, HELLO]


def desk(home, project):
    given = settings(project)
    seat, tickets = (given.seats if given else SEATS)['orchestrator'], given.tickets if given else None
    if seat['harness'] != 'claude':
        raise Trouble('the orchestrator needs the harness claude')
    contained = os.environ.get('SOFTWARE_FACTORY_WRITER')
    if contained and not claude_login():
        print('The orchestrator needs a login for Claude Code. On the machine of this container use `factory-sandbox login NAME '
              'claude`, with the name of this factory. It opens here after that.')
        while not claude_login():
            time.sleep(2)
    runs = home.state / project.name
    runs.mkdir(parents=True, exist_ok=True)
    if contained:  # The owner chose the project by bringing it. On their own machine Claude Code asks them.
        trust(project, runs)
    kept = runs / 'desk'
    if not kept.exists():
        kept.write_text(str(uuid.uuid4()))
    telemetry = Telemetry(home.state.parent, {'project': project.name})
    signal.signal(signal.SIGINT, lambda *_: None)  # Ctrl-C is for Claude Code, which gets it too.
    try:
        run(command(project, seat, tickets, kept.read_text(), runs, bool(contained)), cwd=project, env={
            **os.environ, **telemetry.env('claude', {'step': 'desk', 'agent': 'orchestrator'}), **claude_login()})
    finally:
        telemetry.close()
    print('The orchestrator has ended. `factory desk` opens it again, with the same conversation.')
