"""Which factory waits for its owner, and for what, as seen from this machine (ADR-047, ADR-056)."""
import json
import re

from .host import AGENTS, Refused, run

# What a terminal obeys, and not what it shows. `isprintable` takes the single control characters away.
CODES = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[PX^_][^\x1b]*(?:\x1b\\)?|[ -/]*[0-~])|\x9b[0-?]*[ -/]*[@-~]')
LINES = 12
SECONDS = 20


def shown(line):
    """A line of a factory's screen for this terminal, with its accents and without control codes."""
    return ''.join(one for one in CODES.sub('', line).expandtabs(4) if one.isprintable()).rstrip()


def _inside(container, *command, input=''):
    return run('docker', 'exec', '--interactive', '--user', 'factory', container, 'timeout', SECONDS, *command,
               input=input, errors='replace', seconds=SECONDS + 5)  # Docker itself can hang too.


def _agents(container):
    found = json.loads(_inside(container, 'sh', '-c', AGENTS))['result']['agents']
    return [dict(state=str(one['agent_status']), pane=str(one['pane_id']),
                 name=str(one.get('name') or one.get('agent')), workspace=str(one.get('workspace_id'))) for one in found]


def runs(container):
    """Every run of a factory as its own program tells it: the ticket, how it stands, and the question that waits. None if it
    has no such program, as one with the first factory."""
    said = _inside(container, 'sh', '-c', 'if command -v factory > /dev/null; then exec factory list; else echo null; fi')
    found = [json.loads(line) for line in said.splitlines()]
    return None if found == [None] else [{name: str(one[name] or '') for name in ('project', 'ticket', 'stands', 'question')} for one in found]


def _screen(container, pane):
    try:
        lines = [shown(line) for line in _inside(container, 'herdr', 'agent', 'read', pane, '--source', 'visible').splitlines()]
    except Refused:
        return ['its screen could not be read']
    return [line for line in lines if line.strip()][-LINES:] or ['its screen is empty']


def _named(agent):
    return shown(f"{agent['name']} in workspace {agent['workspace']}")


def judge(agents, tickets):
    """What a factory shows, the first that applies, and the details of it. None stands for what could not be read."""
    if agents is None:
        return 'unknown', ['its Herdr does not say which agents are open']
    if tickets is None:
        beside = ['its runs could not be read; an older factory needs `factory-sandbox update`']
    else:
        beside = [shown(f"{one['ticket']} stands still; go on with `factory start {one['ticket']}` in {one['project']}")
                  for one in tickets if one['stands'] == 'stands still']
        beside += [shown(f"{one['ticket']} {one['stands']}") for one in tickets if one['stands'].startswith('waits for ') and one['stands'] != 'waits for you']
    states = {agent['state'] for agent in agents}
    unclear = [f'the state of {_named(agent)} is unknown' for agent in agents if agent['state'] not in ('blocked', 'working', 'idle', 'done')]
    stands = {one['stands'] for one in tickets or ()}
    if 'blocked' in states or 'waits for you' in stands:
        return 'waits for you', beside
    if tickets is None:
        return 'unknown', beside + unclear
    # One that waits for another ticket goes on by itself.
    if any(one == 'works' or one.startswith('waits for ') for one in stands) or 'working' in states:
        return 'works', beside + unclear
    if unclear:
        return 'unknown', beside + unclear
    idle = [f'{_named(agent)} is idle, and may have asked something' for agent in agents]
    return 'stands still' if beside else 'quiet', beside + idle


def look(container, brief=False):
    """The state of a running factory and the lines below it. It decides nothing about a delivery."""
    try:
        agents = _agents(container)
    except (Refused, ValueError, KeyError, TypeError, AttributeError):
        agents = None
    try:
        tickets = runs(container)
    except (Refused, ValueError, KeyError, TypeError, AttributeError):
        tickets = None
    state, details = judge(agents, tickets)
    for one in tickets or ():
        if one['stands'] == 'waits for you':
            details.append(shown(f"{one['ticket']} asks:"))
            details += [] if brief else [f'    {shown(line)}' for line in one['question'].splitlines() if line.strip()][:LINES]
    for agent in agents or ():
        if agent['state'] == 'blocked':
            details.append(f'{_named(agent)} asks:')
            details += [] if brief else [f'    {line}' for line in _screen(container, agent['pane'])]
    return state, details
