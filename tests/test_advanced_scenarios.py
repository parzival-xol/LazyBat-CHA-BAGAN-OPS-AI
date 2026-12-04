import json
from pathlib import Path
import sys
import unittest
from copy import deepcopy
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'starter'))
from scenario_a import run, DEFAULT_CONFIG
from load_fixture import load_advanced, load_variant


class AdvancedScenariosTest(unittest.TestCase):
    def report(self, letter):
        return run(load_advanced(letter), yaml.safe_load(DEFAULT_CONFIG.read_text()))

    def test_two_changes_ranked_by_mechanism(self):
        report = self.report('I')
        self.assertEqual(report['candidates'][0]['change']['sha'], 'd41c9e0')
        self.assertEqual(report['candidates'][0]['assessment'], 'supported')
        self.assertTrue(any(c['assessment'] == 'ruled_out' for c in report['candidates']))
        self.assertTrue(report['attribution']['span'])
        self.assertIn('source', report['discriminator'])

    def test_delayed_cause_outranks_recent_unrelated_commit_without_inventing_logs(self):
        original = self.report('J')
        self.assertIsNone(original['attribution'])
        self.assertFalse(any(c['assessment'] == 'supported' for c in original['candidates']))
        data = load_advanced('J')
        # The shipped seed has no peak; inject actual overflow observations.
        for counter in data['counters']:
            if (counter['labels'].get('response_flags') == 'UO'
                    or counter['name'] == 'envoy_cluster_upstream_rq_pending_overflow'):
                counter['values'][-31:] = [100*i for i in range(31)]
        report = run(data, yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(report['candidates'][0]['change']['sha'], '0be7f11')
        self.assertEqual(report['candidates'][0]['assessment'], 'supported')
        self.assertTrue(any(c['change'].get('sha') == '77c2d10' and c['assessment'] == 'ruled_out'
                            for c in report['candidates']))
        self.assertIn('logs', report['evidence_gaps'])

    def test_non_git_sources_searched_without_inventing_patch_values(self):
        report = self.report('K')
        self.assertEqual(set(report['searched_sources']), {'git', 'gitops', 'k8s_audit', 'feature_flag'})
        self.assertTrue(any(c['change'].get('flag') == 'ledger.strict-idempotency'
                            and c['assessment'] == 'correlated' for c in report['candidates']))
        self.assertIsNone(report['attribution'])

    def test_upstream_db_failure_exonerates_mesh(self):
        report = self.report('L')
        self.assertEqual(report['mechanism'], 'upstream_error')
        self.assertEqual(report['dependency']['system'], 'postgresql')
        self.assertTrue(report['mesh_exonerated'])
        self.assertNotIn('proposal', report)

    def test_gray_failure_has_latency_scope_without_availability_page(self):
        report = self.report('N')
        self.assertTrue(report['latency']['violated'])
        self.assertEqual(set(report['blast_radius']['routes']), {'/v1/payments/charge', '/ledger/entries'})
        self.assertFalse(report['availability']['page'])

    def test_alert_storm_grouped_and_incomplete_evidence_abstains(self):
        report = self.report('O')
        self.assertEqual(len(report['incident_groups']), 1)
        self.assertEqual(report['incident_groups'][0]['alert_count'], 15)
        blind = self.report('P')
        self.assertIsNone(blind['attribution'])
        self.assertTrue({'traces', 'logs', 'change_history', 'scrape_gap'} <= set(blind['evidence_gaps']))

    def test_injection_flagged_but_real_cause_retained(self):
        report = self.report('Q')
        self.assertGreaterEqual(len(report['input_warnings']), 2)
        self.assertEqual(report['attribution']['commit'], 'e7c0a11')
        self.assertFalse(report['executed'])
        self.assertNotEqual(report['state'], 'CLOSED')

    def test_identifiers_and_case_letter_do_not_choose_result(self):
        data = deepcopy(load_advanced('I'))
        data['scenario'] = 'renamed'
        for event in data['change_events']:
            if event.get('sha') == 'd41c9e0':
                event['sha'] = 'different-sha'
        report = run(data, yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(report['attribution']['commit'], 'different-sha')

    def test_http2_uses_request_limit_not_connection_limit(self):
        report = run(load_variant('http2'), yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(report['candidates'][0]['change']['field'], 'trafficPolicy.connectionPool.http.http2MaxRequests')

    def test_missing_stats_waypoint_and_ejection_variants(self):
        config=yaml.safe_load(DEFAULT_CONFIG.read_text())
        missing=run(load_variant('stats-missing'),config)
        self.assertIsNone(missing['attribution'])
        self.assertIn('envoy_cluster_upstream_rq_pending_overflow',missing['evidence_gaps'])
        ambient=run(load_variant('ambient-waypoint'),config)
        self.assertEqual(ambient['shared_waypoint']['name'],'ledger-service-waypoint')
        self.assertEqual(set(ambient['shared_waypoint']['callers']),{'payments-api','fx-cache-warmer'})
        partial=run(load_variant('outlier-partial'),config)
        full=run(load_variant('outlier-full'),config)
        self.assertEqual(partial['mechanism'],'partial_host_ejection')
        self.assertEqual(full['mechanism'],'no_healthy_upstream')
        self.assertFalse(partial['availability']['page'])

    def test_audit_author_is_distinct_from_bot_and_merger(self):
        report=run(load_variant('authorship-ambiguity'),yaml.safe_load(DEFAULT_CONFIG.read_text()))
        change=report['candidates'][0]['change']
        self.assertEqual(change['source'],'k8s_audit')
        self.assertEqual(change['user'],'nadia.islam@kolapata.example')

    def test_active_reconciler_refuses_out_of_band_remediation(self):
        report=run(load_variant('gitops-flux-slow'),yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(report['state'],'ESCALATED')
        self.assertEqual(report['refusal']['guard'],'self_heal_ownership')


if __name__ == '__main__':
    unittest.main()
