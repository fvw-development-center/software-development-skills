"""A stand-in for Herdr. It keeps its workspaces and tabs in a file, and what an agent's tab runs really runs."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock

HERDR = f'''#!{sys.executable}
import fcntl, json, pathlib, subprocess, sys
path = pathlib.Path(__file__).with_name('herdr.json')
alone = open(path.with_suffix('.lock'), 'w')
fcntl.flock(alone, fcntl.LOCK_EX)
state = json.loads(path.read_text()) if path.exists() else dict(spaces={{}}, tabs={{}}, panes={{}}, said=[], made=0)
args = sys.argv[1:]
state['said'].append(args)
result = {{}}
def value(name):
    return args[args.index(name) + 1]
def tab(space, name):
    state['made'] += 1
    one, pane = f"{{space}}:t{{state['made']}}", f"{{space}}:p{{state['made']}}"
    state['tabs'][one], state['panes'][pane] = dict(name=name, pane=pane), dict(runs='', state='')
    return dict(tab=dict(tab_id=one), root_pane=dict(pane_id=pane))
if args[:2] == ['workspace', 'create']:
    space = f"w{{state['made']}}"
    state['spaces'][space] = value('--label')
    result = dict(workspace=dict(workspace_id=space), **tab(space, 'progress'))
elif args[:2] == ['workspace', 'list']:
    result = dict(workspaces=[dict(workspace_id=one, label=label) for one, label in state['spaces'].items()])
elif args[:2] == ['workspace', 'rename']:
    state['spaces'][args[2]] = args[3]
elif args[:2] == ['workspace', 'close']:
    del state['spaces'][args[2]]
    for one in [one for one in state['tabs'] if one.startswith(args[2] + ':')]:
        del state['panes'][state['tabs'].pop(one)['pane']]
elif args[:2] == ['tab', 'create']:
    assert value('--workspace') in state['spaces']
    result = tab(value('--workspace'), value('--label'))
elif args[:2] == ['tab', 'rename']:
    state['tabs'][args[2]]['name'] = args[3]
elif args[:2] == ['tab', 'close']:
    del state['panes'][state['tabs'].pop(args[2])['pane']]
elif args[:2] == ['pane', 'report-agent']:
    state['panes'][args[2]]['state'] = value('--state')
else:
    assert args[:2] == ['pane', 'run']
    state['panes'][args[2]]['runs'] = args[3]
    if args[3].startswith('exec bash '):
        subprocess.Popen(['bash', '-c', args[3]], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
path.write_text(json.dumps(state))
print(json.dumps(dict(result=result)))
'''


class Herdr:
    """Puts the stand-in first on the PATH of a test, in a folder that it can add other programs to."""

    def __init__(self, test, folder):
        self.folder = Path(folder)
        self.folder.mkdir(exist_ok=True)
        self.program('herdr', HERDR)
        patch = mock.patch.dict(os.environ, {'PATH': f'{folder}:{os.environ["PATH"]}', 'SOFTWARE_FACTORY_PANES': 'yes'})
        patch.start()
        test.addCleanup(patch.stop)

    def program(self, name, text):
        (self.folder / name).write_text(text)
        (self.folder / name).chmod(0o755)

    def state(self):
        return json.loads((self.folder / 'herdr.json').read_text())

    def names(self):
        return [tab['name'] for tab in self.state()['tabs'].values()]

    @staticmethod
    def ends(process):
        """Whether a program is gone."""
        return subprocess.run(['kill', '-0', str(process)], capture_output=True).returncode != 0
