"""A workspace in Herdr for each ticket, to watch it (ADR-057): one pane with its progress, and one for each agent at work.

They only show files that the run writes anyway. An agent is done when its process ends, whatever its pane does, so
everything that goes wrong here is left alone."""
from contextlib import suppress
import json
import os
import shlex
import subprocess
import threading

SWITCH = 'SOFTWARE_FACTORY_PANES'   # set where the factory has a Herdr of its own


def herdr(*command):
    """What Herdr answers, or None."""
    with suppress(OSError, ValueError, KeyError, subprocess.SubprocessError):
        done = subprocess.run(['herdr', *command], capture_output=True, text=True, timeout=10)
        return json.loads(done.stdout)['result'] if done.returncode == 0 and done.stdout.strip() else None
    return None


def follow(pane, path):
    """The pane shows a file as it grows, and nothing else runs there."""
    herdr('pane', 'run', pane, f'clear; exec tail -n +1 -F {shlex.quote(str(path))} 2> /dev/null')


def workspace(label, folder):
    """A new workspace: its id and its first pane, or None twice."""
    made = herdr('workspace', 'create', '--label', label, '--cwd', str(folder), '--no-focus')
    return (made['workspace']['workspace_id'], made['root_pane']['pane_id']) if made else (None, None)


def workspaces():
    return {one['workspace_id']: one['label'] for one in (herdr('workspace', 'list') or {}).get('workspaces', [])}


class Panes:
    def __init__(self, ticket, tell):
        self.ticket, self.tell, self.on = ticket, tell, bool(os.environ.get(SWITCH))
        self.id = self.first = None
        self.open, self.lock = [], threading.Lock()

    def _label(self, stands):
        return f'{self.ticket}: {stands}'

    def begin(self, progress):
        """The workspace of an earlier start goes: it shows nothing that this one does not."""
        if not self.on:
            return
        for one, label in workspaces().items():
            if label.startswith(self._label('')):
                herdr('workspace', 'close', one)
        self.id, self.first = workspace(self._label('works'), progress.parent)
        if self.first:
            follow(self.first, progress)
        else:
            self.tell('Herdr does not show this ticket')

    def show(self, name, path):
        """A pane beside the progress for an agent that starts. Several stand below each other."""
        if not self.first:
            return None
        with self.lock:
            beside, where = (self.open[-1], 'down') if self.open else (self.first, 'right')
            made = herdr('pane', 'split', beside, '--direction', where, '--no-focus')
            pane = made and made['pane']['pane_id']
            if pane:
                self.open.append(pane)
                herdr('pane', 'rename', pane, name)
                follow(pane, path)
            else:
                self.tell(f'Herdr does not show {name}')
            return pane

    def close(self, pane):
        if pane:
            with self.lock:
                self.open.remove(pane)
                herdr('pane', 'close', pane)

    def stands(self, how):
        if self.id:
            herdr('workspace', 'rename', self.id, self._label(how))

    def end(self, how):
        self.stands(how)
        self.id = self.first = None
