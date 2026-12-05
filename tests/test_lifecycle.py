"""Section 9 lifecycle (State pattern), domain events (Observer) and the event-sourced read side."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'starter'))

from core import lifecycle as lc  # noqa: E402
from core.events import SECTION9_EVENTS  # noqa: E402


def observation(report, errors=18, start='2026-12-03T02:05:00+06:00', end='2026-12-03T02:10:00+06:00'):
    body = json.loads((ROOT / 'starter/post-rollback.example.json').read_text())
    body.update(report_id=report['report_id'], scenario=report['scenario'], errors=errors,
                window=dict(start=start, end=end))
    return body


class LifecycleStateTest(unittest.TestCase):
    def test_only_listed_transitions_are_possible(self):
        report = dict(state='DETECTED')
        with self.assertRaises(lc.IllegalTransition):
            lc.move(report, lc.RESOLVED, 'operator', 'skip ahead')
        lc.move(report, lc.ATTRIBUTING, 'platform', 'correlate')
        self.assertEqual(report['state'], lc.ATTRIBUTING)
        self.assertEqual(lc.allowed(report), [lc.ATTRIBUTED, lc.ESCALATED, lc.NEEDS_REVIEW])
        with self.assertRaises(lc.IllegalTransition):
            lc.move(report, lc.EXECUTING, 'operator', 'not approved')

    def test_resolution_requires_recorded_verification_and_closure(self):
        report = dict(state='VERIFYING')
        with self.assertRaises(lc.IllegalTransition):
            lc.move(report, lc.RESOLVED, 'lead', 'close', closure=dict(actor='lead'))
        report['recovery_verified'] = True
        with self.assertRaises(lc.IllegalTransition):
            lc.move(report, lc.RESOLVED, 'lead', 'close')
        lc.move(report, lc.RESOLVED, 'lead', 'close', closure=dict(actor='lead'))
        self.assertEqual(report['state'], lc.RESOLVED)

    def test_every_status_has_a_state_object_and_extensions_are_documented(self):
        self.assertEqual(set(lc.STATES), set(lc.STATUSES))
        for (source, target), reason in lc.EXTENSIONS.items():
            self.assertIn(target, lc.STATES[source].next)
            self.assertTrue(reason)

    def test_rebuild_rejects_an_illegal_stream(self):
        events = [dict(type='incident_detected'),
                  dict(type='status_changed', before=dict(status='DETECTED'), after=dict(status='RESOLVED'))]
        with self.assertRaises(lc.IllegalTransition):
            lc.rebuild(events)


class LifecycleApplicationTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        from application import Application
        self.app = Application(str(Path(self.folder.name) / 'lifecycle.db'))

    def payload(self, **extra):
        return {**dict(actor='lead', role='team-lead', reason='Reviewed the evidence'), **extra}

    def approve(self, rid, key='approve'):
        from scenario_a import plan_digest
        return self.app.command(rid, 'approve', self.payload(expected_plan_digest=plan_digest(self.app.get(rid))), key)

    def run_to_verifying(self, rid):
        self.approve(rid)
        self.app.command(rid, 'execute', self.payload(), 'execute')
        while self.app.work_once():
            pass
        return self.app.get(rid)

    def types(self, rid):
        return [e['type'] for e in self.app.store.domain_history(rid)]

    def test_store_refuses_a_status_written_outside_the_lifecycle(self):
        rid = self.app.create('F')['report_id']
        with self.app.store.transaction() as db:
            report = self.app.store.get(rid, db)
            report['state'] = 'RESOLVED'
            with self.assertRaises(lc.IllegalTransition):
                self.app.store.save(db, report, 'tampered')

    def test_records_saved_with_old_status_names_read_as_section9(self):
        import json as _json
        rid = self.app.create('F')['report_id']
        with self.app.store.transaction() as db:
            body = _json.loads(db.execute('SELECT body FROM reports WHERE rowid=?', (rid,)).fetchone()[0])
            body['state'] = 'CLOSED'
            body.pop('lifecycle')
            db.execute('UPDATE reports SET body=? WHERE rowid=?', (_json.dumps(body), rid))
        self.assertEqual(self.app.get(rid)['state'], 'RESOLVED')
        self.assertEqual(next(r for r in self.app.store.list() if r['report_id'] == rid)['state'], 'RESOLVED')

    def test_full_chain_records_section9_events_and_rebuilds_from_them(self):
        report = self.app.create('F')
        rid = report['report_id']
        self.assertEqual([t['to_status'] for t in report['lifecycle']['transitions']],
                         ['ATTRIBUTING', 'ATTRIBUTED', 'PLANNING', 'AWAITING_APPROVAL'])
        with self.assertRaises(ValueError):
            self.app.command(rid, 'close', self.payload(), 'early-close')
        self.assertEqual(self.app.get(rid)['state'], 'AWAITING_APPROVAL')
        verifying = self.run_to_verifying(rid)
        self.assertEqual(verifying['state'], 'VERIFYING')
        self.app.command(rid, 'execute', self.payload(), 'execute')
        self.app.command(rid, 'verify', self.payload(observation=observation(verifying)), 'verify')
        closed = self.app.command(rid, 'close', self.payload(), 'close')
        self.assertEqual(closed['state'], 'RESOLVED')
        self.assertEqual(closed['closures'][-1]['budget_consumption']['baseline_errors'], closed['impact']['errors'])
        types = self.types(rid)
        missing = SECTION9_EVENTS - set(types) - {'cause_declined', 'incident_escalated', 'action_refused'}
        self.assertFalse(missing, missing)
        self.assertIn('closure_refused', types)
        self.assertIn('action_replayed', types)
        view = self.app.store.lifecycle_view(rid)
        self.assertEqual(view['rebuilt_status'], 'RESOLVED')
        self.assertTrue(view['consistent'])
        self.assertEqual(view['allowed_next'], ['ATTRIBUTING'])

    def test_failed_verification_returns_to_planning_and_can_be_reobserved(self):
        rid = self.app.create('F')['report_id']
        verifying = self.run_to_verifying(rid)
        failed = self.app.command(rid, 'verify', self.payload(observation=observation(verifying, errors=4260)), 'bad')
        self.assertEqual(failed['state'], 'PLANNING')
        self.assertIn('verification_failed', self.types(rid))
        with self.assertRaises(ValueError):
            self.app.command(rid, 'close', self.payload(), 'close-early')
        recovered = self.app.command(rid, 'verify', self.payload(observation=observation(
            verifying, start='2026-12-03T02:10:00+06:00', end='2026-12-03T02:15:00+06:00')), 'good')
        self.assertEqual(recovered['state'], 'VERIFYING')
        self.assertTrue(recovered['recovery_verified'])

    def test_escalation_resumes_to_planning_with_reason_preserved(self):
        report = self.app.create('G')
        rid = report['report_id']
        self.assertEqual(report['state'], 'ESCALATED')
        self.assertIn('incident_escalated', self.types(rid))
        with self.assertRaises(PermissionError):
            self.app.command(rid, 'resume', dict(actor='op', role='operator', reason='mine'), 'resume-op')
        resumed = self.app.command(rid, 'resume', self.payload(), 'resume')
        self.assertEqual(resumed['state'], 'PLANNING')
        self.assertEqual(resumed['escalations'][-1]['reason'], report['reason'])
        self.assertIn('incident_resumed', self.types(rid))

    def test_resumed_rollback_after_approval_timeout_can_be_approved_again(self):
        rid = self.app.create('F')['report_id']
        with self.app.store.transaction() as db:
            report = self.app.store.get(rid, db)
            report['approval_requested_at'] = '2020-01-01T00:00:00+00:00'
            self.app.store.save(db, report, 'test_timeout_injected')
        self.app.work_once()
        self.assertEqual(self.app.get(rid)['state'], 'ESCALATED')
        resumed = self.app.command(rid, 'resume', self.payload(), 'resume')
        self.assertEqual(resumed['state'], 'AWAITING_APPROVAL')
        self.assertTrue(resumed['approval_required'])
        self.assertNotEqual(resumed['approval_requested_at'], '2020-01-01T00:00:00+00:00')
        self.assertEqual(self.app.get(rid)['state'], 'AWAITING_APPROVAL')
        from scenario_a import plan_digest
        approved = self.app.command(rid, 'approve', self.payload(expected_plan_digest=plan_digest(resumed)), 'approve')
        self.assertEqual(approved['state'], 'EXECUTING')

    def test_reopen_preserves_closure_and_recurrence_links_new_incident(self):
        rid = self.app.create('F')['report_id']
        verifying = self.run_to_verifying(rid)
        self.app.command(rid, 'verify', self.payload(observation=observation(verifying)), 'verify')
        closed = self.app.command(rid, 'close', self.payload(), 'close')
        recurrence = self.app.create('F')
        self.assertEqual(recurrence['recurrence_of']['incident_id'], rid)
        self.assertIn('recurrence_linked', self.types(recurrence['report_id']))
        reopened = self.app.command(rid, 'reopen', self.payload(reason='Errors returned after closure'), 'reopen')
        self.assertEqual(reopened['state'], 'ATTRIBUTING')
        self.assertEqual(reopened['reopenings'][-1]['closure'], closed['closures'][-1])
        self.assertEqual(reopened['closures'], closed['closures'])
        self.assertIn('incident_reopened', self.types(rid))

    def test_rejection_moves_to_review_and_is_recorded(self):
        rid = self.app.create('F')['report_id']
        rejected = self.app.command(rid, 'reject', self.payload(), 'reject')
        self.assertEqual(rejected['state'], 'NEEDS_REVIEW')
        self.assertIn('approval_rejected', self.types(rid))
        with self.assertRaises(ValueError):
            self.app.command(rid, 'execute', self.payload(), 'execute')
        refused = [e for e in self.app.store.domain_history(rid) if e['type'] == 'action_refused']
        self.assertEqual(refused[-1]['data']['action'], 'execute')
        self.assertEqual(self.app.get(rid)['state'], 'NEEDS_REVIEW')

    def test_new_subscriber_needs_no_change_to_publishers(self):
        seen = []
        self.app.store.bus.subscribe('approval_requested', lambda event, db: seen.append(event['incident_id']))
        rid = self.app.create('F')['report_id']
        self.assertEqual(seen, [rid])

    def test_recompute_window_and_exclusions_on_stored_data(self):
        rid = self.app.create('B')['report_id']
        before = self.app.get(rid)
        self.assertEqual(before['severity'], 'SEV-2')
        changed = self.app.command(rid, 'recompute', self.payload(exclusions={'canary-route': False}, window_days=7), 'canary')
        self.assertGreater(changed['impact']['burn_5m'], before['impact']['burn_5m'])
        self.assertFalse(next(r for r in changed['exclusions'] if r['id'] == 'canary-route')['enabled'])
        self.assertIn('severity_changed', self.types(rid))
        with self.assertRaises(ValueError):
            self.app.command(rid, 'recompute', self.payload(exclusions={'unknown-rule': True}), 'bad-rule')

    def test_advanced_fixtures_show_a_labelled_proxy_and_absent_canary_or_shedding(self):
        for scenario in 'IJKLMNOPQ':
            impact = self.app.create(scenario)['impact']
            self.assertIsNone(impact['error_rate'], scenario)  # Destination counts are never customer totals.
            self.assertIsNone(impact['burn_5m'], scenario)
            self.assertFalse(impact['proxy']['customer_total'], scenario)
            self.assertGreaterEqual(impact['proxy']['burn_5m'], 0, scenario)
            self.assertEqual(impact['proxy']['source'], 'istio_requests_total reporter=destination (payments-api)')
            self.assertIs(impact['canary_health']['present'], False, scenario)
            self.assertIs(impact['shed_present'], False, scenario)
        self.assertNotIn('proxy', self.app.create('A')['impact'])

    def test_severity_uses_only_section3_labels_and_plans_never_restart(self):
        for scenario in 'ABCDEFGH':
            report = self.app.create(scenario)
            self.assertIn(report['severity'], ('SEV-1', 'SEV-2', 'SEV-3', 'UNATTRIBUTED'), scenario)
            self.assertTrue(report['severity_reason'], scenario)
            actions = report['recovery_plan']['actions']
            self.assertNotIn('restart', actions[0]['action'], scenario)
            self.assertEqual([a['rank'] for a in actions], sorted(a['rank'] for a in actions))
            for action in actions:
                self.assertIn(action['idempotency_class'], ('idempotent', 'non-idempotent', 'irreversible'))
                self.assertTrue(action['reversibility'])
        self.assertEqual(self.app.create('E')['recovery_plan']['actions'][0]['ladder_level'], 'quarantine')



POD = 'payments-api-7d9f8c6b5-x4k2p'


class LadderStepExecutionTest(unittest.TestCase):
    """Non-rollback ladder steps: E's replica quarantine runs plan, approve, execute, verify, close and undo."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        from application import Application
        self.app = Application(str(Path(self.folder.name) / 'ladder.db'))
        self.lead = dict(actor='lead', role='team-lead', reason='Reviewed the replica evidence')
        self.op = dict(actor='op', role='operator', reason='Quarantine the crash-looping replica')

    def observation(self, rid, start, end, pod_requests=0, errors=3):
        return dict(report_id=rid, scenario='E', mode='simulation', source='gateway-edge',
                    window=dict(start=start, end=end), eligible=30000, errors=errors,
                    configuration=dict(excluded_pods=[POD]), quarantined_pod_requests=pod_requests)

    def executed(self, key='1'):
        rid = self.app.create('E')['report_id'] if key == '1' else self.rid
        self.rid = rid
        planned = self.app.command(rid, 'plan-step', dict(self.op, order=1), 'plan' + key)
        self.app.command(rid, 'approve', dict(self.lead, expected_plan_digest=planned['plan_digest']), 'approve' + key)
        self.app.command(rid, 'execute', self.op, 'execute' + key)
        while self.app.work_once():
            pass
        return self.app.get(rid)

    def types(self, rid):
        return [e['type'] for e in self.app.store.domain_history(rid)]

    def test_quarantine_runs_to_resolution_with_separate_cause_and_symptom_checks(self):
        report = self.executed()
        rid = report['report_id']
        self.assertEqual(report['state'], 'VERIFYING')
        self.assertNotIn(POD, report['simulation']['after']['endpoints'])
        self.assertEqual(len(report['simulation']['after']['endpoints']), 5)
        still_serving = self.app.command(rid, 'verify', dict(self.op, observation=self.observation(
            rid, '2026-12-03T02:05:00+06:00', '2026-12-03T02:10:00+06:00', pod_requests=4)), 'v1')
        self.assertEqual(still_serving['state'], 'PLANNING')
        self.assertFalse(still_serving['verification']['configuration_verified'])
        with self.assertRaises(ValueError):
            self.app.command(rid, 'close', self.lead, 'early')
        verified = self.app.command(rid, 'verify', dict(self.op, observation=self.observation(
            rid, '2026-12-03T02:10:00+06:00', '2026-12-03T02:15:00+06:00')), 'v2')
        self.assertTrue(verified['recovery_verified'])
        closed = self.app.command(rid, 'close', self.lead, 'close')
        self.assertEqual(closed['state'], 'RESOLVED')
        self.assertEqual(closed['closures'][-1]['ladder_level'], 'quarantine')
        types = self.types(rid)
        self.assertEqual(types.count('plan_proposed'), 1)
        for expected in ('cause_attributed', 'approval_requested', 'approval_granted', 'action_executed',
                         'verification_failed', 'closure_refused', 'recovery_verified', 'incident_resolved'):
            self.assertIn(expected, types)
        executed = next(e for e in self.app.store.domain_history(rid) if e['type'] == 'action_executed')
        self.assertEqual(executed['data']['ladder_level'], 'quarantine')
        self.assertTrue(self.app.store.lifecycle_view(rid)['consistent'])

    def test_duplicate_execution_is_replayed_without_a_second_effect(self):
        rid = self.executed()['report_id']
        self.app.command(rid, 'execute', self.op, 'execute-again')
        while self.app.work_once():
            pass
        self.assertEqual(self.app.store.effect_count(rid), 1)
        self.assertIn('action_replayed', self.types(rid))
        self.assertEqual(self.app.get(rid)['state'], 'VERIFYING')

    def test_undo_restores_the_pod_and_a_new_attempt_is_a_new_effect(self):
        rid = self.executed()['report_id']
        undone = self.app.command(rid, 'undo-step', dict(self.op, reason='Peers saturated; restore capacity'), 'undo')
        self.assertEqual(undone['state'], 'PLANNING')
        self.assertIn(POD, undone['simulation']['after']['endpoints'])
        self.assertFalse(undone['executed'])
        self.assertNotIn('verification_failed', self.types(rid))
        with self.assertRaises(ValueError):
            self.app.command(rid, 'undo-step', self.op, 'undo-twice')
        first = undone['ladder_execution']['digest']
        again = self.executed('2')
        self.assertEqual(again['state'], 'VERIFYING')
        self.assertNotEqual(again['ladder_execution']['digest'], first)
        self.assertEqual(self.app.store.effect_count(rid), 2)
        self.assertEqual(again['ladder_history'][-1]['status'], 'UNDONE')

    def test_rejected_step_needs_review_and_cannot_execute(self):
        rid = self.app.create('E')['report_id']
        self.app.command(rid, 'plan-step', dict(self.op, order=1), 'plan')
        rejected = self.app.command(rid, 'reject', self.lead, 'reject')
        self.assertEqual(rejected['state'], 'NEEDS_REVIEW')
        with self.assertRaises(ValueError):
            self.app.command(rid, 'execute', self.op, 'execute')
        replanned = self.app.command(rid, 'plan-step', dict(self.op, order=1), 'replan')
        self.assertEqual(replanned['state'], 'AWAITING_APPROVAL')

    def test_steps_that_cannot_run_are_refused(self):
        rid = self.app.create('E')['report_id']
        with self.assertRaises(ValueError):
            self.app.command(rid, 'plan-step', dict(self.op, order=2), 'escalate-step')
        with self.assertRaises(ValueError):
            self.app.command(rid, 'plan-step', dict(self.op, order=9), 'missing')
        f = self.app.create('F')
        rollback = next(a['order'] for a in f['recovery_plan']['actions'] if a['ladder_level'] == 'roll_back')
        with self.assertRaises(ValueError):
            self.app.command(f['report_id'], 'plan-step', dict(self.op, order=rollback), 'rollback-step')
        from core import ladder
        report = self.app.get(rid)
        with self.assertRaises(ValueError):
            ladder.select_step(report, 1, 'op', 'only replica',
                              dict(mesh=dict(pods={'payments-api': [POD]}), service='payments-api', autonomy='L2'))



class CanaryAndRetryStepTest(unittest.TestCase):
    """B's fall back and D's circuit break run through the same ladder path as quarantine."""

    CASES = dict(
        B=dict(level='fall_back', field='canary_requests', target='VirtualService/payments-to-ledger',
               configuration=dict(route='VirtualService/payments-to-ledger', canary_weight_percent=0),
               before=dict(canary_weight_percent=14.14), after=dict(canary_weight_percent=0)),
        D=dict(level='circuit_break', field='retried_requests', target='VirtualService/payments-to-ledger',
               configuration=dict(route='VirtualService/payments-to-ledger', retry_attempts=0),
               before=dict(retry_attempts=2), after=dict(retry_attempts=0)),
    )

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        from application import Application
        self.app = Application(str(Path(self.folder.name) / 'mitigation.db'))
        self.lead = dict(actor='lead', role='team-lead', reason='Reviewed the evidence')
        self.op = dict(actor='op', role='operator', reason='Apply the ladder step')

    def observation(self, report, case, start, end, target=0):
        return {'report_id': report['report_id'], 'scenario': report['scenario'], 'mode': 'simulation',
                'source': 'gateway-edge', 'window': dict(start=start, end=end), 'eligible': 30000, 'errors': 6,
                'configuration': case['configuration'], case['field']: target}

    def executed(self, scenario):
        case = self.CASES[scenario]
        report = self.app.create(scenario)
        step = next(a for a in report['recovery_plan']['actions'] if a['ladder_level'] == case['level'])
        self.assertEqual(step['target'], case['target'])
        self.assertTrue(step['executable'])
        rid = report['report_id']
        planned = self.app.command(rid, 'plan-step', dict(self.op, order=step['order']), scenario + 'plan')
        self.assertEqual(planned['state'], 'AWAITING_APPROVAL')
        self.app.command(rid, 'approve', dict(self.lead, expected_plan_digest=planned['plan_digest']), scenario + 'approve')
        self.app.command(rid, 'execute', self.op, scenario + 'execute')
        while self.app.work_once():
            pass
        return case, self.app.get(rid)

    def test_each_step_runs_to_resolution(self):
        for scenario in self.CASES:
            with self.subTest(scenario=scenario):
                case, report = self.executed(scenario)
                rid = report['report_id']
                self.assertEqual(report['state'], 'VERIFYING')
                for key, value in case['before'].items():
                    self.assertEqual(report['simulation']['before'][key], value)
                for key, value in case['after'].items():
                    self.assertEqual(report['simulation']['after'][key], value)
                not_removed = self.app.command(rid, 'verify', dict(self.op, observation=self.observation(
                    report, case, '2026-12-03T02:05:00+06:00', '2026-12-03T02:10:00+06:00', target=40)), scenario + 'v1')
                self.assertEqual(not_removed['state'], 'PLANNING')
                verified = self.app.command(rid, 'verify', dict(self.op, observation=self.observation(
                    report, case, '2026-12-03T02:10:00+06:00', '2026-12-03T02:15:00+06:00')), scenario + 'v2')
                self.assertTrue(verified['recovery_verified'])
                closed = self.app.command(rid, 'close', self.lead, scenario + 'close')
                self.assertEqual(closed['closures'][-1]['ladder_level'], case['level'])
                self.assertEqual(self.app.store.effect_count(rid), 1)

    def test_undo_restores_the_previous_configuration(self):
        for scenario in self.CASES:
            with self.subTest(scenario=scenario):
                case, report = self.executed(scenario)
                undone = self.app.command(report['report_id'], 'undo-step', dict(self.op, reason='Restore'), scenario + 'undo')
                self.assertEqual(undone['state'], 'PLANNING')
                self.assertEqual(undone['simulation']['after'], undone['ladder_execution']['before'])
                undo = [e for e in self.app.store.domain_history(report['report_id']) if e['type'] == 'action_executed'][-1]
                self.assertTrue(undo['data']['action'].startswith('restore_'))

    def test_preconditions_refuse_without_evidence_or_configuration(self):
        from core import ladder
        for scenario in self.CASES:
            with self.subTest(scenario=scenario):
                case = self.CASES[scenario]
                report = self.app.create(scenario)
                order = next(a['order'] for a in report['recovery_plan']['actions'] if a['ladder_level'] == case['level'])
                with self.assertRaises(ValueError):
                    ladder.select_step(report, order, 'op', 'no mesh context', dict(mesh={}, service='payments-api'))


if __name__ == '__main__':
    unittest.main()
