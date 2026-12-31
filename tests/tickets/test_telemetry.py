"""What reaches Langfuse about a ticket, and what happens when it does not answer (ADR-057)."""
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import unittest
from urllib.request import Request, urlopen

from factory.telemetry import destination, top
from support.ticket_play import Play

HELD = ('export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=%s\nexport OTEL_EXPORTER_OTLP_TRACES_HEADERS='
        'Authorization=Basic%%20a2V5cw==,x-langfuse-ingestion-version=4\n')


class TelemetryTest(Play):
    def setUp(self):
        super().setUp()
        self.got, self.answers = [], []

        class Langfuse(BaseHTTPRequestHandler):
            def do_POST(request):
                body = request.rfile.read(int(request.headers['Content-Length']))
                self.got.append((dict(request.headers), body))
                request.send_response(self.answers.pop(0) if self.answers else 200)
                request.end_headers()

            def log_message(request, *_):
                pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Langfuse)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.held = self.root / 'telemetry.env'
        self.held.write_text(HELD % f'http://127.0.0.1:{self.server.server_port}/api/public/otel/v1/traces')

    def spans(self):
        return [(headers, span, {one['key']: one['value']['stringValue'] for one in span['attributes']})
                for headers, body in self.got if headers['Content-Type'] == 'application/json'
                for span in json.loads(body)['resourceSpans'][0]['scopeSpans'][0]['spans']]

    def test_a_run_is_one_trace_with_a_part_for_every_message(self):
        ticket = self.play()
        trace, spans = ticket.record.state['run'], self.spans()
        self.assertEqual({span['traceId'] for _, span, _ in spans}, {trace})
        self.assertEqual({headers['Authorization'] for headers, _, _ in spans}, {'Basic a2V5cw=='})
        head, *parts = [span for _, span, _ in spans]
        self.assertEqual((head['name'], head['spanId'], 'parentSpanId' in head), ('TOY-T-001', top(trace), False))
        self.assertEqual(sorted(part['name'].split(':')[0] for part in parts), sorted(self.calls))
        self.assertEqual({part['parentSpanId'] for part in parts}, {top(trace)})
        design = next(about for _, span, about in spans if span['name'] == 'design.1: architect')
        self.assertEqual((design['langfuse.observation.output'], design['langfuse.trace.metadata.ticket'],
                          design['langfuse.observation.metadata.out']), ('READY', 'TOY-T-001', '5'))
        self.assertEqual(design['langfuse.observation.input'], self.told['design.1'])
        self.play()
        self.assertEqual([span['name'] for _, span, _ in self.spans()].count('TOY-T-001'), 1)

    def test_an_agent_reports_to_the_program_and_never_sees_the_key(self):
        telemetry = self.ticket().telemetry
        part = telemetry.begin('ab' * 16, 'build.1', 'builder', {'harness': 'omp', 'model': 'a/b, c'})
        self.assertNotIn('a2V5cw', json.dumps(part.env))
        self.assertEqual(part.env['TRACEPARENT'], f'00-{"ab" * 16}-{part.id}-01')
        self.assertIn('factory.step=build.1,factory.agent=builder,factory.model=a%2Fb%2C%20c', part.env['OTEL_RESOURCE_ATTRIBUTES'])
        address, body = part.env['OTEL_EXPORTER_OTLP_TRACES_ENDPOINT'], gzip.compress(b'spans')
        kind = {'Content-Type': 'application/x-protobuf', 'Content-Encoding': 'gzip'}
        for data in (body, iter([body[:5], body[5:]])):  # The second goes in chunks, without its length.
            self.assertEqual(urlopen(Request(address, data, kind)).status, 200)
        telemetry.close()
        self.assertEqual([body for _, body in self.got], [body, body])
        for headers, _ in self.got:
            self.assertEqual((headers['Authorization'], headers['Content-Encoding']), ('Basic a2V5cw==', 'gzip'))

    def test_what_claude_code_reports_goes_below_its_part_whatever_trace_it_begins(self):
        telemetry, trace = self.ticket().telemetry, 'ab' * 16
        part = telemetry.begin(trace, 'review.1', 'red', {'harness': 'claude', 'model': 'm'})
        self.assertEqual(part.env['OTEL_EXPORTER_OTLP_TRACES_PROTOCOL'], 'http/json')
        spans = [{'name': 'turn', 'traceId': 'cd' * 16, 'spanId': '1' * 16}, {'name': 'call', 'traceId': 'cd' * 16, 'spanId': '2' * 16, 'parentSpanId': '1' * 16}]
        for body in (json.dumps({'resourceSpans': [{'scopeSpans': [{'spans': spans}]}]}), '{"resourceSpans": 5}'):
            urlopen(Request(part.env['OTEL_EXPORTER_OTLP_TRACES_ENDPOINT'], body.encode(), {'Content-Type': 'application/json'})).close()
        telemetry.close()
        sent = json.loads(self.got[0][1])['resourceSpans'][0]['scopeSpans'][0]['spans']
        self.assertEqual([(span['traceId'], span['parentSpanId']) for span in sent], [(trace, part.id), (trace, '1' * 16)])
        self.assertEqual(self.got[1][1], b'{"resourceSpans": 5}')  # What the program cannot read arrives as it is.

    def test_what_does_not_arrive_is_counted_and_the_ticket_goes_on(self):
        self.answers = [200, 401]
        ticket = self.play()
        self.assertEqual((ticket.record.stands()[0], ticket.status()['missing_in_langfuse']), ('finished', 1))
        self.assertIn('1 of their reports did not arrive', (ticket.record.folder / 'report.md').read_text())

    def test_a_ticket_without_langfuse_reports_nothing(self):
        self.held.unlink()
        ticket = self.play()
        self.assertEqual((ticket.telemetry.relay, ticket.status()['missing_in_langfuse']), (None, 0))
        self.assertEqual(ticket.telemetry.env('claude', {}), {})
        self.held.write_text('export SOMETHING=else')
        self.assertIsNone(destination(self.held))


if __name__ == '__main__':
    unittest.main()
