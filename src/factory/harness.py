"""How a message reaches an agent on each harness, what it does with it, and what its answer cost.

Without a pane an agent is a process that ends when it is done, and what it prints says what it is doing. In a pane it is the
harness as a person uses it, and it reports its turns itself (ADR-061). Nothing has to watch a screen."""
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
import re
import shlex
import time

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
    harness: str = ''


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


def claude_options(message, *sees):
    if message.write:
        raise Trouble('an agent on Claude Code only reads here; give the seats that write the harness omp')
    tools = ['Read', 'Grep', 'Glob']
    options = ['--model', message.model, '--effort', message.effort, '--restricted', '--tools', ','.join(tools), '--allowedTools', *tools]
    for folder in (*message.sees, *sees):
        options += ['--add-dir', str(folder)]
    return options


def claude(message, place):
    """Claude Code. It only reads here, with none of the user's own settings or tools."""
    known = LiveClaude.known(message, place)
    if message.copy:
        session = ['--resume', message.session, '--fork-session'] if known else []
    else:
        session = ['--resume' if known else '--session-id', message.session]
    heard = HeardClaude(message.show)
    command = ['claude', '-p', *claude_options(message), '--verbose', '--output-format', 'stream-json', *session]
    done = place.follow(shlex.join(command), message.cwd, heard, given=message.text, minutes=message.minutes, env={**message.env, **claude_login()})
    if done.code in (124, 137):
        raise Trouble(f'{message.model} did not end after {message.minutes} minutes')
    return said(done, heard)


OMP_WRITES, OMP_READS = '--tools read,edit,write,bash,grep,glob,eval,wait,todo', '--tools read,grep,glob'
# Linux takes no single argument above 128 KiB, so a longer text stays a file.
TASK = 'if [ "$(stat -c %s "$file")" -lt 120000 ]; then task=$(cat "$file"); else task={}; fi'


def omp_options(message, place):
    if message.copy or message.sees:
        raise Trouble('the orchestrator needs the harness claude')
    if place.run(f'pgrep -f "[o]mp .*{message.session}"', '/').code == 0:
        raise Trouble(f'{message.model} still works from an earlier start; let it end first')
    return (f'{"--resume" if LiveOmp.known(message, place) else "--session-id"}={message.session} --model {shlex.quote(message.model)} '
            f'--thinking {shlex.quote(message.effort)} {OMP_WRITES if message.write else OMP_READS}')


def omp(message, place):
    options, heard, task = omp_options(message, place), HeardOmp(message.show), TASK.format('"@$file"')
    done = place.follow(f'file=$(mktemp --suffix=.md) && trap \'rm -f "$file"\' EXIT && cat > "$file" && {task} && '
                        f'omp -p --mode json --no-tools {"--auto-approve --wait-async " if message.write else ""}'
                        f'--max-time {message.minutes * 60}s {options} "$task"',
                        message.cwd, heard, given=message.text, minutes=message.minutes + 3, env=message.env)
    return said(done, heard)


def start(folder, by_name, command):
    """The command with the message that is in the folder; by_name tells the agent to read it there itself."""
    return f'file={shlex.quote(f"{folder}/message.md")}; {TASK.format(by_name)}; {command} "$task"'


class LiveClaude:
    """Claude Code in a pane. Its hooks report."""

    @staticmethod
    def known(message, _):
        return any(Path.home().glob(f'.claude/projects/*/{message.session}.jsonl'))

    @staticmethod
    def login():
        """Only the place of the token is in the file that the pane runs."""
        return '\n'.join(f"export {name}=$(awk 'NF {{ print $1; exit }}' ~/.config/software-factory/claude.token)" for name in claude_login())

    @classmethod
    def command(cls, message, folder, place):
        hook = [{'hooks': [{'type': 'command', 'command': f'{{ cat; echo; }} >> {shlex.quote(f"{folder}/signals")}'}]}]
        settings = json.dumps({'hooks': {name: hook for name in ('UserPromptSubmit', 'Stop', 'StopFailure', 'Interrupt')}})
        options = [*claude_options(message, folder), '--strict-mcp-config', '--permission-mode', 'dontAsk', '--settings', settings,
                   '--resume' if cls.known(message, place) else '--session-id', message.session]
        return start(folder, '"Read all of $file and do what it says."', f'export DISABLE_AUTOUPDATER=1 CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION=false; exec claude {shlex.join(options)}')

    @classmethod
    def event(cls, line, room):
        kind, text = line.get('hook_event_name'), line.get('last_assistant_message') or ''
        if kind == 'UserPromptSubmit':
            if 'asked' in room.counted:
                return {'kind': 'told', 'text': line.get('prompt') or ''}
            room.counted.add('asked')  # The message of the program.
            return None
        used = {}
        with suppress(OSError, LookupError, TypeError, AttributeError):  # A count that fails must not cost the answer.
            used = cls.used(line, text, room)
        return {'kind': 'ended', 'text': text, 'stopped': kind == 'Interrupt', 'used': used,
                'fault': f'{line.get("error")}: {text}' if kind == 'StopFailure' else ''}

    @staticmethod
    def used(line, text, room):
        """What the turn cost, from the conversation that Claude Code keeps, where its last words can come a little later. It
        repeats what a message used for each part of it."""
        found = {}
        for _ in range(10):
            kept = Path(line.get('transcript_path') or '/none')
            for one in kept.read_text(errors='replace').splitlines() if kept.is_file() else ():
                with suppress(ValueError, KeyError, TypeError):
                    entry = json.loads(one)
                    if entry['type'] == 'assistant' and datetime.fromisoformat(entry['timestamp']).timestamp() >= room.began:
                        found.setdefault(entry['message']['id'], []).append(entry['message'])
            if not text or any(text.strip()[-60:] in str(part.get('text')) for ones in found.values() for one in ones for part in one['content']):
                break
            time.sleep(0.2)
        new = [ones[-1]['usage'] for name, ones in found.items() if name not in room.counted]
        room.counted.update(found)
        return {'calls': len(new), 'out': sum(use.get('output_tokens') or 0 for use in new),
                'new': sum((use.get('input_tokens') or 0) + (use.get('cache_creation_input_tokens') or 0) for use in new),
                'reread': sum(use.get('cache_read_input_tokens') or 0 for use in new)}


class LiveOmp:
    """OMP in a pane. An extension of the factory reports."""

    @staticmethod
    def known(message, place):
        return place.run(f'compgen -G "$HOME/.omp/agent/sessions/*/*{message.session}*.jsonl"', '/').code == 0

    @staticmethod
    def login():
        return ''

    @staticmethod
    def command(message, folder, place):
        signals = Path(__file__).with_name('signals.ts')
        # Without a name that some server has, OMP would start those that the project names, for a reader as the factory's own user.
        return start(folder, '"@$file"', f'exec omp --auto-approve --no-lsp --only-mcp=none {omp_options(message, place)} '
                                         f'--trusted-extension {shlex.quote(str(signals))}')

    @staticmethod
    def event(line, _):
        """Another user writes it, so nothing in it is taken for granted."""
        if line['kind'] == 'told':
            return {'kind': 'told', 'text': str(line['text'])}
        return {'kind': 'ended', 'text': str(line['text']), 'fault': str(line['fault']), 'stopped': bool(line['stopped']),
                'used': {name: int(count) for name, count in line['used'].items()}} if line['kind'] == 'ended' else None


HARNESSES = {'claude': claude, 'omp': omp}
LIVE = {'claude': LiveClaude, 'omp': LiveOmp}
