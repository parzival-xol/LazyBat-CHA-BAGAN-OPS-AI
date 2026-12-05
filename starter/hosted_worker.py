"""Leased hosted-provider work. No database lock is held across network calls."""
from copy import deepcopy
import json
import time
import uuid
from datetime import datetime,timezone

from core.agent import digest
from core.saga import advance_saga,compensate_saga,align_incident
from hosted_integrations import GitHub,ArgoCD
from store import LeaseLost
from adapters import AdapterError,BoundedHTTP


def recovery(report,config,controller):
    """Read measured demo gateway counters and the controller's actual resource."""
    from core.slo import evaluate
    saga=report['git_saga'];patch=saga['plan']['patch']
    sync=next(e for e in reversed(saga['events']) if e['event']=='sync_confirmed')
    after=datetime.fromisoformat(sync['payload']['at']).timestamp()
    if report.get('verification_invalidated_at'):
        after=max(after,datetime.fromisoformat(report['verification_invalidated_at']).timestamp())
    settings=config['recovery']
    actual=controller.configuration(patch['field'])
    if str(actual)!=str(patch['value']):raise ValueError('Live resource does not contain the approved restoration')
    body=BoundedHTTP(settings['endpoint'],retries=0,max_calls=1).request('/observations',params={'after':after})
    if body.get('source')!=settings['source']:raise ValueError('Recovery counter source differs from configured workload')
    samples=body.get('samples',[])
    if not isinstance(samples,list) or len(samples)<301:raise ValueError('Five-minute live recovery hold is not yet available')
    samples=samples[-301:]
    if type(samples[-1].get('at')) not in (int,float) or time.time()-samples[-1]['at']>5:
        raise ValueError('Live recovery sampler is stale; a current final observation is required')
    for sample in samples:
        if (not isinstance(sample,dict) or any(type(sample.get(k)) is not int or sample[k]<0 for k in ('total','errors'))
                or sample['errors']>sample['total'] or type(sample.get('at')) not in (int,float)
                or not after<=sample['at']<=time.time()+1 or str(sample.get('limit'))!=str(patch['value'])):
            raise ValueError('Recovery samples must be fresh, measured and use the restored capacity throughout')
    if any(not .5<=b['at']-a['at']<=1.5 for a,b in zip(samples,samples[1:])) or samples[-1]['at']-samples[0]['at']<300:
        raise ValueError('Recovery hold has gaps or insufficient elapsed time')
    measured=evaluate([s['total'] for s in samples],[s['errors'] for s in samples],objective=report['impact']['objective'],step_seconds=1)
    if measured['burn_rate'] is None or measured['burn_rate']>1 or measured['low_traffic']:
        raise ValueError('Customer-facing recovery has not met the current objective')
    observation=dict(window=dict(start=datetime.fromtimestamp(samples[0]['at'],timezone.utc).isoformat(),
                                end=datetime.fromtimestamp(samples[-1]['at'],timezone.utc).isoformat()),
        configuration={patch['field']:actual},source=body['source'],mode='live-http-counters',sample_count=len(samples))
    return dict(cause_removed=True,symptom_resolved=True,hold_satisfied=True,observation=observation,
        source='provider-resource-and-live-http-counters',evidence=[dict(observation=observation,slo=measured)])


def providers(config,guard):
    settings=config['remediation']
    github=GitHub(settings['repository'],base=settings.get('base','main'),
        required_checks=settings['required_checks'],token_env=settings.get('token_env','GITHUB_TOKEN'),approval_mode=settings.get('approval_mode','github_review'))
    github.guard=guard
    gitops=config.get('gitops')
    controller=ArgoCD(**gitops) if gitops else None
    if controller:controller.guard=guard
    return github,controller


def work_once(app):
    store=app.store
    with store.transaction() as db:
        row=db.execute("""SELECT q.id,q.report_id,q.kind,q.payload,o.config FROM outbox q
            JOIN observations o ON o.report_id=q.report_id
            WHERE q.kind IN ('git_open','hosted_refresh','git_compensate')
            AND (q.status='pending' OR (q.status IN ('running','retry') AND q.lease_until<?))
            AND json_extract(o.config,'$.remediation.adapter')='github' ORDER BY q.id LIMIT 1""",(time.time(),)).fetchone()
        if not row:return False
        oid,rid,kind,raw,config=row;payload=json.loads(raw);config=json.loads(config)
        report=store.get(rid,db);baseline=digest(report);saga=deepcopy(report['git_saga'])
        owner=uuid.uuid4().hex
        db.execute("UPDATE outbox SET status='running',lease_owner=?,lease_until=? WHERE id=?",(owner,time.time()+330,oid))
    def guard():
        with store.transaction() as db:
            if not db.execute("SELECT 1 FROM outbox WHERE id=? AND status='running' AND lease_owner=? AND lease_until>?",(oid,owner,time.time())).fetchone():
                raise LeaseLost('Hosted worker lease lost')
            controls=store.controls(rid,db)
            if config.get('autonomy',{}).get('kill_switch') or controls.get('kill_switch') or controls.get('takeover') or controls.get('level')=='L0':
                raise ValueError('Operator control holds hosted provider writes')
            current=store.get(rid,db)
            if app.expire_approval(db,current):
                db.commit()
                raise ValueError(current['reason'])
            if digest(current)!=baseline:raise ValueError('Incident changed during hosted provider operation; reconcile before retry')
    reserved=[]
    def reserve(phases):
        with store.transaction() as db:
            missing=[]
            for phase in phases:
                key='hosted:'+saga['key']+':'+phase
                prior=db.execute('SELECT plan_digest FROM provider_actions WHERE key=?',(key,)).fetchone()
                if prior and prior[0]!=saga['plan_digest']:raise ValueError('Provider action reservation belongs to another plan')
                if not prior:missing.append((key,phase))
                reserved.append(key)
            if store.action_count(db)+len(missing)>config['budgets']['max_actions_per_hour']:
                raise ValueError('Platform hourly action budget exhausted before provider dispatch')
            for key,phase in missing:
                db.execute('INSERT INTO provider_actions VALUES(?,?,?,?,?,?)',(key,rid,phase,saga['plan_digest'],'reserved',store.now()))
    try:
        guard()
        if kind=='git_open':reserve(['open_pr'])
        elif kind=='hosted_refresh' and saga['status']=='AWAITING_SYNC' and not saga.get('deployed_revision'):reserve(['merge','sync'])
        github,controller=providers(config,guard)
        if kind=='git_open':
            if saga['plan_digest']!=payload['saga_digest']:raise ValueError('Git plan changed after dispatch')
            effect=github.execute(dict(saga['plan']['patch'],key=saga['key'],dry_run=False))
            saga=advance_saga(saga,'open_pr',effect);saga['provider']=effect
        elif kind=='git_compensate':
            provider=saga['provider']
            saga=compensate_saga(saga,{
                'close_pr':lambda _:github.close(provider['pr_number'],saga['revision']),
                'revoke_approval':lambda _:dict(status='HELD',reason='Provider review remains historical; a new head needs a new approval'),
                'invalidate_ci':lambda _:dict(status='HELD',reason='Historical provider CI cannot be erased'),
                'undo_sync':lambda _:dict(status='HELD',reason='Deploy a separately approved compensating Git PR')})
        else:
            if payload.get('expected_git_plan_digest')!=saga['plan_digest']:raise ValueError('Reload the exact Git plan before requesting provider work')
            number=saga['provider']['pr_number'];head=saga['revision']
            if saga['status']=='AWAITING_APPROVAL':
                review=github.approval(number,head,saga['plan_digest'])
                saga=advance_saga(saga,'approve',dict(review,plan_digest=saga['plan_digest'],role='github-'+review.get('repository_permission','reviewer'),at=store.now(),rationale=payload['reason']))
            elif saga['status']=='AWAITING_CI':
                saga=advance_saga(saga,'ci_pass',github.ci(number,head))
            elif saga['status']=='AWAITING_SYNC':
                if controller is None:raise ValueError('Configure the real GitOps controller before merging')
                if not saga.get('deployed_revision'):
                    # Check application identity before changing desired state.
                    controller.application_state()
                    merged=github.merge(number,head,saga['plan_digest'])
                    saga['deployed_revision']=merged['deployed_revision']
                    saga['sync_request']=controller.sync(saga['deployed_revision'])
                else:
                    observed=controller.observe(saga['deployed_revision'])
                    finished=datetime.fromisoformat(observed['finished_at'].replace('Z','+00:00'))
                    if finished.tzinfo is None or finished.timestamp()>time.time()+5:raise ValueError('Controller reconciliation timestamp is invalid')
                    approval=next(e for e in reversed(saga['events']) if e['event']=='approve')
                    hold_start=max(finished,datetime.fromisoformat(approval['payload']['at']))
                    saga=advance_saga(saga,'sync_confirmed',dict(observed,revision=head,deployed_revision=saga['deployed_revision'],at=hold_start.isoformat(),observed_at=store.now()))
            elif saga['status']=='VERIFYING':
                if controller is None:raise ValueError('Live controller is required for recovery verification')
                controller.observe(saga['deployed_revision'])
                verified=recovery(report,config,controller)
                saga=advance_saga(saga,'verify',verified)
                report.update(executed=True,git_verification=verified,verification_invalidated=False)
            else:raise ValueError('Provider observation is not available in this saga state')
        guard()
        with store.transaction() as db:
            if not db.execute("SELECT 1 FROM outbox WHERE id=? AND lease_owner=? AND status='running' AND lease_until>?",(oid,owner,time.time())).fetchone():
                raise LeaseLost('Hosted worker lease lost before recording provider result')
            if digest(store.get(rid,db))!=baseline:raise ValueError('Incident changed before recording hosted result')
            report['git_saga']=saga
            if saga['status'] in ('AWAITING_CI','AWAITING_SYNC'):
                report.update(approval_required=False)
            elif saga['status'] in ('VERIFYING','VERIFIED'):
                report.update(executed=True,approval_required=False)
            align_incident(report,payload.get('actor') or 'provider-api',f"Git saga {saga['status']} observed at the provider.")
            report['provider_observation']=dict(status='observed',source='provider-api',at=store.now())
            for key in reserved:db.execute("UPDATE provider_actions SET status='accepted' WHERE key=?",(key,))
            store.save(db,report,kind+'_provider_observed',dict(source='provider-api',actor=payload['actor'],role=payload['role'],reason=payload['reason']))
            db.execute("UPDATE outbox SET status='delivered',lease_owner=NULL,lease_until=NULL WHERE id=?",(oid,))
        return True
    except Exception as error:
        with store.transaction() as db:
            owned=db.execute("SELECT 1 FROM outbox WHERE id=? AND lease_owner=? AND status='running' AND lease_until>?",(oid,owner,time.time())).fetchone()
            if owned:
                attempt=payload.get('_provider_attempt',0)+1
                transient=isinstance(error,AdapterError) and (error.status is None or error.status==429 or error.status>=500)
                retry=transient and attempt<=3
                payload['_provider_attempt']=attempt
                status='retry' if retry else 'refused'
                db.execute("UPDATE outbox SET status=?,error=?,lease_owner=NULL,lease_until=?,payload=? WHERE id=? AND lease_owner=?",
                    (status,str(error),time.time()+min(5*2**attempt,30) if retry else None,json.dumps(payload),oid,owner))
                current=store.get(rid,db)
                current['provider_observation']=dict(status=status,reason=str(error),attempt=attempt)
                store.save(db,current,'hosted_provider_'+status,dict(source='provider-api',reason=str(error)))
        return True
