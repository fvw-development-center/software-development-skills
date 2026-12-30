"""Bringing a project of this machine into a factory. It only reads the checkout, and runs nothing of it (ADR-047, ADR-056)."""
import contextlib
import fcntl
import os
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace

from . import checkout, toolchain
from .host import Refused, factory_of, goes_on, ignoring, run, state_folder

NAMES = 20
WORK, LOCK = '/factory/work', '/factory/home/.bring.lock'
# Everything happens in a folder beside the final place, which one rename publishes. A leftover of an earlier attempt goes first.
STAGE = f'''set -e
umask 022
mkdir -p {WORK}
cd {WORK}
if [ -e "$1" ] || [ -L "$1" ]; then echo "{WORK}/$1 already exists; move it away, or give the folder another name" >&2; exit 1; fi
rm -rf ".bring-$1"
mkdir ".bring-$1"
cat > ".bring-$1/bundle"
git init -q --object-format="$2" --initial-branch=factory-sandbox/none ".bring-$1/project"
cd ".bring-$1/project"
git fetch -q ../bundle '+refs/heads/*:refs/heads/*' '+refs/tags/*:refs/tags/*'
rm ../bundle
git for-each-ref --format='%(objectname) %(refname)' refs/heads refs/tags
'''
CHECKOUT = f'cd {WORK}/".bring-$1/project" && git checkout -q "$2" --'
EXCLUDE = f'''set -e
cd {WORK}/".bring-$1/project"
cat >> .git/info/exclude
'''
ORIGIN = f'''set -e
cd {WORK}/".bring-$1/project"
git remote add origin "$2"
GIT_TERMINAL_PROMPT=0 timeout 600 git fetch -q origin >&2
GIT_TERMINAL_PROMPT=0 timeout 60 git remote set-head origin --auto > /dev/null
git symbolic-ref --short refs/remotes/origin/HEAD
git for-each-ref --format='%(refname:lstrip=2)' refs/heads | while read -r branch; do
    missing=$(git rev-list --count "refs/heads/$branch" --not --remotes=origin)
    if [ "$missing" != 0 ]; then echo "$branch $missing"; fi
done
'''
# `mv --no-clobber` says nothing when it moves nothing, so what is left tells.
PUBLISH = f'''set -e
cd {WORK}
sync
mv --no-clobber --no-target-directory ".bring-$1/project" "$1"
if [ -e ".bring-$1/project" ]; then echo "somebody made {WORK}/$1 meanwhile" >&2; exit 1; fi
rmdir ".bring-$1"
'''
DISCARD = f'rm -rf {WORK}/".bring-$1"'


def _command(container, script, *given):
    """One step in the factory. An interruption here does not end the step there, so each waits for the one before it."""
    return ['docker', 'exec', '--interactive', '--user', 'factory', container, 'flock', LOCK, 'sh', '-c', script, 'sh', *given]


def _inside(container, script, *given, **options):
    return run(*_command(container, script, *given), **options)


@contextlib.contextmanager
def _alone():
    """One project at a time: two commands for the same folder would work in the same place there."""
    with (state_folder() / 'bring.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('another project is being brought from this machine; repeat this when that has ended') from None
        yield


# Reading the checkout

def _read(root, *args, **options):
    try:
        return checkout.text(root, *args, **options)
    except checkout.Unreadable as reason:
        raise Refused(str(reason)) from None


def _setting(root, name):
    return _read(root, 'config', '--get', name, check=False)


def _quiet(root):
    """Options that keep every configured filter of the checkout from running."""
    names = {line.rpartition('.')[0] for line in _read(root, 'config', '--name-only', '--get-regexp', r'^filter\.', check=False).splitlines()}
    return [part for name in sorted(names) for key, value in (('clean', ''), ('smudge', ''), ('process', ''), ('required', 'false'))
            for part in ('-c', f'{name}.{key}={value}')]


def _listed(root, *args):
    return [name for name in checkout.git(root, *_quiet(root), *args).decode(errors='surrogateescape').split('\0') if name]


def _references(root):
    return sorted(_read(root, 'for-each-ref', '--format=%(objectname) %(refname)', 'refs/heads', 'refs/tags').splitlines())


def _origin(address):
    """An origin that the factory's own login can reach, without what may be a secret in it; None for any other."""
    found = (re.fullmatch(r'https://(?:[^/@]*@)?([A-Za-z0-9.-]+(?::[0-9]+)?/[^?#\s]+)(?:[?#].*)?', address)
             or re.fullmatch(r'(?:ssh://)?(?:[^/@]*@)?(github\.com(?::[0-9]+/|[:/])[^?#\s]+)(?:[?#].*)?', address))
    if not found:
        return None
    return f"https://{re.sub(r'^github[.]com(?::[0-9]+/|:)', 'github.com/', found[1])}"


def _place(root):
    """The branch that is checked out, None if none is, and its commit."""
    # `--short` would add to the name of a branch that is also a tag's.
    return (_read(root, 'symbolic-ref', '--quiet', 'HEAD', check=False).removeprefix('refs/heads/'),
            _read(root, 'rev-parse', '--verify', '--quiet', 'HEAD', check=False))


def inspect(path):
    """What travels of a checkout, or why it cannot. Nothing is written."""
    root = Path(path).expanduser().resolve()
    if not root.is_dir() or checkout.text(root, 'rev-parse', '--is-inside-work-tree', check=False) != 'true':
        raise Refused(f'{root} is not the checkout of a Git project')
    if Path(_read(root, 'rev-parse', '--show-toplevel')) != root:
        raise Refused(f"{root} is inside a project; give the project's own folder, {_read(root, 'rev-parse', '--show-toplevel')}")
    if _read(root, 'rev-parse', '--is-shallow-repository') != 'false':
        raise Refused(f'{root} has only part of its history (a shallow clone). Use `git fetch --unshallow` there first')
    if _setting(root, 'extensions.partialClone') or _read(root, 'config', '--get-regexp', r'^remote\..*\.promisor$', check=False):
        raise Refused(f'{root} is a partial clone, which lacks objects. Bring a complete clone')
    branch, head = _place(root)
    if not branch or not head:
        raise Refused(f'{root} has no branch with a commit checked out; check one out first')
    folder = root.name
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9._-]*', folder):
        raise Refused(f'{ascii(folder)} cannot be the name of the folder in the factory: use letters, digits, dots, hyphens and underscores')
    top = _listed(root, 'ls-tree', '-z', '--name-only', head)
    text = ('package.json', '.nvmrc', '.node-version')
    files = {name: _read(root, 'cat-file', 'blob', f'{head}:{name}') if name in text else ''
             for name in top if name in (*text, *toolchain.LOCKS, 'factory.json')}
    return SimpleNamespace(root=root, folder=folder, branch=branch, head=head, files=files, references=_references(root),
                           common=Path(_read(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')))


def _require_same(project):
    """Refuse a checkout that moved since inspect() saw it: what was read of it, and any image made for it, is of that commit."""
    if (_place(project.root), _references(project.root)) != ((project.branch, project.head), project.references):
        raise Refused(f'{project.root} changed while it was brought: another branch or commit is there now. Repeat this once nobody works there')


def _some(names):
    names = [ascii(str(name))[1:-1] for name in names]
    return ', '.join(names[:NAMES]) + (f' and {len(names) - NAMES} more' if len(names) > NAMES else '')


def _stays(project):
    """Lines about what does not travel, by name and without contents."""
    lines = []
    for tree in checkout.worktrees(project.root):
        listed = _listed(tree, 'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all', '--ignore-submodules=all')
        changed = [line[3:] for line in listed]
        if changed:
            lines.append(f'not committed in {tree}: {_some(changed)}')
        hidden = [line[2:] for line in _listed(tree, 'ls-files', '-v', '-z') if line[0].islower() or line[0] == 'S']
        if hidden:
            lines.append(f'files that Git was told not to watch in {tree}, whose changes it does not show: {_some(hidden)}')
        if not _read(tree, 'symbolic-ref', '--quiet', 'HEAD', check=False):
            alone = _read(tree, 'rev-list', '--count', 'HEAD', '--not', '--branches', '--tags', check=False)
            if alone not in ('', '0'):
                lines.append(f'{alone} commits that only the detached worktree {tree} holds')
        left = _listed(tree, 'ls-files', '-z', '--others', '--ignored', '--exclude-standard', '--directory')
        if left:  # Files first: a folder is seldom one that somebody has to copy.
            lines.append(f'ignored files and folders in {tree}: {_some(sorted(left, key=lambda name: (name.endswith("/"), name)))}')
    stashes = _read(project.root, 'rev-list', '--walk-reflogs', '--count', 'refs/stash', '--', check=False)
    if stashes not in ('', '0'):
        lines.append(f'{stashes} stashes')
    others = [name for name in _read(project.root, 'for-each-ref', '--format=%(refname)').splitlines()
              if not name.startswith(('refs/heads/', 'refs/tags/', 'refs/remotes/')) and name != 'refs/stash']
    if others:
        lines.append(f'references that are no branch and no tag, such as notes: {_some(others)}')
    modules = [line.split('\t', 1)[1] for line in _listed(project.root, 'ls-tree', '-r', '-z', project.head)
               if line.startswith('160000')]
    if modules:
        lines.append(f'the contents of submodules: {_some(modules)}')
    if b'filter=lfs' in checkout.git(project.root, 'grep', '-h', 'filter=lfs', 'HEAD', '--', '.gitattributes', '**/.gitattributes', check=False):
        lines.append('the contents of files that Git LFS keeps')
    hooks = [path.name for path in sorted((project.common / 'hooks').glob('*')) if not path.name.endswith('.sample')]
    lines.append('the local configuration of Git' + (f' and its hooks: {_some(hooks)}' if hooks else ''))
    return lines


def _unpublished(project):
    """The branches with commits that no remote had when this checkout last saw it."""
    branches = [line.split(' ', 1)[1].removeprefix('refs/heads/') for line in project.references if ' refs/heads/' in line]
    counts = {name: _read(project.root, 'rev-list', '--count', f'refs/heads/{name}', '--not', '--remotes') for name in branches}
    return [f'{name} ({count} commits)' for name, count in counts.items() if count != '0']


# Moving it

def _bundle(project, container):
    """Send every branch and tag, and have the factory say which it got."""
    command = _command(container, STAGE, project.folder, _read(project.root, 'rev-parse', '--show-object-format'))
    names = tempfile.TemporaryFile()  # Their full names: with `--branches --tags` Git leaves out a branch and a tag of the same name.
    names.write(''.join(f'{line.split(" ", 1)[1]}\n' for line in project.references).encode(errors='surrogateescape'))
    names.seek(0)
    with names, subprocess.Popen(['git', '-C', str(project.root), *checkout.SAFE, 'bundle', 'create', '--quiet', '-', '--stdin'],
                                 stdin=names, stdout=subprocess.PIPE, env=checkout.environment()) as made:
        with subprocess.Popen(command, stdin=made.stdout, stdout=subprocess.PIPE) as received:
            made.stdout.close()
            try:
                listed, _ = received.communicate()
            except BaseException:
                made.terminate()
                received.terminate()
                raise
    if made.returncode or received.returncode:
        raise Refused('the history could not be copied; see the error above')
    if sorted(listed.decode(errors='surrogateescape').split('\n')[:-1]) != project.references:
        raise Refused('a branch or a tag moved while it was brought. Repeat this once nobody works there')


def _fetch_origin(container, project):
    """Lines about the remote, as the factory sees it."""
    address = _setting(project.root, 'remote.origin.url')
    if not address:
        return ['it has no origin, so nothing can be pushed']
    reachable = _origin(address)
    if not reachable:
        return ["its origin is not HTTPS or GitHub, so the factory's login cannot use it, and it was not set"]
    try:
        default, *missing = _inside(container, ORIGIN, project.folder, reachable).splitlines()
    except Refused:
        return [f'origin is {reachable}, but the factory could not read it. The history is whole. Which branches it lacks, and which is '
                'its default branch, is not known: use `git fetch` and `git remote set-head origin --auto` there before a run starts']
    return [f'origin is {reachable}, whose default branch is {default.removeprefix("origin/")}',
            *(f'origin lacks {count} commits of {name}, which exist only there and here'
              for name, count in (line.rsplit(' ', 1) for line in missing))]


def bring(name, project):
    """Bring a project as inspect() saw it. One that changed since is refused."""
    with _alone():
        _require_same(project)
        return _move(name, project)


def _move(name, project):
    container, _ = factory_of(name)
    unpublished = _unpublished(project)
    print(f'It takes every branch and tag of {project.root}, with {project.branch} checked out'
          + (f'. Not on a remote when it was last seen: {_some(unpublished)}' if unpublished else ''))
    print('\n'.join(['It does not take:', *(f'  {line}' for line in _stays(project))]), flush=True)
    try:
        _bundle(project, container)
        _inside(container, CHECKOUT, project.folder, project.branch)
        exclude = project.common / 'info/exclude'
        _inside(container, EXCLUDE, project.folder, input=exclude.read_bytes() if exclude.is_file() and not exclude.is_symlink() else b'')
        remote = _fetch_origin(container, project)
        _require_same(project)
        with ignoring():
            _inside(container, PUBLISH, project.folder)
    finally:
        with ignoring():
            _inside(container, DISCARD, project.folder)
    settings = [] if 'factory.json' in project.files else [
        f'it has no factory.json on {project.branch}, which the factory needs before it builds a ticket (handbook/factory-json.md)']
    return '\n'.join([f'{project.folder} is in {name}, at {WORK}/{project.folder}', *remote, *settings, *filter(None, [goes_on(container)])])
