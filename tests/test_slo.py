import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'starter'))


class SLOTest(unittest.TestCase):
    def evaluate(self, *args, **kwargs):
        self.assertIsNotNone(importlib.util.find_spec('slo'), '72-hour evaluator is missing')
        from slo import evaluate
        return evaluate(*args, **kwargs)

    def test_all_paired_tiers_fire_and_objective_recomputes(self):
        totals = [1000*i for i in range(4321)]
        errors = [20*i for i in range(4321)]
        ladder = [dict(tier=i, long=l, short=s, factor=f) for i,l,s,f in
                  [(1,'1h','5m',14.4),(2,'6h','30m',6),(3,'1d','2h',3),(4,'3d','6h',1)]]
        result = self.evaluate(totals, errors, objective=.999, ladder=ladder)
        self.assertTrue(all(t['fires'] for t in result['tiers']))
        self.assertAlmostEqual(result['burn_rate'], 20)
        result = self.evaluate(totals, errors, objective=.99, ladder=ladder)
        self.assertEqual([t['fires'] for t in result['tiers']], [False,False,False,True])

    def test_one_hot_short_window_does_not_page(self):
        total = [1000*i for i in range(61)]
        errors = [0]*56+[20*i for i in range(1,6)]
        result = self.evaluate(total, errors, objective=.999,
                               ladder=[dict(tier=1,long='1h',short='5m',factor=14.4)])
        self.assertFalse(result['tiers'][0]['fires'])

    def test_resets_and_gaps_are_never_zero_errors(self):
        result = self.evaluate([0,100,200,50,150], [0,1,2,1,2], objective=.99)
        self.assertEqual((result['eligible'],result['errors']), (350,4))
        gap = self.evaluate([0,100,None,300], [0,1,None,3], objective=.99)
        self.assertTrue(gap['no_data'])
        self.assertIsNone(gap['burn_rate'])

    def test_low_traffic_and_timeslice_budget_are_explicit(self):
        result = self.evaluate([0,1,2], [0,0,1], objective=.99, min_requests=10)
        self.assertTrue(result['low_traffic'])
        occurrences = self.evaluate([0,100,101], [0,0,1], objective=.99)
        slices = self.evaluate([0,100,101], [0,0,1], objective=.99, method='timeslices')
        self.assertAlmostEqual(occurrences['error_rate'], 1/101)
        self.assertEqual(slices['error_rate'], .5)

    def test_invalid_counts_and_incomplete_window_do_not_claim_success(self):
        with self.assertRaises(ValueError):
            self.evaluate([0,10], [0,11], objective=.999)
        result = self.evaluate([0,100], [0,0], objective=.999,
                               ladder=[dict(tier=1,long='1h',short='5m',factor=14.4)])
        self.assertIsNone(result['tiers'][0]['fires'])

    def test_fixture_merchant_failure_and_low_traffic_are_visible_in_recent_window(self):
        from load_fixture import load_advanced
        from scenario_a import DEFAULT_CONFIG
        import yaml
        from slo import evaluate_telemetry
        result=evaluate_telemetry(load_advanced('N'),yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(result['merchants']['M-1007']['recent']['error_rate'],1)
        self.assertTrue(result['routes']['/v1/payments/payout']['recent']['low_traffic'])

    def test_rule_export_has_both_windows_and_applied_exclusions(self):
        from slo import prometheus_rules
        from scenario_a import DEFAULT_CONFIG
        import yaml
        exported=prometheus_rules(yaml.safe_load(DEFAULT_CONFIG.read_text()))
        rules=exported['groups'][0]['rules']
        self.assertEqual(len(rules),4)
        self.assertIn(' and ',rules[0]['expr'])
        self.assertIn('[1h]',rules[0]['expr'])
        self.assertIn('[5m]',rules[0]['expr'])
        self.assertIn('is_canary="true"',rules[0]['expr'])

    def test_aggregation_preserves_first_known_interval_after_gap(self):
        from slo import combine
        self.assertEqual(combine([dict(values=[0,10,None,30,40,50])]),[10,None,None,10,10])

    def test_bad_historical_histogram_does_not_hide_valid_recent_window(self):
        from load_fixture import load_advanced
        from scenario_a import DEFAULT_CONFIG
        import yaml
        from slo import evaluate_telemetry
        result=evaluate_telemetry(load_advanced('N'),yaml.safe_load(DEFAULT_CONFIG.read_text()))
        recent=result['latency']['/v1/payments/charge']['recent']
        self.assertFalse(recent['no_data'])
        self.assertAlmostEqual(recent['error_rate'],.218725,places=5)


if __name__ == '__main__': unittest.main()
