"""IncidentCommand application service shared by CLI, HTTP and the separate worker."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import uuid
import yaml

from store import Store,LeaseLost
from core.agent import digest, replay_faults
from core.load_shedding import expire,transition as follow_transition,digest as follow_digest
from scenario_a import run, transition, DEFAULT_CONFIG, plan_digest
from scenario_m import build as build_m,recorded_revert
from load_fixture import load_source
from core.incidents import finalize
from core.learning import apply_corrections
from platform_health import PlatformHealth
from core.saga import plan_git_remediation,new_saga,advance_saga,compensate_saga,align_incident
from core import lifecycle as lc
from core.events import record
from core import ladder
from budgets import BudgetLedger


class Application:
    def __init__(self,path,config=None):
        self.store=Store(path)
        defaults=yaml.safe_load((Path(__file__).parent/'config/agent.example.yaml').read_text())
        self.config={**yaml.safe_load(DEFAULT_CONFIG.read_text()),**defaults,**(config or {})}
        self.health=PlatformHealth(os.getenv('OTEL_COLLECTOR_ENDPOINT'))
        self.notification_sinks={}

    def platform_status(self):
        with self.store.transaction() as db:
            heartbeat=db.execute("SELECT body FROM settings WHERE key='worker'").fetchone()
            at=json.loads(heartbeat[0]).get('heartbeat') if heartbeat else None
            worker_at=datetime.fromisoformat(at).timestamp() if at else None
            oldest,depth=db.execute("SELECT min(created_at),count(*) FROM outbox WHERE status IN ('pending','running') AND kind!='notification'").fetchone()
            good=db.execute("SELECT count(*) FROM outbox WHERE status='delivered' AND kind NOT IN ('notification','agent')").fetchone()[0]
            bad=db.execute("SELECT count(*) FROM outbox WHERE status='refused' AND kind NOT IN ('notification','agent')").fetchone()[0]
            observed=db.execute("SELECT body FROM settings WHERE key='platform-health-signals'").fetchone()
            signals=json.loads(observed[0]) if observed else {}
            previous=db.execute("SELECT body FROM settings WHERE key='platform-alerts'").fetchone()
            previous_alerts=json.loads(previous[0]) if previous else {}
            self.health.alerts=previous_alerts
            status=self.health.snapshot(worker_heartbeat=worker_at,platform_heartbeat=worker_at,
                queue_depth=depth,queue_age_seconds=max(0,time.time()-datetime.fromisoformat(oldest).timestamp()) if oldest else 0,
                action_success=good,action_failure=bad,
                page_burn=signals.get('page_burn',previous_alerts.get('page_burn',{}).get('firing',False)),
                controller_reverted=signals.get('controller_reverted',previous_alerts.get('controller_reverted',{}).get('firing',False)),
                backend_available=signals.get('backend_available',True),llm_available=signals.get('llm_available',True))
            status['health_observation']=signals or dict(status='unobserved',reason='No runtime health observation supplied')
            changed={name:alert for name,alert in status['alerts'].items()
                     if bool(previous_alerts.get(name,{}).get('firing'))!=alert['firing']}
            if not previous or changed:
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('platform-alerts',json.dumps(status['alerts'])))
            if changed:
                db.execute('INSERT INTO events(report_id,kind,at,payload) VALUES(?,?,?,?)',
                           (0,'platform_alerts',self.store.now(),json.dumps(dict(alerts=changed,observation=signals))))
            return status

    def create(self,scenario,alert_trace_ids=None):
        data,source=load_source(scenario)
        with self.health.span('collect'):
            from adapters import build_adapters
            ports=build_adapters(self.config,data)
            from observations import collect
            data=collect(data,self.config,ports)
        with self.health.span('observe_attribute_decide'):
            # A fixture that already records a revert and its sync is verified against that history.
            report=build_m(data,self.config) if recorded_revert(data) else run(data,self.config,self.health.span)
            if recorded_revert(data) and data.get('counters'):
                from core.advanced import annotate_counters
                from core.slo import evaluate_telemetry
                availability=evaluate_telemetry(data,self.config)['availability']
                annotate_counters(report,data,availability,report['impact']['objective'])
            finalize(report,self.config)
        if source.get('reasoning')=='fault':
            report['scenario']=scenario
            replay_faults(report,json.loads(Path(source['faults']).read_text(encoding='utf-8')),self.config)
        groups=report.get('incident_groups',[])
        if alert_trace_ids is not None:
            if (not isinstance(alert_trace_ids,list) or not alert_trace_ids or len(alert_trace_ids)>1000
                    or not all(isinstance(t,str) and t for t in alert_trace_ids)):
                raise ValueError('Supply a nonempty list of alert trace IDs.')
            wanted=set(alert_trace_ids)
            if wanted-{a.get('trace_id') for g in groups for a in g['alerts']}:
                raise ValueError('Unknown alert trace ID for this observation.')
            for group in groups:
                group['alerts']=[a for a in group['alerts'] if a.get('trace_id') in wanted]
                group['alert_count']=len(group['alerts'])
            groups=report['incident_groups']=[g for g in groups if g['alert_count']]
        with self.store.transaction() as db:
            storm_key=None
            if len(groups)==1 and groups[0]['cause']:
                cause=groups[0]['cause']
                source_scope={kind:settings.get('endpoint') for kind,settings in self.config.get('telemetry',{}).items()
                              if isinstance(settings,dict) and settings.get('adapter')=='live'} or dict(fixture=scenario)
                storm_key='alert-group:'+digest([source_scope,cause['commit'],cause['changes'][0]['object_name'],
                                                 cause['changes'][0]['committed_at'],report['mechanism']])
                prior=db.execute('SELECT body FROM settings WHERE key=?',(storm_key,)).fetchone()
                if prior:
                    saved=self.store.get(int(prior[0]),db)
                    group=saved['incident_groups'][0]
                    seen={(a['service'],a.get('trace_id'),a['attributes']['alertname']) for a in group['alerts']}
                    added=[a for a in groups[0]['alerts'] if (a['service'],a.get('trace_id'),a['attributes']['alertname']) not in seen]
                    if added:
                        group['alerts'].extend(added)
                        group['alert_count']=len(group['alerts'])
                        trace_ids={a['trace_id'] for a in added}
                        linked_spans=[s for s in report['evidence_bundle']['spans'] if s['trace_id'] in trace_ids]
                        self.store.save(db,saved,'alerts_consolidated',dict(added=len(added),window=report['window'],
                                                                           alerts=added,spans=linked_spans))
                    return saved
            rid=db.execute('INSERT INTO reports(body) VALUES(?)',('{}',)).lastrowid
            if storm_key:db.execute('INSERT INTO settings VALUES(?,?)',(storm_key,str(rid)))
            report['report_id']=rid
            db.execute('INSERT INTO settings VALUES(?,?)',(f'controls:{rid}',json.dumps(dict(level=self.config['autonomy']['default']))))
            if self.config['autonomy'].get('kill_switch'):
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('global',json.dumps(dict(kill_switch=True))))
            BudgetLedger.ingest(db,rid,data,self.config)
            report['error_budget']=BudgetLedger.evaluate(db,rid,self.config)
            mechanism=report.get('mechanism')
            corrections=[json.loads(r[0]) for r in db.execute('SELECT body FROM corrections WHERE mechanism=? ORDER BY id',
                         (mechanism,))] if mechanism and mechanism!='unknown' and not report.get('executed') else []
            if corrections:report=apply_corrections(report,corrections)
            db.execute('INSERT INTO observations VALUES(?,?,?)',(rid,json.dumps(data),json.dumps(self.config)))
            previous=self.find_recurrence(db,rid,report)
            lc.open_incident(report)
            if previous:
                report['recurrence_of']=previous
                record(report,'recurrence_linked','platform',
                       f"Same object and field as resolved incident {previous['incident_id']}; its history is preserved.",**previous)
            self.store.save(db,report,'incident_created')
        return report

    def find_recurrence(self,db,rid,report):
        """A failure that recurs after closure opens a new incident linked to the resolved one."""
        keys={(c.get('object_name'),c.get('field')) for c in (report.get('attribution') or {}).get('changes',[])}
        if not keys:return None
        for previous_id,body in db.execute("SELECT rowid,body FROM reports WHERE rowid<>? AND json_extract(body,'$.state')='RESOLVED' ORDER BY rowid DESC",(rid,)):
            previous=json.loads(body)
            matched=keys&{(c.get('object_name'),c.get('field')) for c in (previous.get('attribution') or {}).get('changes',[])}
            if matched:
                object_name,field=sorted(matched)[0]
                return dict(incident_id=previous_id,object_name=object_name,field=field,
                            closed_by=(previous.get('closures') or [{}])[-1].get('actor'))
        return None

    def get(self,incident_id):
        with self.store.transaction() as db:
            report=self.store.get(incident_id,db)
            self.expire_approval(db,report)
            if expire(report):self.store.save(db,report,'policy_expired')
            return report

    def expire_approval(self,db,report):
        saga=report.get('git_saga',{})
        follow=report.get('follow_up',{})
        if saga.get('status')=='AWAITING_APPROVAL':
            scope,waiting='git',saga
        elif follow.get('state')=='AWAITING_APPROVAL' and follow.get('plan'):
            scope,waiting='follow-up',follow
        elif report.get('state')=='AWAITING_APPROVAL' and not saga:
            scope,waiting='rollback',report
        else:return False
        requested=waiting.get('approval_requested_at')
        if not requested:
            waiting['approval_requested_at']=self.store.now()
            self.store.save(db,report,'approval_deadline_initialized',dict(scope=scope))
            return False
        row=db.execute('SELECT config FROM observations WHERE report_id=?',(report['report_id'],)).fetchone()
        config=json.loads(row[0]) if row else {}
        policy=config.get('approvals',self.config['approvals'])
        if time.time()-datetime.fromisoformat(requested).timestamp()<policy['timeout_minutes']*60:return False
        report['reason']='Approval timed out; escalated without automatic approval.'
        lc.move(report,lc.ESCALATED,'approval-clock',report['reason'],scope=scope,requested_at=requested)
        if scope=='follow-up':follow['state']='ESCALATED'
        if scope=='git':
            report['git_saga']=advance_saga(saga,'timeout',dict(at=self.store.now(),reason=report['reason']))
            db.execute('INSERT OR IGNORE INTO outbox(report_id,kind,payload,key,created_at) VALUES(?,?,?,?,?)',
                       (report['report_id'],'git_compensate',json.dumps(dict(actor='approval-clock',role='system',reason=report['reason'])),
                        'compensate:'+saga['key'],self.store.now()))
        self.store.save(db,report,'approval_timed_out',dict(requested_at=requested,policy=policy,scope=scope))
        return True

    def record_correction(self,db,report,payload,kind,text,**context):
        record=dict(kind=kind,source_report_id=report['report_id'],correction=text,
                    actor=payload['actor'],role=payload['role'],reason=payload['reason'],at=self.store.now(),**context)
        db.execute('INSERT INTO corrections(mechanism,body) VALUES(?,?)',(report.get('mechanism') or 'unknown',json.dumps(record)))
        report.setdefault('operator_corrections',[]).append(record)

    def command(self,incident_id,action,payload,key):
        try:
            return self.handle(incident_id,action,payload,key)
        except LeaseLost:
            raise
        except (ValueError,PermissionError) as error:
            self.record_refusal(incident_id,action,payload,error)
            raise

    def record_refusal(self,incident_id,action,payload,error):
        """Refused commands leave the incident unchanged, but the refusal and its reason are recorded."""
        try:
            with self.store.transaction() as db:
                report=self.store.get(incident_id,db)
                actor=payload.get('actor') if isinstance(payload,dict) and isinstance(payload.get('actor'),str) else 'unknown'
                self.store.record_event(db,report['report_id'],dict(
                    type='closure_refused' if action=='close' else 'action_refused',actor=actor or 'unknown',note=str(error),
                    data=dict(action=action,status=lc.current(report),
                              role=payload.get('role') if isinstance(payload,dict) else None,
                              error=type(error).__name__)))
        except (ValueError,TypeError):
            pass

    def handle(self,incident_id,action,payload,key):
        if not isinstance(payload,dict) or not isinstance(key,str) or not key.strip() or len(key)>200:
            raise ValueError('A command object and bounded idempotency key are required.')
        actor,reason,role=payload.get('actor'),payload.get('reason'),payload.get('role')
        if not isinstance(actor,str) or not actor.strip() or not isinstance(reason,str) or not reason.strip():
            raise ValueError('Actor and rationale are required.')
        if role not in ('operator','team-lead','service-owner'):raise PermissionError('Operator role required.')
        if action in ('approve','reject','controls','reopen','resume') and role not in ('team-lead','service-owner'):
            raise PermissionError('Team lead or service owner role required.')
        identity=digest(dict(incident=incident_id,action=action,payload={k:v for k,v in payload.items() if k!='_lease'}))
        with self.store.transaction() as db:
            cached=db.execute('SELECT digest,result FROM commands WHERE key=?',(key,)).fetchone()
            if cached:
                if cached[0]!=identity:raise ValueError('Idempotency key belongs to a different command.')
                current=self.store.get(incident_id,db)
                record(current,'action_replayed',actor,f'Duplicate {action} command suppressed; the original outcome is returned.',
                       action=action,idempotency_key=key)
                self.store.save(db,current,'command_replayed',dict(action=action,actor=actor,role=role,key=key))
                return json.loads(cached[1])
            report=self.store.get(incident_id,db)
            if self.expire_approval(db,report) and action!='controls':
                db.commit()  # Preserve the escalation even though the stale command is refused.
                raise ValueError(report['reason'])
            if action in ('approve','reject','execute','verify','edit-plan') and report.get('git_saga'):
                configured=json.loads(db.execute('SELECT config FROM observations WHERE report_id=?',(incident_id,)).fetchone()[0])
                if configured.get('remediation',{}).get('adapter')=='github':
                    raise ValueError('Hosted Git remediation requires provider checkpoints; simulated commands cannot bypass them.')
            if payload.get('_lease'):
                oid,owner=payload['_lease']
                if not db.execute("SELECT 1 FROM outbox WHERE id=? AND lease_owner=? AND status='running' AND lease_until>?",(oid,owner,time.time())).fetchone():
                    raise LeaseLost('Worker lease lost before command.')
            kind=action
            if action=='controls':
                allowed={'actor','reason','role','level','kill_switch','takeover'}
                if set(payload)-allowed:raise ValueError('Unknown control fields.')
                controls=self.store.controls(incident_id,db)
                controls['level']=controls.pop('configured_level',controls['level'])
                if 'level' in payload:
                    if payload['level'] not in ('L0','L1','L2','L3'):raise ValueError('Unknown autonomy level.')
                    controls['level']=payload['level']
                for flag in ('kill_switch','takeover'):
                    if flag in payload and type(payload[flag]) is not bool:raise ValueError('Control flags must be booleans.')
                if 'takeover' in payload:controls['takeover']=payload['takeover']
                if 'kill_switch' in payload:
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('global',json.dumps(dict(kill_switch=payload['kill_switch']))))
                    controls['kill_switch']=payload['kill_switch']
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(f'controls:{incident_id}',json.dumps(controls)))
                report['controls']=self.store.controls(incident_id,db)
            elif action=='execute':
                if report.get('agent_review_required'):raise ValueError('Fresh evidence requires attribution review before execution.')
                controls=self.store.controls(incident_id,db)
                if controls.get('kill_switch') or controls.get('takeover') or controls.get('level')=='L0':raise ValueError('Operator control holds execution.')
                if payload.get('_lease'):
                    oid,owner=payload['_lease']
                    if not db.execute("SELECT 1 FROM outbox WHERE id=? AND lease_owner=? AND status='running' AND lease_until>?",(oid,owner,time.time())).fetchone():
                        raise ValueError('Worker lease lost before dispatch.')
                trial=deepcopy(report)
                if ladder.active(report):
                    ladder.execute_step(trial,actor,reason)
                    queued_kind,queued_digest='execute_step',ladder.active(report)['digest']
                else:
                    transition(trial,'execute',actor,reason)
                    queued_kind,queued_digest='execute',plan_digest(report)
                db.execute('INSERT INTO outbox(report_id,kind,payload,key,created_at) VALUES(?,?,?,?,?)',
                           (incident_id,queued_kind,json.dumps(dict(payload,_plan_digest=queued_digest)),key,self.store.now()))
                report['dispatch']=dict(status='QUEUED',idempotency_key=key)
                kind='action_queued'
            elif action in ('plan-follow-up','approve-follow-up','reject-follow-up','execute-follow-up','undo-follow-up'):
                follow_action={'plan-follow-up':'plan','approve-follow-up':'approve','reject-follow-up':'reject',
                               'execute-follow-up':'execute','undo-follow-up':'undo'}[action]
                if follow_action in ('approve','reject') and role not in ('team-lead','service-owner'):raise PermissionError('Lead review required for follow-up approval.')
                if follow_action=='approve' and payload.get('expected_follow_up_digest')!=follow_digest(report.get('follow_up',{}).get('plan')):
                    raise ValueError('Reload the edited follow-up plan before approving it.')
                if follow_action=='execute':
                    controls=self.store.controls(incident_id,db)
                    if controls.get('kill_switch') or controls.get('takeover') or controls.get('level')=='L0' or report.get('agent_review_required'):
                        raise ValueError('Operator or evidence review holds follow-up execution.')
                    trial=deepcopy(report);follow_transition(trial,'execute',actor,reason)
                    db.execute('INSERT INTO outbox(report_id,kind,payload,key,created_at) VALUES(?,?,?,?,?)',
                        (incident_id,'execute_followup',json.dumps(dict(payload,_plan_digest=plan_digest(report),
                         _follow_up_digest=follow_digest(report['follow_up']['plan']))),key,self.store.now()))
                    report['dispatch']=dict(status='QUEUED',idempotency_key=key)
                else:
                    original=report.get('follow_up',{}).get('plan')
                    follow_transition(report,follow_action,actor,reason,plan=payload.get('plan'))
                    if follow_action=='plan' and original and original!=report['follow_up']['plan']:
                        self.record_correction(db,report,payload,'follow_up_plan_edit',reason,original=original,
                                               revised=report['follow_up']['plan'],prior_plan_digest=follow_digest(original))
                kind=action
            elif action=='run-agent':
                if payload.get('safe_action') not in (None,'refresh'):raise ValueError('Only the configured safe refresh action is available.')
                if report['state'] in ('RESOLVED','ESCALATED'):raise ValueError('Resolved or escalated incidents cannot start an agent.')
                if report.get('rejection'):raise ValueError('A rejected plan needs human review before the agent may run.')
                if self.store.controls(incident_id,db).get('kill_switch'):raise ValueError('Kill switch is active.')
                if db.execute("SELECT 1 FROM outbox WHERE report_id=? AND kind='agent' AND status IN ('pending','running')",(incident_id,)).fetchone():
                    raise ValueError('This incident already has an active agent job.')
                db.execute('INSERT INTO outbox(report_id,kind,payload,key,created_at) VALUES(?,?,?,?,?)',
                           (incident_id,'agent',json.dumps(payload),key,self.store.now()))
                report['agent']={**report.get('agent',{}),'status':'QUEUED','job_key':key}
                report['agent'].setdefault('trajectory',[])
                kind='agent_queued'
            elif action=='safe-refresh':
                controls=self.store.controls(incident_id,db)
                if controls.get('kill_switch') or controls.get('takeover') or controls.get('level')!='L3':raise ValueError('Safe refresh requires L3 or an exact separate approval.')
                if payload.get('target') not in self.config['services'] or type(payload.get('dry_run')) is not bool:raise ValueError('Valid service scope and dry_run are required.')
                if not payload['dry_run']:
                    count=self.store.action_count(db)
                    settings=yaml.safe_load((Path(__file__).parent/'config/agent.example.yaml').read_text())
                    if count>=settings['budgets']['max_actions_per_hour']:raise ValueError('Platform hourly action budget exhausted.')
                    effect=dict(before=report.get('diagnostic_refresh'),snapshot=payload.get('snapshot'),target=payload['target'])
                    db.execute('INSERT INTO effects VALUES(?,?,?,?)',(key,incident_id,json.dumps(effect),self.store.now()))
                    report['diagnostic_refresh']=dict(effect_key=key,snapshot=payload.get('snapshot'),refreshed_at=self.store.now(),
                        scope='Diagnostic context only; customer recovery remains unverified')
                kind='diagnostic_refreshed'
            elif action=='undo-refresh':
                effect_key=report.get('diagnostic_refresh',{}).get('effect_key')
                effect=db.execute('SELECT body FROM effects WHERE key=? AND report_id=?',(effect_key,incident_id)).fetchone()
                if not effect:raise ValueError('No diagnostic refresh to undo.')
                report['diagnostic_refresh']=json.loads(effect[0])['before']
                kind='diagnostic_refresh_undone'
            elif action=='confirm-attribution':
                if report['executed'] or report['state'] in ('RESOLVED','ESCALATED'):
                    raise ValueError('Attribution cannot be reconfirmed after execution, closure or escalation; resume an escalated incident first.')
                if not report.get('attribution'):raise ValueError('No evidence-supported attribution to confirm.')
                report['attribution_review']=dict(actor=actor,role=role,reason=reason,at=self.store.now())
                status=lc.current(report)
                if status==lc.NEEDS_REVIEW:
                    report.pop('rejection',None)
                    lc.move(report,lc.ATTRIBUTING,actor,reason)
                elif status==lc.DETECTED:
                    lc.move(report,lc.ATTRIBUTING,actor,reason)
                if lc.current(report)!=lc.EXECUTING:
                    target=lc.AWAITING_APPROVAL if report.get('proposal') else lc.ATTRIBUTED
                    if lc.current(report)!=lc.AWAITING_APPROVAL:report.pop('approval_requested_at',None)
                    if report.get('proposal'):report['approval_required']=True
                    lc.advance(report,target,actor,reason)
                report['operator_corrections_reviewed']=bool(report.get('operator_corrections'))
            elif action=='edit-plan':
                if report['executed'] or report['state'] not in ('EXECUTING','AWAITING_APPROVAL','PLANNING'):
                    raise ValueError('Only an unexecuted rollback plan can be edited.')
                proposal=payload.get('proposal')
                choices={c['field']:c['previous_value'] for c in report['attribution']['changes']}
                if not isinstance(proposal,dict) or not proposal or any(k not in choices or v!=choices[k] for k,v in proposal.items()):
                    raise ValueError('Select evidenced restoration fields and their prior values.')
                self.record_correction(db,report,payload,'plan_edit',reason,original=report['proposal'],revised=proposal,
                                       prior_plan_digest=plan_digest(report))
                report['proposal']=proposal
                report.pop('approval',None)
                report.pop('approval_requested_at',None)
                report.update(approval_required=True)
                if lc.current(report)==lc.EXECUTING:
                    lc.move(report,lc.PLANNING,actor,'Plan edited before dispatch; the earlier approval is revoked.')
                record(report,'plan_proposed',actor,reason,proposal=deepcopy(proposal),ladder_level='roll_back',plan_digest=plan_digest(report))
                lc.advance(report,lc.AWAITING_APPROVAL,actor,'Edited plan requires fresh approval.')
                kind='plan_edited'
            elif action=='plan-git':
                if report['executed'] or report['state']=='RESOLVED':raise ValueError('Plan Git remediation before execution.')
                observed,configured=db.execute('SELECT body,config FROM observations WHERE report_id=?',(incident_id,)).fetchone()
                data=json.loads(observed)
                changes=(report.get('attribution') or {}).get('changes',[])
                selected=[c for c in changes if c['field']==payload.get('field')]
                if len(selected)!=1:raise ValueError('Select one evidence-supported restoration field.')
                change=selected[0]
                events=data.get('change_events')
                if events is None:
                    events=[dict(source='git',sha=c['commit_sha'],repo=c['repository'],path=c['path'],field=c['field'],
                                 previous=c['previous_value'],current=c['current_value'],at=c['committed_at'],
                                 author=c['author'],message=c['message'],is_emergency=c.get('is_emergency',False)) for c in data['config_revisions']]
                    data['change_events']=events
                event=next((e for e in events if e.get('sha')==report['attribution']['commit'] and e.get('field')==change['field']),None)
                if not event:raise ValueError('No supporting Git change. Reconcile with the owning source.')
                plan=plan_git_remediation(data,event,now=self.store.now())
                report['git_saga']=new_saga(plan,f'git:{incident_id}:{key}')
                record(report,'plan_proposed',actor,reason,ladder_level='roll_back',channel='git',field=change['field'],
                       saga_digest=report['git_saga']['plan_digest'])
                align_incident(report,actor,reason)
                kind='git_plan_proposed'
            elif action=='open-pr':
                saga=report.get('git_saga',{})
                if saga.get('status')!='PLANNED':raise ValueError('Create a Git plan first.')
                if saga['plan']['safety']['guard'] not in (None,'approval','human_recency'):
                    raise ValueError('Safety guard holds Git plan: '+saga['plan']['safety']['reason'])
                db.execute('INSERT INTO outbox(report_id,kind,payload,key,created_at) VALUES(?,?,?,?,?)',
                           (incident_id,'git_open',json.dumps(dict(payload,saga_digest=saga['plan_digest'])),key,self.store.now()))
                kind='git_pr_queued'
            elif action=='observe-git':
                if role not in ('team-lead','service-owner'):raise PermissionError('Lead review required for hosted provider progression.')
                configured=json.loads(db.execute('SELECT config FROM observations WHERE report_id=?',(incident_id,)).fetchone()[0])
                if configured.get('remediation',{}).get('adapter')!='github':raise ValueError('Configure a hosted GitHub provider first.')
                saga=report.get('git_saga',{})
                if payload.get('expected_git_plan_digest')!=saga.get('plan_digest') or not saga.get('provider'):
                    raise ValueError('Reload the hosted Git plan before requesting provider observation.')
                if db.execute("SELECT 1 FROM outbox WHERE report_id=? AND kind='hosted_refresh' AND status IN ('pending','running','retry')",(incident_id,)).fetchone():
                    raise ValueError('A provider observation is already queued.')
                db.execute('INSERT INTO outbox(report_id,kind,payload,key,created_at) VALUES(?,?,?,?,?)',
                    (incident_id,'hosted_refresh',json.dumps(payload),key,self.store.now()))
                kind='hosted_observation_queued'
            elif action=='git-event':
                if role not in ('team-lead','service-owner'):raise PermissionError('Lead confirmation required for Git saga checkpoints.')
                saga=report.get('git_saga')
                if not saga:raise ValueError('No Git saga.')
                event=payload.get('event')
                configured=json.loads(db.execute('SELECT config FROM observations WHERE report_id=?',(incident_id,)).fetchone()[0])
                if configured.get('remediation',{}).get('adapter')=='github' and event not in ('fail','timeout'):
                    raise ValueError('Hosted checkpoints require provider observations, not operator assertions.')
                if event=='open_pr':raise ValueError('PR creation is dispatched through the outbox.')
                details={k:v for k,v in payload.items() if k not in ('event','reason')}
                details.update(at=self.store.now(),rationale=reason,assurance='operator-confirmed local stand-in')
                if event=='verify':
                    from core.slo import evaluate
                    observation=payload.get('observation',{})
                    required=('totals','errors','configuration','window')
                    if any(k not in observation for k in required):raise ValueError('Supply fresh counters, configuration and window for Git verification.')
                    sync=next(e for e in reversed(saga['events']) if e['event']=='sync_confirmed')
                    start=datetime.fromisoformat(observation['window']['start'])
                    end=datetime.fromisoformat(observation['window']['end'])
                    previous=report.get('git_verification',{}).get('observation')
                    if previous and end<=datetime.fromisoformat(previous['window']['end']):
                        raise ValueError('Supply a newer Git verification window.')
                    invalidated_at=report.get('verification_invalidated_at')
                    if report.get('verification_invalidated') and invalidated_at and start<datetime.fromisoformat(invalidated_at):
                        raise ValueError('Git verification hold must start after the objective changed.')
                    if start<datetime.fromisoformat(sync['payload']['at']) or (end-start).total_seconds()<300:
                        raise ValueError('Verification needs a fresh five-minute hold after sync.')
                    step=observation.get('step_seconds',60)
                    if type(step) is not int or step<=0 or (len(observation['totals'])-1)*step!=(end-start).total_seconds():
                        raise ValueError('Counter sample count and interval must match the declared hold window.')
                    if end>datetime.now(timezone.utc):raise ValueError('Verification cannot use observations from the future.')
                    count=300//step
                    if count<1 or count*step!=300:raise ValueError('Observation step must divide the five-minute hold.')
                    measured=evaluate(observation['totals'][-count-1:],observation['errors'][-count-1:],objective=report['impact']['objective'],step_seconds=step)
                    patch=saga['plan']['patch']
                    details.update(cause_removed=observation['configuration'].get(patch['field'])==patch['value'],
                                   symptom_resolved=measured['burn_rate'] is not None and measured['burn_rate']<=1,
                                   hold_satisfied=measured['coverage_seconds']>=300,evidence=[dict(observation=observation,slo=measured)])
                report['git_saga']=advance_saga(saga,event,details)
                if report['git_saga']['status'] in ('VERIFYING','VERIFIED'):report['executed']=True
                if report['git_saga']['status']=='VERIFIED':
                    report.update(executed=True,git_verification=details,verification_invalidated=False)
                align_incident(report,actor,reason)
                if report['git_saga']['status']=='ESCALATED':
                    db.execute('INSERT INTO outbox(report_id,kind,payload,key,created_at) VALUES(?,?,?,?,?)',
                               (incident_id,'git_compensate',json.dumps(payload),f'compensate:{saga["key"]}',self.store.now()))
                kind='git_'+str(event)
            elif action=='recompute':
                if report['state']=='RESOLVED':raise ValueError('Closed decisions are historical; recompute an open investigation.')
                raw,config=db.execute('SELECT body,config FROM observations WHERE report_id=?',(incident_id,)).fetchone()
                config=json.loads(config)
                changed=apply_recompute(config,payload)
                objective=changed.get('objective',config['services'][changed['service']]['objective'])
                before=dict(impact={k:(report.get('impact') or {}).get(k) for k in ('error_rate','burn_5m','objective','excluded')},
                            severity=report.get('severity'))
                fresh=run(json.loads(raw),config)
                report['impact']=fresh['impact']
                if 'service_indicators' in fresh:report['service_indicators']=fresh['service_indicators']
                report['exclusions']=config['exclusions']
                report['error_budget']=BudgetLedger.evaluate(db,incident_id,config)
                record(report,'indicator_computed',actor,reason,before=before['impact'],
                       after={k:report['impact'].get(k) for k in ('error_rate','burn_5m','objective','excluded')},changes=changed)
                if fresh.get('severity') and fresh['severity']!=report.get('severity'):
                    report.update(severity=fresh['severity'],severity_reason=fresh.get('severity_reason'))
                    record(report,'severity_changed',actor,fresh.get('severity_reason') or reason,
                           before=dict(severity=before['severity']),after=dict(severity=report['severity']))
                if report.get('verification') or report.get('git_verification'):
                    report['recovery_verified']=False
                    report['verification_invalidated']=True
                    report['verification_invalidated_at']=self.store.now()
                    if report.get('git_saga',{}).get('status')=='VERIFIED':
                        saga=deepcopy(report['git_saga'])
                        saga['status']='VERIFYING'
                        saga['events'].append(dict(event='verification_invalidated',status='VERIFYING',
                            payload=dict(at=report['verification_invalidated_at'],actor=actor,objective=objective,rationale=reason)))
                        report['git_saga']=saga
                if 'slo_evaluation' in fresh:report['slo_evaluation']=fresh['slo_evaluation']
                db.execute('UPDATE observations SET config=? WHERE report_id=?',(json.dumps(config),incident_id))
            elif action=='correct-attribution':
                if report['executed'] or report['state']=='RESOLVED':
                    raise ValueError('Correct attribution before execution; use the incident review after closure.')
                if report['state']=='ESCALATED':raise ValueError('Resume the escalated incident before correcting its attribution.')
                correction=payload.get('correction')
                if not isinstance(correction,str) or not correction.strip():raise ValueError('Correction text required.')
                self.record_correction(db,report,payload,'attribution',correction,original=report.get('attribution'))
                record(report,'attribution_corrected',actor,correction,original=deepcopy(report.get('attribution')))
                if lc.current(report)==lc.EXECUTING:
                    lc.move(report,lc.PLANNING,actor,'Attribution corrected before dispatch; the approval is revoked.')
                lc.to_review(report,actor,correction)
                report['operator_corrections_reviewed']=False
                report.pop('approval',None)
            elif action=='resume':
                if report['state']!='ESCALATED':raise ValueError(f"Only an escalated incident can be resumed; it is {report['state']}.")
                report.setdefault('escalations',[]).append(dict(reason=report.get('reason'),resumed_by=actor,role=role,rationale=reason,at=self.store.now()))
                report['reason']=reason
                lc.move(report,lc.PLANNING,actor,reason,escalation_reason=report['escalations'][-1]['reason'])
                # An unexecuted, unrefused rollback plan goes straight back for a fresh approval;
                # the approval clock restarts. Anything else stays in PLANNING for a human to choose.
                if (report.get('proposal') and report.get('attribution') and not report.get('executed')
                        and not report.get('refusal') and not report.get('git_saga') and not ladder.active(report)):
                    report.pop('approval',None)
                    report.pop('approval_requested_at',None)
                    report['approval_required']=True
                    lc.move(report,lc.AWAITING_APPROVAL,actor,'Resumed rollback plan requires fresh approval.',
                            plan_digest=plan_digest(report))
            elif action=='reopen':
                if report['state']!='RESOLVED':raise ValueError(f"Only a resolved incident can be reopened; it is {report['state']}.")
                closure=(report.get('closures') or [{}])[-1]
                report.setdefault('previous_runs',[]).append({k:deepcopy(report.get(k)) for k in
                    ('approval','simulation','verification','git_verification','budget_consumption','dispatch','follow_up') if k in report})
                report.setdefault('reopenings',[]).append(dict(actor=actor,role=role,reason=reason,at=self.store.now(),closure=closure))
                for stale in ('approval','verification','git_verification','dispatch','approval_requested_at'):report.pop(stale,None)
                report.update(recovery_verified=False,reason=reason)
                lc.move(report,lc.ATTRIBUTING,actor,reason,original_closure=closure)
            elif action=='plan-step':
                order=payload.get('order')
                if type(order) is not int:raise ValueError('Select a ladder step by its integer order.')
                data=json.loads(db.execute('SELECT body FROM observations WHERE report_id=?',(incident_id,)).fetchone()[0])
                service=((report.get('blast_radius') or {}).get('services') or ['payments-api'])[0]
                ladder.select_step(report,order,actor,reason,dict(mesh=data.get('context') or {},service=service,
                                   autonomy=self.store.controls(incident_id,db).get('level')))
                kind='ladder_step_planned'
            elif action=='undo-step':
                ladder.undo_step(report,actor,reason)
                kind='ladder_step_undone'
            elif action in ('approve','reject','verify','close') and ladder.active(report):
                if action in ('approve','reject'):
                    ladder.decide_step(report,action,actor,reason,payload.get('expected_plan_digest'))
                elif action=='verify':
                    ladder.verify_step(report,payload.get('observation'),actor,reason)
                else:
                    ladder.close_step(report,actor,reason)
            elif action in ('approve','reject','verify','close'):
                if action=='approve' and payload.get('expected_plan_digest')!=plan_digest(report):
                    raise ValueError('The reviewed plan changed or its digest was not supplied. Reload before approval.')
                if action=='close' and report.get('git_saga',{}).get('status')=='VERIFIED':
                    verification=report.get('git_verification',{}).get('evidence',[{}])[0]
                    if (report['state']!='VERIFYING' or not report.get('recovery_verified')
                            or verification.get('slo',{}).get('objective')!=report['impact']['objective']):
                        raise ValueError('Fresh Git verification under the current objective is required.')
                    report.update(budget_consumption=dict(baseline_errors=report['impact'].get('errors'),
                                  recovery_errors=verification['slo']['errors'],scope='Observed baseline and verified recovery windows'))
                    closure=dict(actor=actor,reason=reason,budget_consumption=deepcopy(report['budget_consumption']))
                    report.setdefault('closures',[]).append(closure)
                    lc.move(report,lc.RESOLVED,actor,reason,closure=closure)
                else:
                    transition(report,action,actor,reason,payload.get('observation'),live=payload.get('live',False),fixture_history=payload.get('fixture_history',False))
            else:raise ValueError('Unknown incident command.')
            if report['state']=='RESOLVED':
                db.execute("UPDATE outbox SET status='cancelled',lease_owner=NULL WHERE report_id=? AND kind='agent' AND status IN ('pending','running')",(incident_id,))
                if report.get('agent',{}).get('status') in ('RUNNING','QUEUED'):report['agent']['status']='STOPPED'
            self.store.save(db,report,kind,payload)
            db.execute('INSERT INTO commands VALUES(?,?,?)',(key,identity,json.dumps(report)))
            return report

    def work_once(self):
        from hosted_worker import work_once as hosted_work
        agent_job=None
        with self.store.transaction() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('worker',json.dumps(dict(heartbeat=self.store.now()))))
            for body, in db.execute("""SELECT body FROM reports WHERE json_extract(body,'$.state')='AWAITING_APPROVAL'
                    OR json_extract(body,'$.follow_up.state')='AWAITING_APPROVAL'
                    OR json_extract(body,'$.git_saga.status')='AWAITING_APPROVAL'""").fetchall():
                self.expire_approval(db,json.loads(body))
        if hosted_work(self):return True
        with self.store.transaction() as db:
            row=db.execute("SELECT id,report_id,payload,key FROM outbox WHERE kind='agent' AND (status='pending' OR (status='running' AND lease_until<?)) ORDER BY id LIMIT 1",(time.time(),)).fetchone()
            if row:
                owner=uuid.uuid4().hex
                db.execute("UPDATE outbox SET status='running',lease_until=?,lease_owner=? WHERE id=?",(time.time()+330,owner,row[0]))
                agent_job=(*row,owner)
        if agent_job:
            from agent_runner import investigate
            oid,rid,raw,key,owner=agent_job
            with self.store.transaction() as db:
                observed,configured=db.execute('SELECT body,config FROM observations WHERE report_id=?',(rid,)).fetchone()
            agent_config=yaml.safe_load((Path(__file__).parent/'config/agent.example.yaml').read_text())
            agent_config.update({k:v for k,v in json.loads(configured).items() if k in ('telemetry','reasoning','autonomy','budgets','tools','approvals')})
            try:
                result=investigate(self,rid,json.loads(observed),agent_config,json.loads(raw),self.get(rid).get('agent',{}).get('trajectory',[]),job_key=key,lease=(oid,owner))
            except LeaseLost:
                return True
            with self.store.transaction() as db:
                if not db.execute("SELECT 1 FROM outbox WHERE id=? AND lease_owner=? AND status='running' AND lease_until>?",(oid,owner,time.time())).fetchone():
                    return True
                report=self.store.get(rid,db)
                report['agent']=result
                if result['status']=='ESCALATED' and report['state']!='RESOLVED':
                    lc.move(report,lc.ESCALATED,'agent','Bounded agent stopped and escalated with its trajectory.')
                self.store.save(db,report,'agent_stopped',dict(status=result['status']))
                db.execute("UPDATE outbox SET status='delivered',lease_until=NULL WHERE id=?",(oid,))
            return True
        with self.store.transaction() as db:
            row=db.execute("SELECT id,report_id,kind,payload,key FROM outbox WHERE status='pending' AND kind!='agent' ORDER BY CASE WHEN kind='notification' THEN 1 ELSE 0 END,id LIMIT 1").fetchone()
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('worker',json.dumps(dict(heartbeat=self.store.now()))))
            if not row:return False
            oid,rid,kind,raw,key=row
            payload=json.loads(raw)
            report=self.store.get(rid,db)
            try:
                if kind=='notification':
                    from notifications import deliver,NotificationHTTP
                    configured=db.execute('SELECT config FROM observations WHERE report_id=?',(rid,)).fetchone()
                    settings=(json.loads(configured[0]) if configured else {}).get('notification',{})
                    notification_ports={}
                    if settings.get('endpoint'):
                        endpoint=settings['endpoint']
                        if endpoint not in self.notification_sinks:self.notification_sinks[endpoint]=NotificationHTTP(**settings)
                        notification_ports['notification']=self.notification_sinks[endpoint]
                    deliver(db,payload,notification_ports)
                    db.execute("UPDATE outbox SET status='delivered' WHERE id=?",(oid,))
                    return True
                controls=self.store.controls(rid,db)
                configured_row=db.execute('SELECT config FROM observations WHERE report_id=?',(rid,)).fetchone()
                configured=json.loads(configured_row[0]) if configured_row else {}
                if configured.get('autonomy',{}).get('kill_switch'):raise ValueError('Configured kill switch holds execution.')
                if controls.get('kill_switch') or controls.get('takeover') or controls.get('level')=='L0':
                    raise ValueError('Operator control stopped queued action.')
                if kind in ('git_open','git_compensate'):
                    from git_remediation import GitPullRequestAdapter
                    configured=json.loads(db.execute('SELECT config FROM observations WHERE report_id=?',(rid,)).fetchone()[0])
                    remediation=configured.get('remediation',{})
                    if remediation.get('adapter')!='git_pr' or not remediation.get('repository'):
                        raise ValueError('Configure a trusted local Git PR repository before dispatch.')
                    adapter=GitPullRequestAdapter(remediation['repository'])
                    saga=report['git_saga']
                    command=dict(saga['plan']['patch'],key=saga['key'],dry_run=False)
                    if kind=='git_open':
                        if saga['plan_digest']!=payload['saga_digest']:raise ValueError('Git plan changed after dispatch.')
                        effect=adapter.execute(command)
                        report['git_saga']=advance_saga(saga,'open_pr',effect)
                    else:
                        handlers={'close_pr':lambda _:adapter.undo(command),
                                  'revoke_approval':lambda _:dict(revoked=True),
                                  'invalidate_ci':lambda _:dict(invalidated=True),
                                  'undo_sync':lambda _:dict(status='HELD',reason='Cluster compensation needs a separately approved Git change')}
                        report['git_saga']=compensate_saga(saga,handlers)
                    db.execute("UPDATE outbox SET status='delivered' WHERE id=?",(oid,))
                    self.store.save(db,report,kind+'_delivered',payload)
                    return True
                if report.get('agent_review_required'):raise ValueError('Fresh evidence holds the queued action for review.')
                if kind=='execute_step':
                    current_digest=(ladder.active(report) or {}).get('digest')
                else:
                    current_digest=plan_digest(report)
                if payload.get('_plan_digest')!=current_digest:raise ValueError('Queued plan changed before dispatch.')
                if kind=='execute_followup' and payload.get('_follow_up_digest')!=follow_digest(report['follow_up']['plan']):
                    raise ValueError('Queued follow-up changed before dispatch.')
                effect_key=f'{rid}:{kind}:{payload.get("_follow_up_digest",current_digest)}'
                if not db.execute('SELECT 1 FROM effects WHERE key=?',(effect_key,)).fetchone():
                    agent_config={**yaml.safe_load((Path(__file__).parent/'config/agent.example.yaml').read_text()),**configured}
                    count=self.store.action_count(db)
                    if count>=agent_config['budgets']['max_actions_per_hour']:raise ValueError('Platform hourly action budget exhausted.')
                    with self.health.span('remediate'):
                        if kind=='execute_followup':follow_transition(report,'execute',payload['actor'],payload['reason'])
                        elif kind=='execute_step':ladder.execute_step(report,payload['actor'],payload['reason'])
                        else:transition(report,kind,payload['actor'],payload['reason'])
                    db.execute('INSERT INTO effects VALUES(?,?,?,?)',(effect_key,rid,json.dumps(report.get('simulation')),self.store.now()))
                else:
                    record(report,'action_replayed',payload.get('actor','worker'),'Effect already applied; the duplicate dispatch had no further effect.',
                           action=kind,idempotency_key=key,effect_key=effect_key)
                report['dispatch']=dict(status='DELIVERED',idempotency_key=key)
                db.execute("UPDATE outbox SET status='delivered' WHERE id=?",(oid,))
                self.store.save(db,report,'action_delivered',payload)
            except (ValueError,OSError) as error:
                db.execute("UPDATE outbox SET status='refused',error=? WHERE id=?",(str(error),oid))
                report['dispatch']=dict(status='REFUSED',reason=str(error),idempotency_key=key)
                record(report,'action_refused',payload.get('actor','worker'),str(error),action=kind,idempotency_key=key)
                self.store.save(db,report,'action_refused',payload)
            return True


def apply_recompute(config,payload):
    """Apply objective, window and exclusion changes to the stored configuration copy; telemetry is not re-ingested."""
    allowed={'actor','reason','role','objective','window_days','exclusions','service'}
    if set(payload)-allowed:raise ValueError('Recompute accepts objective, window_days, exclusions and service only.')
    service=payload.get('service') or next((name for name,settings in config['services'].items() if settings.get('edge_path',True)),None)
    if service not in config['services']:raise ValueError(f'Unknown service: {service}.')
    changed=dict(service=service)
    if 'objective' in payload:
        objective=payload['objective']
        if type(objective) not in (int,float) or not 0<objective<1:raise ValueError('Invalid objective.')
        config['services'][service]['objective']=changed['objective']=objective
    if 'window_days' in payload:
        days=payload['window_days']
        if type(days) is not int or not 1<=days<=90:raise ValueError('window_days must be an integer from 1 to 90.')
        config['services'][service]['window_days']=changed['window_days']=days
    if 'exclusions' in payload:
        toggles=payload['exclusions']
        known={rule['id'] for rule in config['exclusions']}
        if not isinstance(toggles,dict) or not toggles or set(toggles)-known or any(type(v) is not bool for v in toggles.values()):
            raise ValueError('exclusions must map known rule ids to true or false.')
        for rule in config['exclusions']:
            if rule['id'] in toggles:rule['enabled']=toggles[rule['id']]
        changed['exclusions']=toggles
    if len(changed)==1:raise ValueError('Supply an objective, window_days or exclusions to recompute.')
    return changed
