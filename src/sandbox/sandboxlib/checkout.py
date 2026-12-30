"""Reading a checkout of this machine with Git. Nothing of the project runs, and nothing is written or fetched."""
import os
from pathlib import Path
import subprocess

SAFE = ('-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.untrackedCache=false')
QUIET = dict(GIT_OPTIONAL_LOCKS='0', GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1', LC_ALL='C')


class Unreadable(Exception):
    pass


def environment():
    return {**{name: value for name, value in os.environ.items() if not name.startswith('GIT_')}, **QUIET}


def git(root, *args, check=True):
    """What a Git command that only reads prints, as bytes."""
    done = subprocess.run(['git', '-C', str(root), *SAFE, *args], capture_output=True, env=environment())
    if check and done.returncode:
        raise Unreadable(f'git {args[0]} failed in {root}: {done.stderr.decode(errors="replace").strip()}')
    return b'' if done.returncode else done.stdout


def text(root, *args, **options):
    return git(root, *args, **options).decode(errors='surrogateescape').strip()


def worktrees(root):
    """The folders of a repository's worktrees, the main one first, that still exist."""
    listed = git(root, 'worktree', 'list', '--porcelain', '-z').decode(errors='surrogateescape').split('\0')
    return [path for path in (Path(line[9:]) for line in listed if line.startswith('worktree ')) if path.is_dir()]
