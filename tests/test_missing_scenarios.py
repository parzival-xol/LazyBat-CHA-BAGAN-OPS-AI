"""Acceptance regressions for previously rejected baseline scenarios."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'starter'))
from scenario_a import run, DEFAULT_CONFIG, transition
from load_fixture import load_scenario


class MissingBaselineTest(unittest.TestCase):
    def report(self, letter):
        return run(load_scenario(letter, corrected=True), yaml.safe_load(DEFAULT_CONFIG.read_text()))

    def test_shedding_keeps_customer_errors_and_shed_rate_separate(self):
        impact = self.report('C')['impact']
        self.assertEqual((impact['errors'], impact['eligible']), (105, 21000))
        self.assertEqual(impact['shed_rate'], .3)

    def test_retry_amplification_does_not_charge_failed_attempts_twice(self):
        impact = self.report('D')['impact']
        self.assertEqual((impact['errors'], impact['eligible']), (1200, 30000))
        self.assertEqual(impact['attempts_per_failed_request'], 3)
        self.assertEqual(impact['load_amplification'], 1.08)
        self.assertAlmostEqual(impact['failed_attempt_rate'], 3600 / 32400)
        self.assertEqual(impact['retry_counters']['retries'], 2400)

    def test_crashed_replica_has_limited_scope_even_below_slo(self):
        report = self.report('E')
        self.assertEqual(report['severity'], 'SEV-2')
        self.assertEqual(report['blast_radius']['pods'], ['payments-api-7d9f8c6b5-x4k2p'])
        self.assertIsNone(report['attribution'])
        self.assertTrue(report['replica_evidence']['metrics'])

    def test_controller_conflict_cannot_be_approved_or_executed(self):
        report = self.report('G')
        self.assertEqual(report['state'], 'ESCALATED')
        self.assertEqual(report['refusal']['guard'], 'self_heal_ownership')
        self.assertEqual(report['refusal']['controllers'][0]['name'], 'argocd')
        for action in ('approve', 'execute'):
            with self.assertRaises(ValueError):
                transition(report, action, 'lead', 'reviewed')
        self.assertFalse(report['executed'])

    def test_failed_remediation_escalates_with_full_bundle(self):
        report = self.report('H')
        self.assertEqual(report['state'], 'ESCALATED')
        self.assertEqual(report['remediation_attempt']['applied_value'], '0')
        self.assertTrue(all(report['evidence_bundle'][k] for k in ('metrics', 'logs', 'spans')))
        self.assertNotIn('proposal', report)

    def test_cli_accepts_and_persists_missing_baselines(self):
        with tempfile.TemporaryDirectory() as folder:
            for letter in 'CDEGH':
                with self.subTest(scenario=letter):
                    cmd = [sys.executable, str(ROOT/'starter/scenario_a.py'), letter,
                           '--db', str(Path(folder)/f'{letter}.db')]
                    result = subprocess.run(cmd, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    saved = json.loads(subprocess.check_output(cmd+['--show']))
                    self.assertEqual(json.loads(result.stdout), saved)

    def test_unknown_action_cannot_mutate_an_approved_incident(self):
        report=self.report('F');report['report_id']=1
        transition(report,'approve','operator','Reviewed')
        before=deepcopy(report)
        with self.assertRaises(ValueError):transition(report,'unknown-action','operator','Invalid tool')
        self.assertEqual(report,before)

    def test_failure_modes_distinguish_proxy_rejection_from_upstream_error(self):
        self.assertIn('failure_modes',self.report('C'))
        from core.impact import classify
        for status,flags,reporter,want in [(429,'RL','destination','mesh_rate_limit'),
             (503,'UO','source','pool_overflow'),(503,'UO','destination','unknown'),
             (503,'UH','source','no_healthy_upstream'),(504,'UT','source','deadline_exceeded'),
             (503,'-','destination','upstream_error'),(503,'URX','source','retry_exhausted')]:
            self.assertEqual(classify(status,flags,reporter),want)


if __name__ == '__main__':
    unittest.main()
