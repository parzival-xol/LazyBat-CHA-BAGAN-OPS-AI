import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'starter'))
from adapters import BoundedHTTP, AdapterError, build_adapters, correlate

START, END = '2026-12-03T00:00:00Z', '2026-12-03T00:10:00Z'

class AdapterContracts(unittest.TestCase):
    def test_fixture_selectors_and_missing_time_are_honest(self):
        ports = build_adapters({}, {'metric_series': [
            {'name': 'requests', 'labels': {'service': 'api'}, 'timestamp': START},
            {'name': 'requests', 'labels': {'service': 'worker'}, 'timestamp': START}],
            'log_lines': [{'service': 'api', 'message': 'unknown time'}]})
        result = ports['metrics'].query('requests{service="api"}', START, END)
        self.assertEqual(len(result['records']), 1)
        self.assertIn('fixture:', result['query_link'])
        self.assertEqual(ports['logs'].query('{service="api"}', START, END)['records'], [])
        self.assertTrue(ports['logs'].query('{service="api"}', START, END)['gaps'])
        with self.assertRaises(ValueError):
            ports['metrics'].query('sum(requests)', START, END)

    def test_correlation_identifiers_orphan_and_missing_exemplar(self):
        result = correlate([{'id': 'm', 'exemplars': [{'labels': {'trace_id': 'missing'}}]}],
            [{'id': 'l', 'attributes': {'x-request-id': 'r'}}],
            [{'id': 'c', 'trace_id': 't', 'kind': 3, 'attributes': {'request_id': 'r'}}])
        self.assertEqual(result['joins'][0]['via'], 'request_id')
        self.assertTrue(any(g['reason'] == 'orphan_client_span' for g in result['gaps']))
        self.assertTrue(any(g['reason'] == 'exemplar_trace_missing' for g in result['gaps']))

    def test_live_contract_and_budget(self):
        seen = []
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(urlparse(self.path))
                body = {'status': 'success', 'data': {'result': []}}
                if '/api/search' in self.path:
                    body = {'traces': []}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            endpoint = 'http://127.0.0.1:' + str(server.server_port)
            ports = build_adapters({'telemetry': {k: {'adapter': 'live', 'endpoint': endpoint,
                'max_calls': 1} for k in ('metrics', 'logs', 'traces', 'changes')}})
            for key, query in [('metrics', 'up'), ('logs', '{service="api"}'), ('traces', '{}')]:
                result = ports[key].query(query, START, END)
                self.assertEqual(result['records'], [])
                self.assertIn(endpoint, result['query_link'])
                with self.assertRaises(AdapterError): ports[key].query(query, START, END)
            self.assertEqual(ports['changes'].list_changes(START, END), [])
            self.assertEqual([x.path for x in seen], ['/api/v1/query_range',
                '/loki/api/v1/query_range', '/api/search', '/changes'])
            self.assertEqual(parse_qs(seen[0].query)['query'], ['up'])
        finally:
            server.shutdown(); server.server_close(); thread.join()

    def test_response_limit_and_breaker(self):
        client = BoundedHTTP('http://localhost:1', max_bytes=10, retries=0, breaker_threshold=1)
        with self.assertRaises(AdapterError): client.request('/anything')
        with self.assertRaisesRegex(AdapterError, 'circuit'): client.request('/anything')


class PayloadContracts(unittest.TestCase):
    def serve(self, responses):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = urlparse(self.path).path
                body = responses[path]
                self.send_response(200); self.end_headers()
                self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return 'http://127.0.0.1:' + str(server.server_port)

    def test_live_payloads_exemplars_and_trace_fetch(self):
        from adapters import LiveQuery
        trace = 'a' * 32
        endpoint = self.serve({
            '/api/v1/query_range': {'status': 'success', 'data': {'result': [
                {'metric': {'__name__': 'requests', 'service_name': 'api'}, 'values': [[1, '2']]}]}},
            '/api/v1/query_exemplars': {'status': 'success', 'data': [
                {'seriesLabels': {'service_name': 'api'}, 'exemplars': [{'labels': {'trace_id': trace}}]}]},
            '/loki/api/v1/query_range': {'status': 'success', 'data': {'result': [
                {'stream': {'service_name': 'api'}, 'values': [['1796256000000000000', json.dumps({'trace_id': trace, 'x-request-id': 'r'})]]}]}},
            '/api/search': {'traces': [{'traceID': trace}]},
            '/api/traces/' + trace: {'batches': [{'resource': {'attributes': [
                {'key': 'service.name', 'value': {'stringValue': 'api'}}]}, 'scopeSpans': [{'spans': [
                    {'traceId': trace, 'spanId': 'b' * 16, 'kind': 3, 'startTimeUnixNano': '1796256000000000000', 'attributes': []}]}]}]}})
        metrics = LiveQuery('metrics', endpoint)
        self.assertEqual(metrics.query('requests', START, END)['records'][0]['service'], 'api')
        exemplars = metrics.exemplars('requests', START, END)['records']
        logs = LiveQuery('logs', endpoint).query('{}', START, END)['records']
        spans = LiveQuery('traces', endpoint).query('{}', START, END)['records']
        self.assertEqual(logs[0]['request_id'], 'r')
        result = correlate(exemplars, logs, spans)
        self.assertEqual({j['via'] for j in result['joins']}, {'trace_id', 'exemplar'})
        self.assertEqual(spans[0]['service'], 'api')

    def test_oversized_response_opens_breaker(self):
        endpoint = self.serve({'/large': b'x' * 100})
        http = BoundedHTTP(endpoint, max_bytes=10, breaker_threshold=1)
        with self.assertRaises(AdapterError): http.request('/large')
        self.assertEqual(http.calls, 1)
        with self.assertRaisesRegex(AdapterError, 'circuit'): http.request('/large')

    def test_bulkhead_and_bounded_window(self):
        http = BoundedHTTP('http://localhost:1', concurrency=1)
        http.bulkhead.acquire()
        try:
            with self.assertRaisesRegex(AdapterError, 'concurrency'): http.request('/x')
        finally: http.bulkhead.release()
        port = build_adapters({})['metrics']
        with self.assertRaises(ValueError): port.query('up', END, START)
        self.assertEqual(correlate([{}, {}], [], [], max_records=1)['gaps'][0]['reason'], 'correlation_limit')

    def test_otlp_fixture_query_and_counter_window(self):
        data = {'window': {'start': START, 'step_seconds': 60}, 'counters': [
            {'name': 'up', 'labels': {'service': 'api'}, 'values': [1, None, 3]}]}
        records = build_adapters({}, data)['metrics'].query('up', '2026-12-03T00:01:00Z', '2026-12-03T00:02:00Z')['records']
        self.assertEqual(records[0]['values'], [None, 3])
        self.assertEqual(build_adapters({'reasoning': {'adapter': 'fault'}})['reasoning'].decide({})[:1], '{')

    def test_fixture_untimed_spans_preserve_window_membership(self):
        fixture = {'window': {'start': START, 'end': END}, 'trace_spans': [
            {'id': 'obs-client', 'span_id': 'client', 'trace_id': 'trace', 'span_kind': 'CLIENT'},
            {'id': 'obs-server', 'span_id': 'server', 'parent_span_id': 'client', 'trace_id': 'trace', 'span_kind': 'SERVER'}]}
        query = build_adapters({}, fixture)['traces']
        result = query.query('{}', START, END)
        self.assertEqual(len(result['records']), 2)
        self.assertTrue(result['records'][0]['timestamp_unknown'])
        self.assertNotIn('timestamp', result['records'][0])
        self.assertEqual(result['records'][0]['window_start'], START)
        self.assertEqual(result['gaps'][0]['reason'], 'timestamp_unknown')
        self.assertFalse(any(g['reason'] == 'orphan_client_span' for g in correlate([], [], result['records'])['gaps']))
        self.assertEqual(query.query('{}', '2026-12-04T00:00:00Z', '2026-12-04T01:00:00Z')['records'], [])

    def test_real_tempo_base64_ids_join_hex_logs(self):
        import base64
        from adapters import otlp_spans
        trace, span = 'a' * 32, 'b' * 16
        encoded = lambda value: base64.b64encode(bytes.fromhex(value)).decode()
        spans = otlp_spans([{'scopeSpans': [{'spans': [{'traceId': encoded(trace), 'spanId': encoded(span), 'kind': 3, 'startTimeUnixNano': '1796256000000000000'}]}]}])
        self.assertEqual(spans[0]['trace_id'], trace)
        self.assertEqual(spans[0]['id'], span)
        self.assertEqual(correlate([], [{'id': 'l', 'trace_id': trace}], spans)['joins'][0]['via'], 'trace_id')

    def test_llm_outage_falls_back_with_original_input(self):
        from adapters import LLMReasoning
        from reasoning import rules
        context = {'eligible': {'rollback': False, 'load_shedding': False, 'manual_review': True},
                   'evidence': {'lifecycle': {'executed': False}}, 'state': 'NEEDS_REVIEW',
                   'scenario': 'renamed', 'approval_holds': []}
        adapter = LLMReasoning('http://localhost:1', 'test-model', retries=0)
        def unavailable(*args, **kwargs): raise AdapterError('offline')
        adapter.http.request = unavailable
        result = adapter.decide(context)
        self.assertEqual(result['recommendation'], rules(context)['recommendation'])
        self.assertTrue(adapter.degraded)
        self.assertEqual(adapter.last_input, context)
        self.assertIn('Degraded:', result['uncertainty'])

if __name__ == '__main__': unittest.main()
