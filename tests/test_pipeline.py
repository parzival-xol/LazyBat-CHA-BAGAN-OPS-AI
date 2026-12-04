import importlib.util
from pathlib import Path
import unittest
SPEC = importlib.util.spec_from_file_location('check_pipeline', Path(__file__).resolve().parents[1] / 'tools/check_pipeline.py')
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

class PipelineChecks(unittest.TestCase):
    def test_probe_contains_three_signals_and_stable_ids(self):
        probe = mod.make_probe('proof-test', now_ns=1796256000000000000)
        self.assertEqual(set(probe['payloads']), {'traces', 'logs', 'metrics'})
        spans = probe['payloads']['traces']['resourceSpans'][0]['scopeSpans'][0]['spans']
        self.assertEqual(spans[1]['parentSpanId'], spans[0]['spanId'])
        self.assertEqual(spans[0]['traceId'], spans[1]['traceId'])
        self.assertEqual(probe, mod.make_probe('proof-test', now_ns=1796256000000000000))

    def test_missing_signals_do_not_pass(self):
        result = mod.assess([], [], [], [])
        self.assertEqual(result['status'], 'DEGRADED')
        self.assertIn('metric_missing_or_duplicate', result['gaps'])
        self.assertIn('log_missing_or_duplicate', result['gaps'])
        self.assertIn('trace_incomplete', result['gaps'])

    def test_complete_signals_and_dropped_exemplar(self):
        spans = [{'spanId': 'a', 'kind': 3, 'attributes': [{'key': 'http.response.status_code', 'value': {'intValue': '503'}}]}, {'spanId': 'b', 'parentSpanId': 'a', 'kind': 2,
                  'attributes': [{'key': 'http.response.status_code', 'value': {'intValue': '503'}}]}]
        result = mod.assess([{'value': [1, '1']}], [['1', 'probe']], spans, [])
        self.assertEqual(result['status'], 'DEGRADED')
        self.assertEqual(result['gaps'], ['exemplar_missing'])
        self.assertEqual(result['signal_counts'], {'metrics': 1, 'logs': 1, 'spans': 2})

    def test_partial_rejection_is_not_acknowledged(self):
        from unittest.mock import patch
        with patch.object(mod, 'request', return_value={'partialSuccess': {'rejectedSpans': '1', 'errorMessage': 'bad span'}}):
            with self.assertRaisesRegex(ValueError, 'rejected'): mod.submit('http://collector/v1/traces', {})

    def test_outage_state_resumes_once_without_resending_acknowledged_signals(self):
        from argparse import Namespace
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import json
        args = Namespace(state=None, run_id='resume-proof', fault='outage', endpoint='http://collector',
            endpoint_b=None, prometheus='http://prom', loki='http://loki', tempo='http://tempo',
            exporter='http://exporter', wait_seconds=0)
        with TemporaryDirectory() as folder:
            args.state = Path(folder) / 'probe.json'
            with patch.object(mod, 'request', side_effect=OSError('offline')):
                failed = mod.check(args)
            self.assertEqual(len(failed['delivery_failures']), 3)
            original = json.loads(args.state.read_text())
            sent = []
            spans = original['payloads']['traces']['resourceSpans'][0]['scopeSpans'][0]['spans']
            for span in spans:
                span['attributes'].append({'key': 'http.response.status_code', 'value': {'intValue': '503'}})
            def backend(url, body=None, accept='application/json'):
                if body is not None:
                    sent.append(url); return {}
                if '/api/v1/query_exemplars' in url: return {'data': []}
                if '/api/v1/query?' in url: return {'data': {'result': [{'value': [1, '1']}]}}
                if '/loki/api' in url: return {'data': {'result': [{'values': [['1', 'probe']]}]}}
                if '/api/traces' in url: return {'batches': [{'scopeSpans': [{'spans': spans}]}]}
                return ''
            args.fault = 'baseline'
            with patch.object(mod, 'request', side_effect=backend):
                recovered = mod.check(args)
                replayed = mod.check(args)
            self.assertEqual(len(sent), 3)
            self.assertEqual(recovered['signal_counts'], {'metrics': 1, 'logs': 1, 'spans': 2})
            self.assertFalse(replayed['duplicate_effects_observed'])
            self.assertEqual(json.loads(args.state.read_text())['trace_id'], original['trace_id'])

if __name__ == '__main__': unittest.main()
