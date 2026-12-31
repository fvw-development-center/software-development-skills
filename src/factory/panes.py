"""A workspace in Herdr for each ticket (ADR-057): a tab with its progress, and one for each agent, to watch it and to talk to
it (ADR-061). Without Herdr a ticket goes on the same way, so everything that goes wrong here is left alone."""
from collections import namedtuple
from contextlib import suppress
import json
import os
import shlex
import subprocess

SWITCH = 'SOFTWARE_FACTORY_PANES'   # set where the factory has a Herdr of its own
Tab = namedtuple('Tab', 'id pane')


def herdr(*command):
    """What Herdr answers, or None."""
    with suppress(OSError, ValueError, KeyError, subprocess.SubprocessError):
        done = subprocess.run(['herdr', *command], capture_output=True, text=True, timeout=10)
        return json.loads(done.stdout)['result'] if done.returncode == 0 and done.stdout.strip() else None
    return None


def follow(pane, path):
    """The pane shows a file as it grows, and nothing else runs there."""
    herdr('pane', 'run', pane, f'clear; exec tail -n +1 -F {shlex.quote(str(path))} 2> /dev/null')


def workspace(label, folder, first):
    """A new workspace, with a name for its first tab: its id and that tab's pane, or None twice."""
    made = herdr('workspace', 'create', '--label', label, '--cwd', str(folder), '--no-focus')
    if not made:
        return None, None
    herdr('tab', 'rename', made['tab']['tab_id'], first)
    return made['workspace']['workspace_id'], made['root_pane']['pane_id']


def workspaces():
    return {one['workspace_id']: one['label'] for one in (herdr('workspace', 'list') or {}).get('workspaces', [])}


class Panes:
    def __init__(self, ticket, tell):
        self.ticket, self.tell, self.on = ticket, tell, bool(os.environ.get(SWITCH))
        self.id = self.first = None

    def _label(self, stands):
        return f'{self.ticket}: {stands}'

    def begin(self, progress):
        """The workspace of an earlier start goes: it shows nothing that this one does not."""
        if not self.on:
            return
        for one, label in workspaces().items():
            if label.startswith(self._label('')):
                herdr('workspace', 'close', one)
        self.id, self.first = workspace(self._label('works'), progress.parent, 'progress')
        if self.first:
            follow(self.first, progress)
        else:
            self.tell('Herdr does not show this ticket')

    def open(self, name, command):
        """A tab of its own for an agent, which runs there and nothing else."""
        made = herdr('tab', 'create', '--workspace', self.id, '--label', name, '--no-focus')
        if not made:
            self.tell(f'Herdr does not show {name}')
            return None
        tab = Tab(made['tab']['tab_id'], made['root_pane']['pane_id'])
        herdr('pane', 'run', tab.pane, command)
        return tab

    @staticmethod
    def state(tab, harness, busy):
        """Herdr sees by itself how Claude Code stands, but not OMP with an extension of the factory."""
        if harness == 'omp':
            herdr('pane', 'report-agent', tab.pane, '--source', 'software-factory', '--agent', 'omp', '--state', 'working' if busy else 'idle')

    @staticmethod
    def done(tab, name):
        herdr('tab', 'rename', tab.id, f'{name} (done)')

    @staticmethod
    def close(tab):
        herdr('tab', 'close', tab.id)

    def stands(self, how):
        if self.id:
            herdr('workspace', 'rename', self.id, self._label(how))

    def end(self, how):
        self.stands(how)
        self.id = self.first = None
