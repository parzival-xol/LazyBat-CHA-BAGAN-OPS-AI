from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'starter'))
from core.learning import calibration, apply_corrections, post_incident_review


class LearningTest(unittest.TestCase):
    def test_supplied_truth_and_unknown_truth_are_distinct(self):
        predictions = [dict(id='a', attribution='pool', evidence_paths=['trace:1']),
                       dict(id='b', attribution=None, abstained=True),
                       dict(id='c', attribution='retry', evidence_paths=['trace:missing'])]
        truth = {'a': dict(attribution='pool', valid_evidence_paths=['trace:1']),
                 'b': dict(should_abstain=True),
                 'c': dict(attribution='pool', valid_evidence_paths=[])}
        result = calibration(predictions, truth)
        self.assertEqual(result['attribution_precision'], .5)
        self.assertEqual(result['correct_abstention_rate'], 1)
        self.assertEqual(result['evidence_path_validity'], .5)
        self.assertEqual(calibration(predictions)['status'], 'unmeasured')
        self.assertIsNone(calibration(predictions)['attribution_precision'])

    def test_prior_correction_changes_next_decision_and_requires_review(self):
        report = dict(report_id=2, mechanism='pool', state='APPROVED', approval={'actor': 'lead'},
                      attribution={'commit': 'a'}, proposal={'limit': 200}, executed=False)
        correction = dict(correction='Check shared waypoint first', actor='operator', reason='Evidence')
        changed = apply_corrections(report, [correction])
        self.assertEqual(changed['state'], 'NEEDS_REVIEW')
        self.assertNotIn('approval', changed)
        self.assertTrue(changed['learning']['changed_decision'])
        self.assertEqual(changed['attribution'], report['attribution'])
        self.assertEqual(report['state'], 'APPROVED')
        self.assertEqual(apply_corrections(report, []), report)

    def test_false_claim_on_insufficient_evidence_counts_in_both_denominators(self):
        scored=calibration([dict(id='one',attribution=['a','b']),dict(id='two',attribution='c')],
                           {'one':dict(attribution=['a','d']), 'two':dict(should_abstain=True)})
        self.assertEqual(scored['attribution_precision'],1/3)
        self.assertEqual(scored['correct_abstention_rate'],0)
        self.assertIsNone(scored['evidence_path_validity'])

    def test_review_reports_missing_recovery_instead_of_inventing_it(self):
        report = dict(report_id=3, state='VERIFYING', attribution={'commit': 'a'}, executed=True)
        pir = post_incident_review(report, [dict(kind='executed', at='2026-01-01', details={})])
        self.assertFalse(pir['verified_recovery'])
        self.assertEqual(pir['timeline'][0]['kind'], 'executed')
        self.assertIn('Recovery has not been verified.', pir['limitations'])

    def test_review_uses_existing_verification_shape(self):
        pir = post_incident_review(dict(verification={'passed': True, 'customer_recovered': True},
                                       audit_trail=[{'event': 'verify', 'at': 'now'}]))
        self.assertTrue(pir['verified_recovery'])
        self.assertEqual(pir['timeline'][0]['kind'], 'verify')


if __name__ == '__main__':
    unittest.main()
