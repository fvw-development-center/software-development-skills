"""A Docker, a Langfuse and logins that keep what `factory-sandbox` made of them, for the life of a factory."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from support import ROOT

PROGRAM = ROOT / 'src/sandbox/factory-sandbox'
sys.path.insert(0, str(PROGRAM.parent))  # As when it runs.
# A Docker whose containers, networks and volumes are what the calls made of them. A container keeps what each of its
# starts printed, and one that is not `ready`, now or `later`, has ended. `interrupts` is a signal that arrives then. `taken` volumes appear just before their creation.
DOCKER = f'''#!{sys.executable}
import json, os, pathlib, sys
path = pathlib.Path(__file__).with_name('docker.json')
state = json.loads(path.read_text())
ids = {{one.get('id'): name for name, one in state['container'].items()}}
args = [ids.get(arg, arg) for arg in sys.argv[1:]]
state['calls'].append(args)
objects = {{'ps': 'container', 'network': 'network', 'volume': 'volume'}}
def options(name):
    return [args[i + 1] for i, arg in enumerate(args) if arg == name]
def listed(kind):
    label = ''.join(options('--filter')).removeprefix('label=')
    found = [n for n, o in state[kind].items() if not label or any(
        one == label or one.startswith(label + '=') for one in o.get('labels', [o['label']]))]
    if any('.Label' in part for part in args):
        found = [state[kind][n]['label'].partition('=')[2] for n in found]
    print('\\n'.join(found))
def begin(found):
    found['running'] = state['ready'] or 'interrupts' in state
    found['starts'].append({{True: 'factory-start: ready id', False: 'factory-start: no luck\\x1b[2J', 'later': 'closing panes',
                             'warned': 'factory-start: a \\x1b]52;warning\\nfactory-start: ready id'}}[state['ready']])
def save():
    fresh = path.with_name('docker.json.new')
    fresh.write_text(json.dumps(state))
    fresh.replace(path)
if args[0] in state.get('fails', []) or {{' '.join(args[:2]), ' '.join(args[:3])}} & set(state.get('fails', [])):
    save()
    sys.exit('refused by the test')
if args[0] == 'info':
    print(json.dumps({{name: {{}} for name in state['runtimes']}}))
elif args[:2] == ['image', 'ls']:
    label = options('--filter')[0].removeprefix('label=').split('=')
    print(*[tag for tag, labels in state['images'].items() if tag == args[-1] and list(labels.items()) == [tuple(label)]])
elif args[:2] == ['image', 'inspect']:
    print(json.dumps([dict(Config=dict(Labels=state['images'][args[2]]))]))
elif args[0] == 'build':
    sys.stdin.buffer.read()
    state['images'][options('--tag')[0]] = dict([options('--label')[0].split('=')])
elif args[0] == 'ps' or args[1] == 'ls':
    listed(objects[args[0]])
elif args[1] == 'create':
    # Docker gives back a volume that exists, as it is.
    made = dict(label=options('--label')[0], labels=options('--label'))
    state[args[0]].setdefault(args[-1], dict(label='') if args[-1] in state.get('taken', []) else made)
    if args[0] == 'network':
        state['network'][args[-1]]['joined'] = state.get('joins', [])
elif args[:2] == ['network', 'disconnect']:
    state['network'][args[3]]['joined'].remove(args[4])
elif args[:2] == ['network', 'rm'] and state['network'][args[2]]['joined']:
    save()
    sys.exit('network in use')
elif args[1] == 'rm' or args[0] == 'rm':
    for name in (arg for arg in args[1:] if arg != 'rm' and not arg.startswith('--')):
        del state['container' if args[0] == 'rm' else args[0]][name]
elif args[0] == 'run' and '--rm' in args:
    pass
elif args[0] == 'run':
    name = options('--name')[0]
    state['container'][name] = dict(label=options('--label')[0], labels=options('--label'), id=f'id{{len(state["calls"])}}',
                                    port=options('--publish')[0].split(':')[1],
                                    image=args[-1], env=options('--env'), network=options('--network')[0], starts=[],
                                    memory=options('--memory')[0], cpus=options('--cpus')[0])
    begin(state['container'][name])
    print(name)
elif args[0] == 'rename':
    state['container'][args[2]] = dict(state['container'].pop(args[1]))
elif args[0] == 'start':
    if not state['container'][args[-1]]['running']:
        begin(state['container'][args[-1]])
elif args[0] == 'stop':
    state['container'][args[-1]]['running'] = False
elif args[0] == 'logs':
    if 'interrupts' in state:
        os.kill(os.getppid(), state['interrupts'])
    starts = state['container'][args[-1]]['starts']
    print(*starts[int(options('--since')[0]) if options('--since') else 0:], sep='\\n', file=sys.stderr)
    if state['ready'] == 'later':
        starts[-1] = 'factory-start: ready id'
elif args[:2] == ['network', 'inspect']:
    found = state['network'][args[2]]
    print(json.dumps([dict(Labels=dict([found['label'].split('=')]), Containers=dict.fromkeys(found['joined'], {{}}))]))
elif args[:2] == ['container', 'inspect']:
    if state.pop('interrupts-inspect', False):
        save()
        os.kill(os.getppid(), 15)
    found = state['container'][args[2]]
    print(json.dumps([dict(
        Id=found.get('id', args[2]), Name='/' + args[2],
        Config=dict(Env=found['env'], Image=found['image'], Labels=dict(label.split('=') for label in found['labels'])),
        State=dict(Running=found['running'], Status='running' if found['running'] else 'exited',
                   StartedAt=str(len(found['starts']) - 1)),
        HostConfig=dict(PortBindings={{'22/tcp': [dict(HostPort=found['port'])]}} if found['port'] else None,
                        Memory=int(found.get('memory', '0').replace('g', '0' * 9)), NanoCpus=int(float(found.get('cpus', 0)) * 1e9)),
        NetworkSettings=dict(Networks={{found['network']: {{}}}}))]))
elif args[0] == 'exec' and 'curl' in args[-1]:
    factory, = [v.split('=')[1] for v in state['container'][args[4]]['env'] if v.startswith('FACTORY_ID=')]
    print(json.dumps(dict(data=[dict(id='factory-' + factory)])) + '\\n200', end='')
elif args[0] == 'exec' and 'authorized_keys' in args[-1]:
    state['authorized'] = sys.stdin.read()
elif args[0] == 'exec' and 'ssh_host' in args[-1]:
    print('ssh-ed25519 HOSTKEY root@box')
save()
'''
ISSUED = runpy.run_path(str(PROGRAM))['CONFIGURATION'].pattern.replace('([A-Za-z0-9+/=]+)', 'a2V5cw==')
LANGFUSE = f'''#!{sys.executable}
import json, os, pathlib, signal, sys
state = pathlib.Path(__file__).parents[2] / 'docker.json'
def clean(*_):
    state.with_name('cleaned').touch()
    sys.exit(1)
if sys.argv[1:2] == ['issue']:
    if 'interrupts-issue' in json.loads(state.read_text()):
        signal.signal(signal.SIGTERM, clean)
        os.kill(os.getppid(), signal.SIGTERM)
        signal.pause()
    print({ISSUED!r}, end='')
'''
# The models' logins have tests of their own (test_logins).
LOGINS = '''import contextlib, json, pathlib
from .host import Refused, alone
@contextlib.contextmanager
def approving():
    with alone():  # Before the deletion takes it itself.
        pass
    log.with_name('approving').touch()
    yield
    log.with_name('approving').unlink()
log = pathlib.Path(__file__).with_name('log.json')
def _does(name):
    def called(*given):
        with alone():  # As the real ones: a caller that held it would wait forever.
            done = json.loads(log.read_text()) if log.exists() else []
            log.write_text(json.dumps([*done, [name, *given]]))
        if log.with_name(f'{name}-fails').exists():
            raise Refused('no such login')
        return 'logged in'
    return called
login, resume, pause, forget, models, withdrawn, github = map(_does, ('login', 'resume', 'pause', 'forget', 'models', 'withdrawn', 'github'))
def pending():
    return ['one token waits']
'''


class FactoryLife(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = self.root / 'src/sandbox/sandboxlib'
        for name in ('src/sandbox/Dockerfile', 'src/sandbox/factory-sandbox', 'src/sandbox/factory-start',
                     'src/sandbox/close_panes.py', 'src/sandbox/factory', 'src/bin/factorylib/__init__.py', 'src/bin/factorylib/core.py'):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.root / name)
        shutil.copytree(ROOT / 'src/bin/factorylib/runtime', self.root / 'src/bin/factorylib/runtime',
                        ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT / 'src/factory', self.root / 'src/factory', ignore=shutil.ignore_patterns('__pycache__'))
        self.program = self.root / 'src/sandbox/factory-sandbox'
        shutil.copytree(ROOT / 'src/sandbox/sandboxlib', self.library, ignore=shutil.ignore_patterns('__pycache__'))
        (self.library / 'logins.py').write_text(LOGINS)
        (self.library / 'github.py').write_text('from .logins import github\ndef login(name, expected=None): return github(name)\n')
        for name, body in (('docker', DOCKER), ('src/bin/software-factory-langfuse', LANGFUSE),
                           ('ssh', f'#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n')):
            (self.root / name).write_text(body)
            (self.root / name).chmod(0o755)
        self.docker(calls=[], container={}, network={}, volume={}, images={}, runtimes=['runc', 'sysbox-runc'], ready=True)

        self.environment = {**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'), 'PATH': f'{self.root}:{os.environ["PATH"]}'}

    def docker(self, **changes):
        path = self.root / 'docker.json'
        state = {**(json.loads(path.read_text()) if path.exists() else {}), **changes}
        path.write_text(json.dumps(state))
        return state

    def sandbox(self, *args, fails=None, types=''):
        done = subprocess.run([self.program, *args], capture_output=True, text=True, timeout=30, input=types,
                              env=self.environment)
        self.assertEqual(done.returncode != 0, bool(fails), done.stdout + done.stderr)
        if fails:
            self.assertIn(fails, done.stderr)
            self.assertNotIn('Traceback', done.stderr)
        return done.stderr if fails else done.stdout
