"""The orchestrator that the owner talks to: Claude Code in a pane, for one project (ADR-057).

It writes tickets with the owner, starts them and follows them. What it may do without asking is listed here; for anything
else Claude Code asks the owner, and what only the owner may give is asked each time."""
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

# Git commands that only read are free without a rule, and a rule for them would also allow writing a file with --output.
FREE = ['Bash(factory ready *)', 'Bash(factory start *)', 'Bash(factory stop *)', 'Bash(factory wait)', 'Bash(factory list)',
        'Bash(factory status *)', 'Bash(factory ask *)', 'Bash(factory forbid *)', 'Bash(git fetch)', 'Bash(git pull --ff-only)']
OWNER = ['Bash(factory allow *)', 'Bash(factory answer *)', 'Bash(factory talk *)', 'Bash(factory drop *)', 'Bash(git commit *)',
         'Bash(git push)', 'Bash(git push *)', 'Bash(gh *)']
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


def command(project, seat, tickets, session, runs):
    known = any(Path.home().glob(f'.claude/projects/*/{session}.jsonl'))
    allowed = {'permissions': {'allow': [*FREE, *([f'Edit({tickets}**)'] if tickets else [])], 'ask': OWNER}}
    return ['claude', '--model', seat['model'], '--effort', seat['effort'], '--restricted', '--strict-mcp-config',
            '--tools', TOOLS, '--settings', json.dumps(allowed), '--permission-mode', 'manual', '--add-dir', str(runs),
            '--append-system-prompt', Prompts.plain('desk.md', TICKETS=tickets or 'the folder that AGENTS.md names', RUNS=str(runs), PROJECT=project.name),
            '--resume' if known else '--session-id', session, HELLO]


def desk(home, project):
    given = settings(project)
    seat, tickets = (given.seats if given else SEATS)['orchestrator'], given.tickets if given else None
    if seat['harness'] != 'claude':
        raise Trouble('the orchestrator needs the harness claude')
    if os.environ.get('SOFTWARE_FACTORY_WRITER') and not claude_login():
        print('The orchestrator needs a login for Claude Code. On the machine of this container use `factory-sandbox login NAME '
              'claude`, with the name of this factory. It opens here after that.')
        while not claude_login():
            time.sleep(2)
    runs = home.state / project.name
    runs.mkdir(parents=True, exist_ok=True)
    kept = runs / 'desk'
    if not kept.exists():
        kept.write_text(str(uuid.uuid4()))
    telemetry = Telemetry(home.state.parent, {'project': project.name})
    signal.signal(signal.SIGINT, lambda *_: None)  # Ctrl-C is for Claude Code, which gets it too.
    try:
        run(command(project, seat, tickets, kept.read_text(), runs), cwd=project, env={
            **os.environ, **telemetry.env('claude', {'step': 'desk', 'agent': 'orchestrator'}), **claude_login()})
    finally:
        telemetry.close()
    print('The orchestrator has ended. `factory desk` opens it again, with the same conversation.')
