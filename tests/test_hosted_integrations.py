import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'starter'))
from hosted_integrations import GitHub, ArgoCD


SHA='a'*40
MERGE='b'*40


class Transport:
    def __init__(self,responses):self.responses=iter(responses);self.calls=[]
    def request(self,path,**kwargs):
        self.calls.append((path,kwargs))
        result=next(self.responses)
        if isinstance(result,Exception):raise result
        return result


def pull(head=SHA):
    return dict(number=3,state='open',head=dict(sha=head,repo=dict(full_name='team/mesh')),
                base=dict(ref='main',repo=dict(full_name='team/mesh')),html_url='https://github.com/team/mesh/pull/3')


class HostedContracts(unittest.TestCase):
    def github(self,responses):
        transport=Transport(responses)
        return GitHub('team/mesh',token='secret-test',required_checks=['tests'],transport=transport),transport

    def test_ci_requires_exact_head_and_successful_named_actions_check(self):
        good=dict(name='tests',head_sha=SHA,status='completed',conclusion='success',app=dict(slug='github-actions'),id=4)
        client,transport=self.github([pull(),dict(total_count=1,check_runs=[good])])
        self.assertEqual(client.ci(3,SHA)['revision'],SHA)
        self.assertEqual(transport.calls[0][1]['headers']['Authorization'],'Bearer secret-test')
        for change in (dict(conclusion='failure'),dict(status='in_progress'),dict(head_sha=MERGE),dict(app=dict(slug='untrusted'))):
            client,_=self.github([pull(),dict(total_count=1,check_runs=[dict(good,**change)])])
            with self.assertRaises(ValueError):client.ci(3,SHA)

    def test_missing_checks_and_changed_pr_head_are_held(self):
        for responses in ([pull(),dict(total_count=0,check_runs=[])],[pull(MERGE)]):
            client,_=self.github(responses)
            with self.assertRaises(ValueError):client.ci(3,SHA)

    def test_latest_human_review_must_approve_exact_head(self):
        review=dict(id=1,state='APPROVED',commit_id=SHA,user=dict(login='lead',type='User'))
        client,_=self.github([pull(),[review],dict(permission='write')])
        self.assertEqual(client.approval(3,SHA)['actor'],'lead')
        for newer in (dict(review,id=2,state='CHANGES_REQUESTED'),dict(review,id=2,commit_id=MERGE),dict(review,id=2,user=dict(login='lead',type='Bot'))):
            client,_=self.github([pull(),[review,newer]])
            with self.assertRaises(ValueError):client.approval(3,SHA)

    def test_public_reader_review_is_not_an_operator_approval(self):
        review=dict(id=1,state='APPROVED',commit_id=SHA,user=dict(login='reader',type='User'))
        client,_=self.github([pull(),[review],dict(permission='read')])
        with self.assertRaises(ValueError):client.approval(3,SHA)

    def test_authenticated_application_approval_is_exact_plan_and_actor_bound(self):
        status=dict(context='cha-bagan/human-approval',state='success',description='Approved plan '+('c'*64),
                    creator=dict(login='owner',type='User'),id=9,target_url='https://github.com/team/mesh/pull/3')
        transport=Transport([pull(),[status],dict(permission='admin')])
        client=GitHub('team/mesh',token='test',required_checks=['tests'],transport=transport,approval_mode='application_status')
        receipt=client.approval(3,SHA,'c'*64)
        self.assertEqual(receipt['source'],'github-application-approval')
        self.assertEqual(receipt['actor'],'owner')
        for change in (dict(state='failure'),dict(description='Approved plan '+('d'*64)),dict(creator=dict(login='bot',type='Bot'))):
            client.transport=Transport([pull(),[dict(status,**change)]])
            with self.assertRaises(ValueError):client.approval(3,SHA,'c'*64)

    def test_provider_and_revision_validation_precedes_requests(self):
        for repository in ('https://github.com/team/mesh','../mesh','team/mesh/extra'):
            with self.assertRaises(ValueError):GitHub(repository,token='test',required_checks=['tests'])
        client,transport=self.github([])
        with self.assertRaises(ValueError):client.ci(3,'main')
        self.assertEqual(transport.calls,[])

    def test_controller_success_must_match_merged_revision_repository_and_health(self):
        good=dict(spec=dict(project='demo',source=dict(repoURL='https://github.com/team/mesh',targetRevision='main')),
                  status=dict(sync=dict(status='Synced',revision=MERGE),health=dict(status='Healthy'),
                              operationState=dict(phase='Succeeded',finishedAt='2026-12-04T12:00:00Z',syncResult=dict(revision=MERGE))))
        transport=Transport([good]);client=ArgoCD('https://argocd.example','demo-app','demo','https://github.com/team/mesh',token='test',transport=transport)
        self.assertEqual(client.observe(MERGE)['revision'],MERGE)
        from copy import deepcopy
        for key,value in (('sync','wrong'),('health','Degraded'),('operation','Running'),('repository','https://github.com/other/repo')):
            broken=deepcopy(good)
            if key=='sync':broken['status']['sync']['revision']=SHA
            elif key=='health':broken['status']['health']['status']=value
            elif key=='operation':broken['status']['operationState']['phase']=value
            else:broken['spec']['source']['repoURL']=value
            client.transport=Transport([broken])
            with self.assertRaises(ValueError):client.observe(MERGE)

    def test_auto_sync_is_observed_without_forcing_a_conflicting_manual_revision(self):
        app=dict(spec=dict(project='demo',source=dict(repoURL='https://github.com/team/mesh',targetRevision='main'),syncPolicy=dict(automated={})))
        transport=Transport([app]);client=ArgoCD('https://argocd.example','demo-app','demo','https://github.com/team/mesh',token='test',transport=transport)
        self.assertEqual(client.sync(MERGE)['mode'],'auto-sync-observe')
        self.assertEqual(len(transport.calls),1)

    def test_live_mode_cannot_accept_operator_asserted_ci_or_sync(self):
        from application import Application
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            app=Application(str(Path(folder)/'audit.db'),dict(remediation=dict(adapter='github',repository='team/mesh',required_checks=['tests'])))
            report=app.create('A');rid=report['report_id']
            payload=dict(actor='lead',role='team-lead',reason='Review live provenance')
            app.command(rid,'plan-git',dict(payload,field='trafficPolicy.connectionPool.tcp.maxConnections'),'plan')
            for event in ('ci_pass','sync_confirmed','approve','verify'):
                with self.assertRaisesRegex(ValueError,'provider'):
                    app.command(rid,'git-event',dict(payload,event=event),'manual-'+event)

    def test_hosted_pr_uses_outbox_and_provider_result_outside_store_lock(self):
        from application import Application
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            app=Application(str(Path(folder)/'audit.db'),dict(remediation=dict(adapter='github',repository='team/mesh',required_checks=['tests'])))
            rid=app.create('A')['report_id'];payload=dict(actor='lead',role='team-lead',reason='Publish reviewed restoration')
            app.command(rid,'plan-git',dict(payload,field='trafficPolicy.connectionPool.tcp.maxConnections'),'plan')
            app.command(rid,'open-pr',payload,'open')
            class Provider:
                def execute(self,command):
                    # Another connection must be usable during the remote operation.
                    self_report=app.get(rid)
                    assert self_report['git_saga']['status']=='PLANNED'
                    return dict(revision=SHA,pr='https://github.com/team/mesh/pull/3',pr_number=3,publication='github')
                def approval(self,number,head,plan_digest):
                    return dict(actor='reviewer',revision=head,repository_permission='write',source='github-review')
            with patch('hosted_worker.providers',return_value=(Provider(),None)):
                self.assertTrue(app.work_once())
            saga=app.get(rid)['git_saga']
            self.assertEqual(saga['status'],'AWAITING_APPROVAL')
            self.assertEqual(saga['provider']['pr_number'],3)
            app.command(rid,'observe-git',dict(payload,expected_git_plan_digest=saga['plan_digest']),'review')
            with patch('hosted_worker.providers',return_value=(Provider(),None)):app.work_once()
            self.assertEqual(app.get(rid)['state'],'EXECUTING')
            with self.assertRaisesRegex(ValueError,'provider'):
                app.command(rid,'execute',payload,'cannot-simulate-hosted')

    def test_real_recovery_requires_fresh_actual_counter_hold_and_current_field(self):
        from hosted_worker import recovery
        from datetime import datetime,timezone
        import time
        end=time.time()-1;start=end-302
        report=dict(impact=dict(objective=.999),git_saga=dict(plan=dict(patch=dict(field='data.maxConnections',value='20')),
            events=[dict(event='sync_confirmed',payload=dict(at=datetime.fromtimestamp(start,timezone.utc).isoformat()))]))
        samples=[dict(at=end-301+i,total=i*10,errors=0,limit=20) for i in range(302)]
        config=dict(recovery=dict(endpoint='http://demo.example',source='cha-bagan-real-http-demo'))
        class Controller:
            def configuration(self,field):return '20'
        with patch('hosted_worker.BoundedHTTP',return_value=Transport([dict(source='cha-bagan-real-http-demo',samples=samples)])):
            self.assertTrue(recovery(report,config,Controller())['symptom_resolved'])
        for broken in (samples[-50:], [dict(s,errors=s['total']) for s in samples], [dict(s,limit=1) for s in samples]):
            with patch('hosted_worker.BoundedHTTP',return_value=Transport([dict(source='cha-bagan-real-http-demo',samples=broken)])):
                with self.assertRaises(ValueError):recovery(report,config,Controller())
        stale=[dict(s,at=s['at']-3600) for s in samples]
        from copy import deepcopy
        old_report=deepcopy(report)
        old_report['git_saga']['events'][0]['payload']['at']=datetime.fromtimestamp(start-3600,timezone.utc).isoformat()
        with patch('hosted_worker.BoundedHTTP',return_value=Transport([dict(source='cha-bagan-real-http-demo',samples=stale)])):
            with self.assertRaises(ValueError):recovery(old_report,config,Controller())

    def test_ambiguous_provider_timeout_retries_the_same_saga_command(self):
        from application import Application
        from adapters import AdapterError
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            app=Application(str(Path(folder)/'audit.db'),dict(remediation=dict(adapter='github',repository='team/mesh',required_checks=['tests'])))
            rid=app.create('A')['report_id'];payload=dict(actor='lead',role='team-lead',reason='Review retry identity')
            app.command(rid,'plan-git',dict(payload,field='trafficPolicy.connectionPool.tcp.maxConnections'),'plan')
            app.command(rid,'open-pr',payload,'open')
            commands=[]
            class Provider:
                def execute(self,command):
                    commands.append(command)
                    if len(commands)==1:raise AdapterError('Timeout after provider accepted request')
                    return dict(revision=SHA,pr='https://github.com/team/mesh/pull/3',pr_number=3,publication='github')
            with patch('hosted_worker.providers',return_value=(Provider(),None)):
                app.work_once()
                with app.store.transaction() as db:
                    state=db.execute("SELECT status FROM outbox WHERE kind='git_open'").fetchone()[0]
                    self.assertEqual(state,'retry')
                    db.execute("UPDATE outbox SET lease_until=0 WHERE kind='git_open'")
                app.work_once()
            self.assertEqual(commands[0],commands[1])
            self.assertEqual(app.get(rid)['git_saga']['status'],'AWAITING_APPROVAL')

    def test_hosted_proposal_cannot_bypass_shared_hourly_budget(self):
        from application import Application
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            app=Application(str(Path(folder)/'audit.db'),dict(remediation=dict(adapter='github',repository='team/mesh',required_checks=['tests'])))
            rid=app.create('A')['report_id'];payload=dict(actor='lead',role='team-lead',reason='Check global budget')
            app.command(rid,'plan-git',dict(payload,field='trafficPolicy.connectionPool.tcp.maxConnections'),'plan')
            with app.store.transaction() as db:
                for i in range(3):db.execute('INSERT INTO effects VALUES(?,?,?,?)',(str(i),rid,'{}',app.store.now()))
            app.command(rid,'open-pr',payload,'open')
            calls=[]
            class Provider:
                def execute(self,command):
                    calls.append(command)
                    return dict(revision=SHA,pr='https://github.com/team/mesh/pull/3',pr_number=3)
            with patch('hosted_worker.providers',return_value=(Provider(),None)):
                app.work_once()
            self.assertEqual(calls,[])
            self.assertIn('budget',app.get(rid)['provider_observation']['reason'])


if __name__=='__main__':unittest.main()
