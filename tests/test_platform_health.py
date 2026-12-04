import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'starter'))
from platform_health import PlatformHealth, evaluate_alerts


class HealthTest(unittest.TestCase):
    def test_alerts_fire_and_clear_with_evidence(self):
        signals = dict(page_burn=True, worker_stalled=True, queue_age_seconds=90,
                       controller_reverted=True)
        fired = evaluate_alerts(signals, now=100)
        self.assertEqual([a['transition'] for a in fired.values()], ['firing'] * 3)
        signals.update(page_burn=False, worker_stalled=False, queue_age_seconds=0,
                       controller_reverted=False)
        clear = evaluate_alerts(signals, fired, now=101)
        self.assertEqual([a['transition'] for a in clear.values()], ['cleared'] * 3)
        self.assertTrue(all(a['condition'] and a['recovery_condition'] and a['window'] for a in clear.values()))

    def test_spans_logs_metrics_and_export_are_real_otlp_payloads(self):
        health = PlatformHealth('http://collector:4318')
        with health.span('Collect', 'stage'):
            with health.span('query', 'tool'):
                with health.span('reason', 'llm'):
                    pass
        with patch('platform_health.time.time', return_value=100):
            health.record_request(.05, success=True)
        health.heartbeat(now=100)
        snapshot = health.snapshot(now=101, worker_heartbeat=100)
        self.assertFalse(snapshot['deadman']['firing'])
        self.assertEqual(snapshot['own_slo']['requests'], 1)
        self.assertIn('platform_requests_total 1', health.prometheus(snapshot))
        with patch('platform_health.urlopen') as send:
            send.return_value.__enter__.return_value.status = 200
            self.assertTrue(health.flush())
            requests = [c.args[0] for c in send.call_args_list]
        payloads = {r.full_url.rsplit('/', 1)[-1]: json.loads(r.data) for r in requests}
        spans = payloads['traces']['resourceSpans'][0]['scopeSpans'][0]['spans']
        self.assertEqual(len(spans), 3)
        self.assertEqual(len({s['traceId'] for s in spans}), 1)
        self.assertTrue(any(s.get('parentSpanId') for s in spans))
        self.assertIn('resourceLogs', payloads['logs'])
        self.assertIn('resourceMetrics', payloads['metrics'])

    def test_failure_and_stale_heartbeat_label_degradation(self):
        health = PlatformHealth('http://collector:4318')
        with health.span('LLM', 'llm'):
            pass
        with patch('platform_health.urlopen', side_effect=OSError('unreachable')):
            self.assertFalse(health.flush())
        health.heartbeat(now=1)
        result = health.snapshot(now=100, worker_heartbeat=1, llm_available=False)
        self.assertTrue(result['deadman']['firing'])
        self.assertEqual(result['mode'], 'degraded')
        self.assertIn('collector', result['unavailable'])
        self.assertIn('llm', result['unavailable'])
        self.assertTrue(result['alerts']['worker_queue']['firing'])


if __name__ == '__main__':
    unittest.main()
