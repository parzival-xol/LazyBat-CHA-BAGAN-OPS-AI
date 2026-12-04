import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'starter'))


class ApplicationTest(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path=str(Path(self.folder.name)/'shared.db')

    def app(self):
        self.assertIsNotNone(importlib.util.find_spec('application'),'Application command port is missing')
        from application import Application
        return Application(self.path)

    def payload(self):return dict(actor='operator',role='team-lead',reason='Reviewed evidence')

    def approve(self,app,rid,key='approve'):
        from scenario_a import plan_digest
        return app.command(rid,'approve',dict(self.payload(),expected_plan_digest=plan_digest(app.get(rid))),key)

    def test_two_instances_and_worker_apply_replayed_action_once(self):
        app=self.app();other=self.app()
        incident=app.create('F');rid=incident['report_id']
        self.approve(app,rid,'approval-1')
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda a:a.command(rid,'execute',self.payload(),'execution-1'),[app,other]))
        self.assertEqual(results[0],results[1])
        self.assertTrue(any(e['kind']=='command_replayed' for e in app.store.history(rid)))
        self.assertFalse(app.get(rid)['executed'])
        self.assertTrue(app.work_once())
        for _ in range(6):other.work_once()
        self.assertTrue(other.get(rid)['executed'])
        self.assertEqual(app.store.effect_count(rid),1)
        with self.assertRaises(ValueError):app.command(rid,'confirm-attribution',self.payload(),'late-confirm')
        self.assertEqual(app.get(rid),app.store.rebuild(rid))
        app.command(rid,'execute',self.payload(),'new-key-same-action')
        app.work_once()
        self.assertEqual(app.store.effect_count(rid),1)

    def test_same_key_different_command_is_rejected(self):
        app=self.app();rid=app.create('F')['report_id']
        self.approve(app,rid,'one')
        with self.assertRaises(ValueError):app.command(rid,'reject',self.payload(),'one')

    def test_follow_up_exposes_reviewed_digest_and_refuses_stale_approval(self):
        app=self.app();rid=app.create('M')['report_id']
        self.approve(app,rid)
        app.command(rid,'execute',self.payload(),'execute')
        for _ in range(8):app.work_once()
        app.command(rid,'verify',dict(self.payload(),fixture_history=True),'verify')
        plan=dict(route='/v1/payments/charge',admit_percent=80,duration_seconds=300)
        shown=app.command(rid,'plan-follow-up',dict(self.payload(),plan=plan),'plan')
        digest=shown['follow_up_digest']
        edited=app.command(rid,'plan-follow-up',dict(self.payload(),plan=dict(plan,admit_percent=70)),'edit')
        self.assertNotEqual(digest,edited['follow_up_digest'])
        with self.assertRaises(ValueError):
            app.command(rid,'approve-follow-up',dict(self.payload(),expected_follow_up_digest=digest),'stale')
        approved=app.command(rid,'approve-follow-up',dict(self.payload(),expected_follow_up_digest=edited['follow_up_digest']),'approve-follow-up')
        self.assertEqual(approved['follow_up']['state'],'APPROVED')
        reopened=app.command(rid,'plan-follow-up',dict(self.payload(),plan=plan),'edit-again')
        with patch('application.time.time',return_value=4_000_000_000):
            with self.assertRaisesRegex(ValueError,'timed out'):
                app.command(rid,'approve-follow-up',dict(self.payload(),expected_follow_up_digest=reopened['follow_up_digest']),'late-follow')
        self.assertEqual(app.store.get(rid)['follow_up']['state'],'ESCALATED')

    def test_viewer_cannot_approve_and_kill_switch_blocks_queued_write(self):
        app=self.app();rid=app.create('F')['report_id']
        with self.assertRaises(PermissionError):
            app.command(rid,'approve',dict(self.payload(),role='viewer'),'bad')
        self.approve(app,rid)
        app.command(rid,'execute',self.payload(),'execute')
        app.command(rid,'controls',dict(self.payload(),kill_switch=True),'stop')
        app.work_once()
        self.assertFalse(app.get(rid)['executed'])
        self.assertEqual(app.store.effect_count(rid),0)

    def test_edited_plan_invalidates_approval_and_correction_is_preserved(self):
        app=self.app();rid=app.create('F')['report_id']
        self.approve(app,rid)
        report=app.command(rid,'edit-plan',dict(self.payload(),proposal={
            'trafficPolicy.connectionPool.tcp.maxConnections':'200'}),'edit')
        self.assertEqual(report['state'],'AWAITING_APPROVAL')
        self.assertNotIn('approval',report)
        with self.assertRaises(ValueError):app.command(rid,'execute',self.payload(),'execute')
        self.assertTrue(any(e['kind']=='plan_edited' for e in app.store.history(rid)))

    def test_recompute_uses_stored_observations_without_losing_history(self):
        app=self.app();rid=app.create('A')['report_id']
        before=len(app.store.history(rid))
        report=app.command(rid,'recompute',dict(self.payload(),objective=.99),'recompute')
        self.assertAlmostEqual(report['impact']['burn_5m'],14.2)
        self.assertEqual(len(app.store.history(rid)),before+1)

    def test_worker_runs_bounded_trajectory_and_operator_correction_changes_later_decision(self):
        app=self.app();rid=app.create('A')['report_id']
        app.command(rid,'run-agent',self.payload(),'agent')
        app.work_once()
        report=app.get(rid)
        self.assertGreaterEqual(len(report['agent']['trajectory']),4)
        self.assertFalse(report['executed'])
        self.assertTrue(any(s['tool']=='propose_plan' for s in report['agent']['trajectory']))
        app.command(rid,'correct-attribution',dict(self.payload(),correction='Check shared waypoint ownership'),'correction')
        later=app.create('A')
        self.assertEqual(later['state'],'NEEDS_REVIEW')
        self.assertTrue(later['learning']['changed_decision'])

    def test_new_run_key_cannot_reset_incident_agent_budget(self):
        app=self.app();rid=app.create('A')['report_id']
        for key in ('first','second'):
            app.command(rid,'run-agent',self.payload(),key)
            app.work_once()
        steps=[e for e in app.store.history(rid) if e['kind']=='agent_step']
        self.assertLessEqual(len(steps),12)

    def test_only_one_active_agent_job_per_incident(self):
        app=self.app();rid=app.create('A')['report_id']
        app.command(rid,'run-agent',self.payload(),'first')
        with self.assertRaises(ValueError):app.command(rid,'run-agent',self.payload(),'second')

    def test_stale_client_cannot_approve_concurrently_edited_plan(self):
        app=self.app();rid=app.create('F')['report_id']
        from scenario_a import plan_digest
        old=plan_digest(app.get(rid))
        app.command(rid,'edit-plan',dict(self.payload(),proposal={'trafficPolicy.connectionPool.tcp.maxConnections':'200'}),'edit')
        with self.assertRaises(ValueError):
            app.command(rid,'approve',dict(self.payload(),expected_plan_digest=old),'stale')

    def test_hourly_limit_does_not_count_old_effects(self):
        app=self.app();rid=app.create('F')['report_id']
        self.approve(app,rid)
        with app.store.transaction() as db:
            for i in range(3):
                db.execute("INSERT INTO effects VALUES(?,?,?,strftime('%Y-%m-%dT%H:%M:%f+00:00','now','-2 hours'))",(str(i),rid,'{}'))
        app.command(rid,'execute',self.payload(),'execute')
        app.work_once()
        self.assertTrue(app.get(rid)['executed'])

    def test_expired_worker_cannot_overwrite_replacement(self):
        app=self.app();rid=app.create('A')['report_id']
        app.command(rid,'run-agent',self.payload(),'agent')
        began=Event();release=Event();calls=[]
        def investigate(*args,**kwargs):
            calls.append(1)
            if len(calls)==1:
                began.set();release.wait(5)
                return dict(status='COMPLETED',trajectory=[],marker='stale')
            return dict(status='COMPLETED',trajectory=[],marker='replacement')
        with patch('agent_runner.investigate',side_effect=investigate),ThreadPoolExecutor(1) as pool:
            old=pool.submit(app.work_once)
            self.assertTrue(began.wait(3))
            with app.store.transaction() as db:db.execute('UPDATE outbox SET lease_until=0')
            self.app().work_once();release.set();old.result(3)
        self.assertEqual(app.get(rid)['agent']['marker'],'replacement')

    def test_git_saga_opens_real_field_pr_then_requires_matching_ci_and_sync(self):
        repo=Path(self.folder.name)/'mesh';repo.mkdir()
        manifest=repo/'destinationrules/ledger-service.yaml';manifest.parent.mkdir()
        manifest.write_text('trafficPolicy:\n  connectionPool:\n    tcp:\n      maxConnections: 20\n    http:\n      http1MaxPendingRequests: 10\n')
        for args in [('init',),('add','.'),('-c','user.name=demo','-c','user.email=demo@localhost','commit','-m','seed')]:
            subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True)
        before=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'])
        from application import Application
        app=Application(self.path,dict(remediation=dict(adapter='git_pr',repository=str(repo))))
        rid=app.create('A')['report_id']
        planned=app.command(rid,'plan-git',dict(self.payload(),field='trafficPolicy.connectionPool.tcp.maxConnections'),'plan')
        app.command(rid,'open-pr',self.payload(),'open')
        app.work_once()
        saga=app.get(rid)['git_saga']
        self.assertEqual(saga['status'],'AWAITING_APPROVAL')
        self.assertTrue(Path(saga['pr']).exists())
        approved=app.command(rid,'git-event',dict(self.payload(),event='approve',plan_digest=saga['plan_digest']),'approval')['git_saga']
        with self.assertRaises(ValueError):
            app.command(rid,'git-event',dict(self.payload(),event='ci_pass',revision='wrong'),'bad-ci')
        app.command(rid,'git-event',dict(self.payload(),event='ci_pass',revision=saga['revision']),'ci')
        with patch('store.Store.now',return_value='2026-12-04T00:00:00+00:00'):
            report=app.command(rid,'git-event',dict(self.payload(),event='sync_confirmed',revision=saga['revision']),'sync')
        self.assertEqual(report['git_saga']['status'],'VERIFYING')
        observation=dict(totals=[i*1000 for i in range(6)],errors=[0]*6,
                         configuration={'trafficPolicy.connectionPool.tcp.maxConnections':'200'},
                         window=dict(start='2026-12-04T00:00:00+00:00',end='2026-12-04T00:05:00+00:00'))
        verified=app.command(rid,'git-event',dict(self.payload(),event='verify',observation=observation),'verify')
        self.assertEqual(verified['git_saga']['status'],'VERIFIED')
        original_plan=json.loads(json.dumps(verified['git_saga']['plan']))
        original_verification=json.loads(json.dumps(verified['git_verification']))
        with patch('store.Store.now',return_value='2026-12-04T00:06:00+00:00'):
            recomputed=app.command(rid,'recompute',dict(self.payload(),objective=.99),'new-objective')
        self.assertEqual(recomputed['git_saga']['status'],'VERIFYING')
        self.assertEqual(recomputed['git_saga']['plan'],original_plan)
        self.assertEqual(recomputed['git_saga']['revision'],saga['revision'])
        self.assertEqual(recomputed['git_verification'],original_verification)
        with self.assertRaises(ValueError):app.command(rid,'close',self.payload(),'premature-close')
        app.command(rid,'git-event',dict(self.payload(),event='verify',observation=observation),'verify')
        self.assertEqual(app.get(rid)['git_saga']['status'],'VERIFYING')
        with self.assertRaises(ValueError):
            app.command(rid,'git-event',dict(self.payload(),event='verify',observation=observation),'old-window')
        before_change={**observation,'window':dict(start='2026-12-04T00:05:00+00:00',end='2026-12-04T00:10:00+00:00')}
        with self.assertRaises(ValueError):
            app.command(rid,'git-event',dict(self.payload(),event='verify',observation=before_change),'before-change')
        future={**observation,'window':dict(start='2099-12-04T00:06:00+00:00',end='2099-12-04T00:11:00+00:00')}
        with self.assertRaises(ValueError):
            app.command(rid,'git-event',dict(self.payload(),event='verify',observation=future),'future-window')
        fresh={**observation,'window':dict(start='2026-12-04T00:06:00+00:00',end='2026-12-04T00:11:00+00:00')}
        verified=app.command(rid,'git-event',dict(self.payload(),event='verify',observation=fresh),'new-verification')
        self.assertEqual(verified['git_saga']['status'],'VERIFIED')
        self.assertEqual(verified['git_verification']['evidence'][0]['slo']['objective'],.99)
        self.assertFalse(verified['verification_invalidated'])
        self.assertEqual(verified['git_saga']['plan'],original_plan)
        previous=[e for e in app.store.history(rid) if e['kind']=='git_verify']
        self.assertEqual(len(previous),2)
        self.assertEqual(previous[0]['snapshot']['git_verification'],original_verification)
        self.assertEqual(app.command(rid,'close',self.payload(),'close')['state'],'CLOSED')
        self.assertEqual(subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD']),before)
        self.assertIn('maxConnections: 20',manifest.read_text())

    def test_fresh_missing_query_evidence_prevents_old_fixture_action(self):
        app=self.app();rid=app.create('F')['report_id'];self.approve(app,rid)
        app.command(rid,'controls',dict(self.payload(),level='L2'),'level')
        from adapters import build_adapters,FixtureQuery
        def contradictory(config,data):
            ports=build_adapters(config,data)
            ports['metrics']=FixtureQuery([],'metrics')
            return ports
        app.command(rid,'run-agent',self.payload(),'agent')
        with patch('agent_runner.build_adapters',side_effect=contradictory):app.work_once()
        app.work_once()
        report=app.get(rid)
        self.assertFalse(report['executed'])
        self.assertTrue(report['agent_review_required'])

    def test_approval_timeout_escalates_without_executing(self):
        app=self.app();rid=app.create('F')['report_id']
        with app.store.transaction() as db:
            report=app.store.get(rid,db)
            report['approval_requested_at']='2020-01-01T00:00:00+00:00'
            app.store.save(db,report,'test_timeout_injected')
        app.work_once()
        self.assertEqual(app.get(rid)['state'],'ESCALATED')
        self.assertFalse(app.get(rid)['executed'])

    def test_queue_is_bound_to_original_plan_and_fresh_evidence(self):
        for edit in (True,False):
            app=self.app();rid=app.create('F')['report_id']
            if app.get(rid)['state']=='NEEDS_REVIEW':
                app.command(rid,'confirm-attribution',self.payload(),'review-prior-edit')
            self.approve(app,rid,f'approve-{edit}')
            app.command(rid,'execute',self.payload(),f'queue-{edit}')
            if edit:
                app.command(rid,'edit-plan',dict(self.payload(),proposal={'trafficPolicy.connectionPool.tcp.maxConnections':'200'}),'edit')
                self.approve(app,rid,'approve-edit')
            else:
                with app.store.transaction() as db:
                    report=app.store.get(rid,db);report['agent_review_required']=True
                    app.store.save(db,report,'contradictory_evidence')
            app.work_once()
            self.assertFalse(app.get(rid)['executed'])

    def test_cli_cannot_approve_after_deadline_before_worker_sweep(self):
        from application import Application
        app=Application(self.path,dict(approvals=dict(timeout_minutes=0,on_timeout='escalate')))
        rid=app.create('F')['report_id']
        result=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'starter/scenario_a.py'),
                'F','--db',self.path,'--approve','--report-id',str(rid),'--actor','lead','--reason','Late approval'],
                capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(app.store.get(rid)['state'],'ESCALATED')
        self.assertEqual(app.store.effect_count(rid),0)

    def test_rejected_incident_cannot_start_agent(self):
        app=self.app();rid=app.create('F')['report_id']
        app.command(rid,'reject',self.payload(),'reject')
        with self.assertRaises(ValueError):app.command(rid,'run-agent',self.payload(),'agent')

    def test_tightened_objective_invalidates_old_verification(self):
        app=self.app();rid=app.create('F')['report_id'];self.approve(app,rid)
        app.command(rid,'execute',self.payload(),'execute');app.work_once()
        app.command(rid,'recompute',dict(self.payload(),objective=.99),'loosen')
        observation=json.loads((Path(__file__).resolve().parents[1]/'starter/post-rollback.example.json').read_text())
        observation.update(report_id=rid,errors=150)
        app.command(rid,'verify',dict(self.payload(),observation=observation),'verify')
        report=app.command(rid,'recompute',dict(self.payload(),objective=.999),'tighten')
        with self.assertRaises(ValueError):app.command(rid,'close',self.payload(),'close')

    def test_operator_approval_resumes_without_repeating_entire_investigation(self):
        app=self.app();rid=app.create('A')['report_id']
        app.command(rid,'run-agent',self.payload(),'investigate');app.work_once()
        self.assertEqual(app.get(rid)['agent']['status'],'NEEDS_REVIEW')
        app.command(rid,'confirm-attribution',self.payload(),'confirm')
        self.approve(app,rid)
        app.command(rid,'controls',dict(self.payload(),level='L2'),'level')
        app.command(rid,'run-agent',self.payload(),'resume');app.work_once();app.work_once()
        report=app.get(rid)
        self.assertTrue(report['executed'])
        self.assertLessEqual(len(report['agent']['trajectory']),12)

    def test_same_safe_action_is_held_at_l2_and_executes_at_l3(self):
        app=self.app();rid=app.create('A')['report_id']
        app.command(rid,'controls',dict(self.payload(),level='L2'),'l2')
        app.command(rid,'run-agent',dict(self.payload(),safe_action='refresh'),'agent-l2');app.work_once()
        self.assertEqual(app.store.effect_count(rid),0)
        app.command(rid,'controls',dict(self.payload(),level='L3'),'l3')
        app.command(rid,'run-agent',dict(self.payload(),safe_action='refresh'),'agent-l3');app.work_once()
        self.assertEqual(app.store.effect_count(rid),1)
        self.assertFalse(app.get(rid)['executed'])

    def test_cli_cannot_bypass_shared_fresh_evidence_hold(self):
        app=self.app();rid=app.create('F')['report_id'];self.approve(app,rid)
        with app.store.transaction() as db:
            report=app.store.get(rid,db);report['agent_review_required']=True
            app.store.save(db,report,'fresh_evidence_hold')
        result=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'starter/scenario_a.py'),
                               'F','--db',self.path,'--report-id',str(rid),'--execute','--actor','lead','--reason','Attempt bypass'],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(app.store.effect_count(rid),0)


if __name__=='__main__':unittest.main()
