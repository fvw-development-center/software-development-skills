"""How a message reaches an agent on each harness, what it does with it, and what its answer cost.

An agent is a process that ends when it is done, so nothing has to watch a screen or ask in between. What it prints says
what it is doing, for whoever wants to watch."""
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import shlex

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
    env: dict = field(default_factory=dict)
    show: callable = lambda line: None  # gets plain lines of what the agent does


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


def plain(text):
    """Text for a terminal, without what a terminal obeys."""
    return ''.join(one for one in text if one.isprintable() or one in '\n\t')


def brief(name, given):
    """A tool that an agent uses, in one line."""
    words = ' '.join(str(value) for value in given.values()) if isinstance(given, dict) else str(given or '')
    return f'> {name} {" ".join(words.split())}'[:200]


class Heard:
    """What an agent prints while it works, one JSON object on each line: its last words, what it used, and what broke."""

    def __init__(self, show):
        self.text, self.fault, self.used = '', '', {'calls': 0, 'out': 0, 'new': 0, 'reread': 0}
        self.show = lambda text: show(plain(text)) if text.strip() else None

    def __call__(self, line):
        try:
            event = json.loads(line)
            self.event(event.get('type'), event)
        except (ValueError, LookupError, AttributeError, TypeError):  # Something else that was printed there.
            return

    def count(self, **used):
        for name, value in used.items():
            self.used[name] += value or 0


class HeardClaude(Heard):
    def event(self, kind, event):
        if kind == 'assistant':
            for part in event['message'].get('content') or []:
                self.show(part['text'] if part.get('type') == 'text' else
                          brief(part['name'], part.get('input')) if part.get('type') == 'tool_use' else '')
        elif kind == 'result':
            use = event.get('usage') or {}
            self.text = str(event.get('result') or '')
            self.fault = event.get('is_error') and (self.text or 'Claude Code ended with an error')
            self.count(calls=event.get('num_turns') or 1, out=use.get('output_tokens'), reread=use.get('cache_read_input_tokens'),
                       new=(use.get('input_tokens') or 0) + (use.get('cache_creation_input_tokens') or 0))


class HeardOmp(Heard):
    def event(self, kind, event):
        if kind == 'message_end' and event['message'].get('role') == 'assistant':
            message, use = event['message'], event['message'].get('usage') or {}
            self.count(calls=1, out=use.get('output'), new=(use.get('input') or 0) + (use.get('cacheWrite') or 0),
                       reread=use.get('cacheRead'))
            self.text = '\n'.join(part['text'] for part in message.get('content') or [] if part.get('type') == 'text')
            self.fault = message.get('errorMessage') or ('it was cut off' if message.get('stopReason') in ('error', 'aborted') else '')
            self.show(self.text or self.fault)
        elif kind == 'tool_execution_start':
            self.show(brief(event.get('toolName'), event.get('args')))


def said(done, heard):
    return Said(done.code or int(bool(heard.fault)), heard.text, f'{done.err}\n{heard.fault or ""}'.strip(), heard.used)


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
    heard = HeardClaude(message.show)
    done = place.follow(shlex.join([*command, '--verbose', '--output-format', 'stream-json', *session]), message.cwd, heard,
                        given=message.text, minutes=message.minutes, env={**message.env, **claude_login()})
    if done.code in (124, 137):
        raise Trouble(f'{message.model} did not end after {message.minutes} minutes')
    return said(done, heard)


OMP_WRITES = '--auto-approve --wait-async --no-tools --tools read,edit,write,bash,grep,glob,eval,wait,todo'
OMP_READS = '--no-tools --tools read,grep,glob'


def omp(message, place):
    if message.copy or message.sees:
        raise Trouble('the orchestrator needs the harness claude')
    if place.run(f'pgrep -f "[o]mp -p .*{message.session}"', '/').code == 0:
        raise Trouble(f'{message.model} still works from an earlier start; let it end first')
    known = place.run(f'compgen -G "$HOME/.omp/agent/sessions/*/*{message.session}*.jsonl"', '/').code == 0
    session, heard = f'--resume={message.session}' if known else f'--session-id={message.session}', HeardOmp(message.show)
    # Linux takes no single argument above 128 KiB, so a longer text goes as a file.
    done = place.follow('file=$(mktemp --suffix=.md) && trap \'rm -f "$file"\' EXIT && cat > "$file" && '
                        'if [ "$(stat -c %s "$file")" -lt 120000 ]; then task=$(cat "$file"); else task="@$file"; fi && '
                        f'omp -p --mode json {session} --model {shlex.quote(message.model)} --thinking {shlex.quote(message.effort)} '
                        f'--max-time {message.minutes * 60}s {OMP_WRITES if message.write else OMP_READS} "$task"',
                        message.cwd, heard, given=message.text, minutes=message.minutes + 3, env=message.env)
    return said(done, heard)


HARNESSES = {'claude': claude, 'omp': omp}
