"""What the agents do, sent to the Langfuse of this machine (ADR-057).

The agents send it to a relay in this program, and only the relay knows the factory's key, so whoever writes the code never
holds it. A run is one trace, with a part for every message to an agent; what the agent reports by itself goes below that part.
Nothing here can hold a ticket up: what does not arrive is counted."""
from contextlib import suppress
from dataclasses import dataclass, field
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import queue
import shlex
import threading
import time
from urllib.error import HTTPError
from urllib.parse import quote, unquote
from urllib.request import ProxyHandler, Request, build_opener

FILE = 'telemetry.env'          # beside the runs; `factory-sandbox telemetry` writes it
MOST = 64 * 2**20               # bytes that wait while Langfuse does not answer
PLAIN = {'OTEL_SDK_DISABLED': 'false', 'OTEL_TRACES_EXPORTER': 'otlp', 'OTEL_TRACES_SAMPLER': 'always_on',
         'OTEL_EXPORTER_OTLP_TRACES_PROTOCOL': 'http/protobuf', 'OTEL_LOGS_EXPORTER': 'none', 'OTEL_METRICS_EXPORTER': 'none',
         'OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT': 'full'}
CLAUDE = {'CLAUDE_CODE_ENABLE_TELEMETRY': '1', 'CLAUDE_CODE_ENHANCED_TELEMETRY_BETA': '1', 'OTEL_LOG_USER_PROMPTS': '1',
          'OTEL_LOG_TOOL_DETAILS': '1'}


def destination(path):
    """Where the traces go and with which headers, or None without a file that says so."""
    try:
        held = dict(word.split('=', 1) for word in shlex.split(path.read_text(), comments=True) if '=' in word)
        headers = dict(part.split('=', 1) for part in held['OTEL_EXPORTER_OTLP_TRACES_HEADERS'].split(','))
        return held['OTEL_EXPORTER_OTLP_TRACES_ENDPOINT'], {name: unquote(value) for name, value in headers.items()}
    except (OSError, ValueError, KeyError):
        return None


def placed(body, trace=None, above=None):
    """What an agent reports, below its part of the trace. Claude Code in a pane does not take TRACEPARENT, so its part is in the
    address that it sends to."""
    if not trace:
        return body
    try:
        sent = json.loads(body)
        for span in [span for one in sent['resourceSpans'] for scope in one['scopeSpans'] for span in scope['spans']]:
            span.update(traceId=trace, parentSpanId=span.get('parentSpanId') or above)
        return json.dumps(sent).encode()
    except (KeyError, TypeError, ValueError):
        return body


class Relay:
    """Takes what the agents send, answers them at once, and passes it on with the key."""

    def __init__(self, url, headers):
        self.url, self.headers = url, headers
        self.lost, self.waiting, self.down = 0, 0, False
        self.lock, self.queue, self.closing = threading.Lock(), queue.Queue(), threading.Event()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), self._handler())
        self.server.daemon_threads = True
        self.address = f'http://127.0.0.1:{self.server.server_port}/v1/traces'
        self.worker = threading.Thread(target=self._pass_on, daemon=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.worker.start()

    def _handler(relay):  # noqa: N805 - inside the class below, self is the request.
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self._chunks() if self.headers.get('Transfer-Encoding', '').lower() == 'chunked' else \
                    self.rfile.read(int(self.headers.get('Content-Length') or 0))
                kept = {name: self.headers[name] for name in ('Content-Type', 'Content-Encoding') if self.headers[name]}
                if self.path.startswith('/v1/traces'):
                    relay.take(placed(body, *self.path.split('/')[3:]), kept)
                self.send_response(200)
                self.send_header('Content-Type', self.headers.get('Content-Type') or 'application/json')
                self.send_header('Content-Length', '0')
                self.end_headers()

            def _chunks(self):
                parts = []
                while size := int(self.rfile.readline().split(b';')[0] or b'0', 16):
                    parts.append(self.rfile.read(size))
                    self.rfile.readline()
                while self.rfile.readline().strip():
                    pass
                return b''.join(parts)

            def log_message(self, *_):
                pass
        return Handler

    def take(self, body, headers):
        with self.lock:
            if self.waiting + len(body) > MOST:
                self.lost += 1
                return
            self.waiting += len(body)
        self.queue.put((body, headers))

    def _pass_on(self):
        while (one := self.queue.get()) is not None:
            self.down = not self._arrives(*one)
            with self.lock:
                self.waiting -= len(one[0])
                self.lost += self.down

    def _arrives(self, body, headers):
        """Tried again only while Langfuse still answered the last time, so a queue does not wait long for one that is down."""
        for pause in (0,) if self.down else (0, 1, 3):
            self.closing.wait(pause)
            try:
                with build_opener(ProxyHandler({})).open(Request(self.url, body, {**self.headers, **headers}), timeout=10):
                    return True
            except HTTPError as answer:
                if answer.code < 500 and answer.code != 429:
                    return False
            except OSError:
                pass
        return False

    def close(self, seconds=20):
        self.server.shutdown()
        self.server.server_close()
        self.queue.put(None)
        self.worker.join(seconds)
        self.closing.set()
        if self.worker.is_alive():
            self.lost += max(self.queue.qsize(), 1)


@dataclass
class Part:
    """One message to an agent, as a part of the run's trace."""
    name: str
    env: dict = field(default_factory=dict)     # what the agent needs to send its own work below it
    id: str = ''
    began: int = 0
    about: dict = field(default_factory=dict)


class Telemetry:
    def __init__(self, folder, about):
        """about: what every part of it is marked with, such as the ticket."""
        self.folder, self.about, self.relay, self.looked = folder, about, None, False
        self.lock = threading.Lock()

    def _open(self):
        with self.lock:
            if not self.looked:
                self.looked = True
                with suppress(OSError):
                    held = destination(self.folder / FILE)
                    self.relay = Relay(*held) if held else None
            return self.relay

    def env(self, harness, about):
        """The settings with which an agent reports what it does."""
        relay = self._open()
        if not relay:
            return {}
        marks = {**{f'langfuse.trace.metadata.{name}': value for name, value in self.about.items()},
                 **{f'factory.{name}': value for name, value in about.items()}}
        return {**PLAIN, **(CLAUDE if harness == 'claude' else {}), 'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': relay.address,
                'OTEL_RESOURCE_ATTRIBUTES': ','.join(f'{name}={quote(str(value), safe="")}' for name, value in marks.items())}

    def begin(self, trace, step, seat, spec):
        about = {'step': step, 'agent': seat, 'model': spec['model'], 'harness': spec['harness']}
        part = Part(f'{step}: {seat}', self.env(spec['harness'], about), os.urandom(8).hex(), time.time_ns(), about)
        if part.env:
            part.env['TRACEPARENT'] = f'00-{trace}-{part.id}-01'
            if spec['harness'] == 'claude':
                part.env['OTEL_EXPORTER_OTLP_TRACES_PROTOCOL'] = 'http/json'
                part.env['OTEL_EXPORTER_OTLP_TRACES_ENDPOINT'] += f'/{trace}/{part.id}'
        return part

    def end(self, trace, part, given, said):
        """What the agent was asked and what it answered. What it used is on its own reports, and would count twice here."""
        self._send(trace, part.name, part.id, top(trace), part.began, {
            'langfuse.observation.type': 'agent', 'langfuse.observation.input': given, 'langfuse.observation.output': said.text,
            **({'langfuse.observation.level': 'ERROR', 'langfuse.observation.status_message': said.err[-500:]} if said.code else {}),
            **{f'langfuse.observation.metadata.{name}': str(value) for name, value in {**part.about, 'exit': said.code, **said.used}.items()}})

    def head(self, trace, name, title):
        """The top of the trace, which holds everything else."""
        self._send(trace, name, top(trace), None, time.time_ns(), {
            'langfuse.observation.type': 'span', 'langfuse.observation.input': title})

    def _send(self, trace, name, one, above, began, about):
        relay = self._open()
        if not relay:
            return
        marks = {'langfuse.trace.name': self.about.get('ticket', name), **about,
                 **{f'langfuse.trace.metadata.{key}': str(value) for key, value in self.about.items()}}
        span = {'traceId': trace, 'spanId': one, **({'parentSpanId': above} if above else {}), 'name': name, 'kind': 1,
                'startTimeUnixNano': str(began), 'endTimeUnixNano': str(time.time_ns()),
                'attributes': [{'key': key, 'value': {'stringValue': value}} for key, value in marks.items()]}
        scope = {'scope': {'name': 'software-factory'}, 'spans': [span]}
        body = {'resourceSpans': [{'resource': {'attributes': [
            {'key': 'service.name', 'value': {'stringValue': 'software-factory'}}]}, 'scopeSpans': [scope]}]}
        relay.take(json.dumps(body).encode(), {'Content-Type': 'application/json'})

    @property
    def lost(self):
        return self.relay.lost if self.relay else 0

    def close(self):
        if self.relay:
            self.relay.close()


def top(trace):
    """The id of a trace's top part. It follows from the trace, so a run that goes on later finds it again."""
    return hashlib.sha256(trace.encode()).hexdigest()[:16]
