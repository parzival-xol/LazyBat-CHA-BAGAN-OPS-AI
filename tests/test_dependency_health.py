from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'starter'))
from application import Application
from dependency_health import DependencyWatcher
from platform_health import record_health_signals


class DependencyHealthTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.app = Application(Path(self.folder.name)/'platform.db')

    def server(self):
        state = dict(status=204, paths=[])
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                state['paths'].append(self.path)
                self.send_response(state['status'])
                self.send_header('Content-Length', '0')
                self.end_headers()
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}', state

    def seed(self):
        return record_health_signals(self.app.store, dict(observation_id='prior',
            observed_at=datetime.now(timezone.utc).isoformat(), source='test-measured',
            evidence=['prior paired burn evaluator and controller observation'],
            page_burn=True, controller_reverted=True, backend_available=True, llm_available=True))

    def test_real_http_204_then_503_then_recovery_changes_runtime_mode(self):
        endpoint, state = self.server()
        self.seed()
        watcher = DependencyWatcher(dict(telemetry={'metrics': {'adapter': 'live', 'endpoint': endpoint}},
                                         reasoning={'adapter': 'llm', 'llm': {'endpoint': endpoint}}), self.app.store)
        healthy = watcher.observe()
        self.assertTrue(healthy['backend_available'])
        self.assertTrue(healthy['llm_available'])
        self.assertTrue(healthy['page_burn'])
        self.assertTrue(healthy['controller_reverted'])
        self.assertEqual(self.app.platform_status()['mode'], 'normal')
        state['status'] = 503
        failed = watcher.observe()
        self.assertFalse(failed['backend_available'])
        self.assertFalse(failed['llm_available'])
        self.assertEqual(self.app.platform_status()['mode'], 'degraded')
        state['status'] = 204
        recovered = watcher.observe()
        self.assertTrue(recovered['backend_available'])
        self.assertEqual(self.app.platform_status()['mode'], 'normal')
        self.assertEqual(state['paths'], ['/-/ready', '/api/tags'] * 3)

    def test_fixture_rules_never_probe_and_availability_is_unknown(self):
        watcher = DependencyWatcher(dict(telemetry={'metrics': {'adapter': 'fixture'}},
                                         reasoning={'adapter': 'rules'}), self.app.store)
        with patch('dependency_health.build_opener') as opener:
            observation = watcher.observe()
        opener.assert_not_called()
        self.assertIsNone(observation['backend_available'])
        self.assertIsNone(observation['llm_available'])
        self.assertEqual(self.app.platform_status()['unknown_dependencies'], ['backend', 'llm'])
        prior = self.seed()
        retained = watcher.observe()
        self.assertTrue(retained['backend_available'])
        self.assertTrue(retained['llm_available'])
        self.assertTrue(any(prior['observation_id'] in e for e in retained['evidence']))

    def test_shared_rate_budget_caps_two_watchers_at_12_requests_per_minute(self):
        endpoint, state = self.server()
        config = {'telemetry': {'logs': {'adapter': 'live', 'endpoint': endpoint}}}
        a, b = DependencyWatcher(config, self.app.store), DependencyWatcher(config, self.app.store)
        for index in range(14):
            (a if index % 2 else b).observe()
        self.assertEqual(len(state['paths']), 12)
        self.assertEqual(state['paths'], ['/ready'] * 12)

    def test_reused_client_circuit_opens_without_additional_requests(self):
        endpoint, state = self.server()
        state['status'] = 503
        watcher = DependencyWatcher({'telemetry': {'traces': {'adapter': 'live', 'endpoint': endpoint}}}, self.app.store)
        for _ in range(4):
            observation = watcher.observe()
        self.assertFalse(observation['backend_available'])
        self.assertEqual(len(state['paths']), 3)
        self.assertTrue(any('circuit_open' in e for e in observation['evidence']))

    def test_only_live_ports_are_selected_and_shared_readiness_urls_are_deduplicated(self):
        endpoint, state = self.server()
        config = {'telemetry': {kind: {'adapter': 'live', 'endpoint': endpoint}
                                for kind in ('metrics', 'logs', 'traces', 'changes')},
                  'reasoning': {'adapter': 'rules', 'llm': {'endpoint': endpoint}}}
        watcher = DependencyWatcher(config, self.app.store)
        watcher.observe()
        self.assertEqual(state['paths'], ['/-/ready', '/ready', '/healthz'])

    def test_dependency_observation_cannot_clear_newer_incident_signals(self):
        self.seed()
        record_health_signals(self.app.store, dict(observation_id='probe',
            observed_at=datetime.now(timezone.utc).isoformat(), source='test-readiness',
            evidence=['status 204'], page_burn=False, controller_reverted=False,
            backend_available=True, llm_available=None), preserve_incident_signals=True)
        status = self.app.platform_status()
        self.assertTrue(status['alerts']['page_burn']['firing'])
        self.assertTrue(status['alerts']['controller_reverted']['firing'])


if __name__ == '__main__':
    unittest.main()
