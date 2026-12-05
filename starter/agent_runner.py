"""Wire bounded domain tools to query, reasoning and command ports."""
from copy import deepcopy
import json
import time

from adapters import build_adapters, correlate
from core.agent import Tool, digest, run,BudgetExceeded
from core import lifecycle
from reasoning import context
from store import LeaseLost
from observations import expression,count
from datetime import datetime,timedelta


def investigate(app, incident_id, data, config, payload, previous=None, job_key=None, lease=None):
    report=app.get(incident_id)
    ports=build_adapters(config,data)
    evidence=context(report)['evidence']
    window=data['window']
    trajectory=list(previous or [])
    queried={}
    for step in previous or []:
        kind={'query_metrics':'metrics','query_logs':'logs','get_trace':'traces'}.get(step.get('tool'))
        if kind and step.get('guardrail',{}).get('allowed'):queried[kind]=step['result']
        if step.get('tool')=='list_changes' and step.get('guardrail',{}).get('allowed'):
            queried['changes']=dict(records=step['result'],gaps=[],query_link=None)
    def fence(db):
        if lease and not db.execute("SELECT 1 FROM outbox WHERE id=? AND lease_owner=? AND status='running' AND lease_until>?",(*lease,time.time())).fetchone():
            raise LeaseLost('Worker lease lost before updating incident evidence.')
    def query(kind,expression):
        with app.health.span('query_'+kind,kind='tool'):
            result=ports[kind].query(expression,window['start'],window['end'])
            if kind=='metrics' and hasattr(ports[kind],'exemplars'):
                try:
                    exemplar_result=ports[kind].exemplars(expression,window['start'],window['end'])
                    for exemplar in exemplar_result['records']:
                        for metric in result['records']:
                            if all(str(metric.get('labels',{}).get(k))==str(v) for k,v in exemplar.get('labels',{}).items()):
                                metric['exemplars']=exemplar.get('exemplars',[])
                except (ValueError,OSError,RuntimeError) as error:
                    result['gaps'].append(dict(reason='exemplar_query_failed',error=str(error)))
        # Store bounded result records while retaining the exact query and truncation gap.
        if len(result['records'])>30:
            result['records']=result['records'][:30]
            result['gaps'].append(dict(reason='agent_result_limit',limit=30))
        queried[kind]=result
        return result
    def attribute(args):
        cause=report.get('attribution') or {}
        target=next(iter(cause.get('changes',[{}])),{}).get('object_name')
        metrics=queried.get('metrics',{}).get('records',[])
        spans=queried.get('traces',{}).get('records',[])
        logs=queried.get('logs',{}).get('records',[])
        matched=[s for s in spans if s.get('attributes',{}).get('server.address')==target
                 and int(s.get('attributes',{}).get('http.response.status_code',s.get('attributes',{}).get('http.status_code',0)))>=500]
        required_names={m['name'] for m in cause.get('metrics',[])}
        metric_proof=any(m.get('name') in required_names and (count(dict(m,values=m.get('values',[])[-31:])) or 0)>0
                         and f'||{target}.' in m.get('labels',{}).get('cluster','') for m in metrics)
        changes=queried.get('changes',{}).get('records',[])
        change_proof=bool(cause.get('changes')) and all(any(e.get('sha',e.get('commit_sha'))==cause.get('commit')
            and e.get('field')==change['field']
            and str(e.get('previous',e.get('previous_value')))==str(change['previous_value'])
            and str(e.get('current',e.get('current_value',e.get('value'))))==str(change['current_value'])
            for e in changes) for change in cause.get('changes',[]))
        proof=bool(target and matched and metric_proof and change_proof
                   and any(l.get('trace_id') and any(s.get('trace_id')==l['trace_id'] for s in matched) for l in logs))
        with app.store.transaction() as db:
            fence(db)
            current=app.store.get(incident_id,db)
            current['agent_review_required']=not proof
            current['queried_evidence']={k:dict(query_link=v.get('query_link'),gaps=v.get('gaps',[]),records=v['records']) for k,v in queried.items()}
            if not proof:
                current['reason']='Fresh query results do not corroborate the stored attribution; operator review required.'
            app.store.save(db,current,'queried_attribution_review',dict(corroborated=proof))
        return dict(attribution=cause if proof else None,requires_operator=True,corroborated=proof)
    def propose(args):
        current=app.get(incident_id)
        decision_input=context(current)
        token_charge=0
        if config.get('reasoning',{}).get('adapter')=='llm':
            token_charge=len(json.dumps(decision_input).encode())+1024+768
            if sum(s.get('tokens',0) for s in trajectory)+token_charge>config['budgets']['max_tokens']:
                raise BudgetExceeded('Insufficient remaining token budget for the bounded LLM call.')
        with app.health.span('recovery_comparison',kind='llm'):
            comparison=ports['reasoning'].decide(decision_input)
        degraded=getattr(ports['reasoning'],'degraded',False)
        with app.store.transaction() as db:
            fence(db)
            saved=app.store.get(incident_id,db)
            saved['reasoning']=dict(status='NEEDS_REVIEW' if degraded else 'COMPLETE',
                adapter=config.get('reasoning',{}).get('adapter','rules'),comparison=comparison,
                input=decision_input,model=getattr(ports['reasoning'],'model',None),fallback='rules' if degraded else None,
                failure=getattr(ports['reasoning'],'last_error',None),
                tokens=getattr(ports['reasoning'],'last_usage',None),
                rejected_response=getattr(ports['reasoning'],'last_raw',None) if degraded else None)
            if degraded:saved['agent_review_required']=True
            app.store.save(db,saved,'reasoning_compared')
        return dict(comparison=comparison,requires_human_confirmation=True,_token_charge=token_charge,
                    ladder=['retry_with_backoff','refresh','circuit_break_single_route','fallback','roll_back','quarantine','escalate'],
                    safety=dict(idempotency='idempotent',reversible=True,blast_radius=current.get('blast_radius')))
    def ask(args):
        if not args['question'].strip():raise ValueError('A specific operator question is required.')
        with app.store.transaction() as db:
            fence(db)
            current=app.store.get(incident_id,db)
            current['operator_question']=args['question']
            lifecycle.to_review(current,'agent',args['question'])
            app.store.save(db,current,'operator_question_requested')
        return dict(question=args['question'],requires_operator=True)
    def changes(args):
        start=(datetime.fromisoformat(window['end'])-timedelta(hours=72)).isoformat()
        rows=ports['changes'].list_changes(start,window['end'])
        queried['changes']=dict(records=rows,query_link=None,gaps=[])
        return rows
    def action(args):
        current=app.get(incident_id)
        target=(current.get('attribution') or {}).get('changes',[{}])[0].get('object_name')
        if args['target']!=target:raise ValueError('Target differs from evidenced plan.')
        trial=deepcopy(current)
        from scenario_a import transition
        transition(trial,'execute',payload['actor'],payload['reason'])
        if args['dry_run']:return dict(dry_run=True,plan=trial['proposal'])
        queued=app.command(incident_id,'execute',dict(payload,_lease=lease),args['idempotency_key'])
        return dict(report_id=incident_id,dispatch=queued['dispatch'])
    def refresh(args):
        if args['target'] not in app.config['services']:raise ValueError('Unknown service scope for refresh.')
        app.command(incident_id,'safe-refresh',dict(payload,target=args['target'],dry_run=args['dry_run'],
            snapshot=queried.get('metrics',{}),_lease=lease),args['idempotency_key'])
        return dict(refreshed=not args['dry_run'],effect_key=args['idempotency_key'],scope='Diagnostic context only')
    def guard(args,controls):
        current=app.get(incident_id)
        if current.get('refusal') or current.get('agent_review_required') or (current.get('operator_corrections') and not current.get('operator_corrections_reviewed')):return 'Safety chain requires operator review.'
        if current.get('approval_required') or current.get('state') not in ('EXECUTING','VERIFYING'):
            return 'Exact restoration requires human approval.'
        return None
    tools={
        'query_metrics':Tool('query_metrics',dict(expression=str),lambda a:query('metrics',a['expression'])),
        'query_logs':Tool('query_logs',dict(expression=str),lambda a:query('logs',a['expression'])),
        'get_trace':Tool('get_trace',dict(expression=str),lambda a:query('traces',a['expression'])),
        'list_changes':Tool('list_changes',{},changes),
        'get_revision':Tool('get_revision',dict(revision=str),lambda a:[e for e in data.get('change_events',data.get('config_revisions',[])) if e.get('sha',e.get('commit_sha'))==a['revision']]),
        'propose_attribution':Tool('propose_attribution',{},attribute),
        'propose_plan':Tool('propose_plan',{},propose),
        'ask_operator':Tool('ask_operator',dict(question=str),ask,pause=True),
        'refresh':Tool('refresh',dict(target=str,dry_run=bool,idempotency_key=str),refresh,write=True),
        'apply_simulated_action':Tool('apply_simulated_action',dict(target=str,dry_run=bool,idempotency_key=str),action,write=True,guard=guard)}
    def control():
        controls=app.store.controls(incident_id)
        if lease:
            with app.store.transaction() as db:
                if not db.execute("SELECT 1 FROM outbox WHERE id=? AND lease_owner=? AND status='running' AND lease_until>?",(*lease,time.time())).fetchone():
                    controls['takeover']=True
        # A saved approval covers precisely this rollback; never a different tool or target.
        current=app.get(incident_id)
        if current['state'] in ('RESOLVED','ESCALATED') or current.get('rejection') and current['state']=='NEEDS_REVIEW':controls['takeover']=True
        target=(current.get('attribution') or {}).get('changes',[{}])[0].get('object_name')
        args=dict(target=target,dry_run=False,idempotency_key=f'agent:{incident_id}:rollback')
        if current.get('approval'):
            controls['approved_digests']=[digest(dict(tool='apply_simulated_action',arguments=args))]
        return controls
    def outputs():
        if report.get('operator_corrections') and report.get('state')=='NEEDS_REVIEW' and not report.get('operator_corrections_reviewed'):
            correction=report['operator_corrections'][-1]
            question=f"Previous operator correction: {correction['correction']}. Does the current evidence address this correction?"
            steps=[('ask_operator',dict(question=question))]
        elif payload.get('safe_action')=='refresh':
            steps=[('query_metrics',dict(expression=expression(config,'metrics'))),
                   ('refresh',dict(target='payments-api',dry_run=False,idempotency_key=f'agent:{incident_id}:refresh')),
                   ('query_metrics',dict(expression=expression(config,'metrics')))]
        elif report.get('approval') and any(s.get('tool')=='propose_plan' and s.get('guardrail',{}).get('allowed') for s in previous or []):
            target=report['attribution']['changes'][0]['object_name']
            steps=[('apply_simulated_action',dict(target=target,dry_run=False,idempotency_key=f'agent:{incident_id}:rollback')),
                   ('query_metrics',dict(expression=expression(config,'metrics')))]
        else:
            steps=[('query_metrics',dict(expression=expression(config,'metrics'))),
               ('query_logs',dict(expression=expression(config,'logs'))),
               ('get_trace',dict(expression=expression(config,'traces'))),
               ('list_changes',{}),('propose_attribution',{}),('propose_plan',{})]
            if report.get('approval'):
                target=report['attribution']['changes'][0]['object_name']
                steps.append(('apply_simulated_action',dict(target=target,dry_run=False,idempotency_key=f'agent:{incident_id}:rollback')))
                steps.append(('query_metrics',dict(expression=expression(config,'metrics'))))
            else:steps.append(('ask_operator',dict(question='Do you confirm the attributed change and approve the evidenced restoration?')))
        resume_steps=sum(s.get('job_key')==job_key for s in previous or [])
        for name,args in steps[resume_steps:]:
            yield json.dumps(dict(action=name,arguments=args,evidence=list(evidence),summary='Observe, propose, act only through approved tools, then reflect on fresh observations.'))
    def record(step):
        step['job_key']=job_key
        trajectory.append(step)
        with app.store.transaction() as db:
            if lease:
                if not db.execute("SELECT 1 FROM outbox WHERE id=? AND lease_owner=? AND status='running' AND lease_until>?",(*lease,time.time())).fetchone():
                    raise LeaseLost('Worker lease lost; trajectory belongs to its replacement.')
                db.execute('UPDATE outbox SET lease_until=? WHERE id=?',(time.time()+330,lease[0]))
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('worker',json.dumps(dict(heartbeat=app.store.now()))))
            current=app.store.get(incident_id,db)
            current['agent']=dict(status='RUNNING',trajectory=list(trajectory))
            app.store.save(db,current,'agent_step',dict(tool=step['tool'],guardrail=step['guardrail']))
    result=run(outputs(),config,tools,evidence,control=control,record=record,prior=previous)
    query_results={s['tool']:s['result'] for s in result['trajectory'] if s['guardrail']['allowed'] and s['tool'] in ('query_metrics','query_logs','get_trace')}
    result['correlation']=correlate(query_results.get('query_metrics',{}).get('records',[]),
                                    query_results.get('query_logs',{}).get('records',[]),
                                    query_results.get('get_trace',{}).get('records',[]))
    return result
