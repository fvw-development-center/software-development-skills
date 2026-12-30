"""How a message reaches an agent on each harness, and what its answer cost.

An agent is a process that ends when it is done, so nothing has to watch a screen or ask in between."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

from .record import Trouble


@dataclass
class Message:
    step: str
    seat: str
    model: str
    effort: str
    session: str                # its id
    text: str
    cwd: str
    minutes: int
    write: bool = False         # whether the agent may change files and run commands
    sees: tuple = ()            # further folders it may read
    copy: bool = False          # answer from a copy of the conversation, which stays as it is


@dataclass
class Said:
    code: int
    text: str
    err: str
    used: dict = field(default_factory=dict)


def parsed(text):
    """The JSON object in an answer, also when the agent put words or a code fence around it."""
    text = text or ''
    for start in [m.start() for m in re.finditer(r'\{', text)][:20]:
        try:
            value, _ = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def claude_login():
    """The token that a factory in a container has of its own (ADR-042); elsewhere Claude Code uses its own login."""
    held = Path.home() / '.config/software-factory/claude.token'
    return {'CLAUDE_CODE_OAUTH_TOKEN': held.read_text().split()[0]} if held.is_file() else {}


def claude(message, place):
    """Claude Code. It only reads here, with none of the user's own settings or tools."""
    if message.write:
        raise Trouble('an agent on Claude Code only reads here; give the seats that write the harness omp')
    known = any(Path.home().glob(f'.claude/projects/*/{message.session}.jsonl'))
    if message.copy:
        session = ['--resume', message.session, '--fork-session'] if known else []
    else:
        session = ['--resume' if known else '--session-id', message.session]
    tools = ['Read', 'Grep', 'Glob']
    command = ['claude', '-p', '--model', message.model, '--effort', message.effort, '--restricted',
               '--tools', ','.join(tools), '--allowedTools', *tools]
    for folder in message.sees:
        command += ['--add-dir', str(folder)]
    try:
        done = subprocess.run([*command, '--output-format', 'json', *session], input=message.text, text=True,
                              capture_output=True, cwd=message.cwd, timeout=message.minutes * 60,
                              env={**os.environ, **claude_login()})
    except subprocess.TimeoutExpired:
        raise Trouble(f'{message.model} did not end after {message.minutes} minutes') from None
    answer = parsed(done.stdout) or {}
    use = answer.get('usage') or {}
    return Said(done.returncode or int(bool(answer.get('is_error'))), str(answer.get('result') or ''), done.stderr, {
        'calls': answer.get('num_turns') or 1, 'out': use.get('output_tokens') or 0,
        'new': (use.get('input_tokens') or 0) + (use.get('cache_creation_input_tokens') or 0),
        'reread': use.get('cache_read_input_tokens') or 0})


# Adds up what a session of OMP used so far. It runs where the session is, which may be another user's home.
OMP_USED = r'''
import json, pathlib, sys
used = dict(calls=0, out=0, new=0, reread=0)
paths = list(pathlib.Path.home().glob(f'.omp/agent/sessions/*/*{sys.argv[1]}*.jsonl'))
for path in paths:
    for line in open(path, errors='replace'):
        if '"usage"' not in line:
            continue
        try:
            use = (json.loads(line).get('message') or {}).get('usage') or {}
        except ValueError:
            continue
        used['calls'] += 1
        used['out'] += use.get('output') or 0
        used['new'] += (use.get('input') or 0) + (use.get('cacheWrite') or 0)
        used['reread'] += use.get('cacheRead') or 0
print(json.dumps({'known': bool(paths), 'used': used}))
'''
OMP_WRITES = '--auto-approve --wait-async --no-tools --tools read,edit,write,bash,grep,glob,eval,wait,todo'
OMP_READS = '--no-tools --tools read,grep,glob'


def omp(message, place):
    if message.copy or message.sees:
        raise Trouble('the orchestrator needs the harness claude')

    def session_now():
        return parsed(place.run(f'python3 - {message.session}', '/', given=OMP_USED, check=True).out)

    if place.run(f'pgrep -f "[o]mp -p .*{message.session}"', '/').code == 0:
        raise Trouble(f'{message.model} still works from an earlier start; let it end first')
    before = session_now()
    session = f'--resume={message.session}' if before['known'] else f'--session-id={message.session}'
    # Linux takes no single argument above 128 KiB, so a longer text goes as a file.
    done = place.run('file=$(mktemp --suffix=.md) && trap \'rm -f "$file"\' EXIT && cat > "$file" && '
                     'if [ "$(stat -c %s "$file")" -lt 120000 ]; then task=$(cat "$file"); else task="@$file"; fi && '
                     f'omp -p {session} --model {shlex.quote(message.model)} --thinking {shlex.quote(message.effort)} '
                     f'--max-time {message.minutes * 60}s {OMP_WRITES if message.write else OMP_READS} "$task"',
                     message.cwd, given=message.text, minutes=message.minutes + 3)
    after = session_now()['used']
    return Said(done.code, done.out, done.err, {key: after[key] - before['used'][key] for key in after})


HARNESSES = {'claude': claude, 'omp': omp}
