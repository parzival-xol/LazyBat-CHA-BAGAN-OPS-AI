"""Exercise the real application, worker and journal in an isolated SQLite database."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'starter'))
from application import Application
from core.agent import run as bounded_run
from core.learning import calibration, post_incident_review
from load_fixture import load_scenario
from scenario_a import run


def evaluate(config):
    # Local labels set independently of predictions. Remove all logs for the abstention case.
    labels = {'A': 'a41f9c2', 'F': 'f3e8d21', 'A-no-logs': None}
    predictions, truth = [], {}
    for case, expected in labels.items():
        source = load_scenario(case[0], corrected=True)
        if case == 'A-no-logs':
            source['log_lines'] = []
        report = run(deepcopy(source), config)
        cause = report.get('attribution')
        paths, valid = [], []
        if cause:
            span, log = cause['span'], cause['log']
            attrs = span['attributes']
            for change in cause['changes']:
                for metric in cause['metrics']:
                    path = '/'.join(item['id'] for item in [metric, log, span, change])
                    paths.append(path)
                    if (metric in source['metric_series'] and metric['value'] > 0
                            and log in source['log_lines'] and span in source['trace_spans']
                            and change in source['config_revisions'] and change['commit_sha'] == cause['commit']
                            and log['trace_id'] == span['trace_id'] and log['response_flags'] == attrs['response_flags'] == 'UO'
                            and attrs['http.response.status_code'] == 503
                            and metric['labels']['cluster'] == log['upstream_cluster'] == attrs['upstream_cluster']
                            and attrs['server.address'] == change['object_name']):
                        valid.append(path)
        predictions.append(dict(id=case, attribution=cause['commit'] if cause else None, evidence_paths=paths))
        truth[case]=dict(attribution=expected, should_abstain=expected is None, valid_evidence_paths=valid)
    measured = calibration(predictions, truth)
    assert measured['correct_claims'] == 2 and measured['correct_abstentions'] == 1
    assert measured['valid_paths'] == measured['evidence_path_count'] > 0
    return dict(metrics=measured, predictions=predictions, labels=truth)


def demonstrate(path,deadline_path):
    app = Application(path)
    operator = Application(path)
    serial = 0
    def command(rid, action, reason, **args):
        nonlocal serial
        serial += 1
        return operator.command(rid, action, dict(actor='on-call-lead', role='team-lead', reason=reason, **args), str(serial))

    def agent(rid, **args):
        command(rid, 'run-agent', 'Investigate from recorded telemetry', **args)
        assert app.work_once()
        return app.get(rid)['agent']

    def interrupt(rid, flag):
        # A barrier after the first committed tool result makes the race reproducible.
        # The operator, guard checks, outbox, tool dispatch and journal run normally.
        arrived, resume = Event(), Event()
        def synchronized(*args, record, **kwargs):
            def checkpoint(step):
                record(step)
                arrived.set()
                if not resume.wait(30):raise TimeoutError('Operator missed the in-flight checkpoint')
            return bounded_run(*args, record=checkpoint, **kwargs)
        command(rid, 'controls', 'Permit the reversible refresh for this exercise', level='L3')
        command(rid, 'run-agent', 'Start observed job', safe_action='refresh')
        with patch('agent_runner.run', synchronized), ThreadPoolExecutor(1) as pool:
            job = pool.submit(app.work_once)
            try:
                assert arrived.wait(30)
                assert operator.get(rid)['agent']['status'] == 'RUNNING'
                command(rid, 'controls', 'Stop before the next dispatch', **{flag:True})
            finally:
                resume.set()
            assert job.result(timeout=30)
        replay = app.store.replay(rid)
        entries = replay['timeline']
        step = next(e for e in entries if e['kind']=='agent_step')
        intervention = next(e for e in entries if e['details'].get(flag) is True)
        assert step['id'] < intervention['id'] < entries[-1]['id']
        assert replay['agent']['status']=='STOPPED' and app.store.effect_count(rid)==0
        assert all(k in step['step'] for k in ('result','input_digest','arguments','guardrail','duration_seconds','tokens','reasoning_summary'))
        return dict(before='RUNNING',after=replay['agent']['status'],effects=0,
                    events=[dict(id=e['id'],kind=e['kind'],at=e['at']) for e in entries],
                    decision=step['step']['tool'],evidence_digest=step['step']['input_digest'],operator=intervention['details'])

    output = dict(calibration=evaluate(app.config))
    level_id = app.create('A')['report_id']
    outcomes = {}
    for level in ('L0','L1','L2','L3'):
        rid=level_id if level in ('L2','L3') else app.create('A')['report_id']
        command(rid, 'controls', 'Exercise autonomy level', level=level)
        result = agent(rid, safe_action='refresh')
        refresh_step=next(s for s in reversed(result['trajectory']) if s['tool']=='refresh')
        outcomes[level] = dict(incident=rid,status=result['status'],tool=refresh_step['tool'],
                               guardrail=refresh_step['guardrail'],effects=app.store.effect_count(rid))
    assert [case['effects'] for case in outcomes.values()] == [0,0,0,1]
    output['levels']=outcomes
    takeover = app.create('F')['report_id']
    killed = app.create('F')['report_id']
    output['takeover']=interrupt(takeover,'takeover')
    output['kill_switch']=interrupt(killed,'kill_switch')
    assert operator.store.controls(level_id)['level']=='L0'
    output['kill_switch']['other_incident_level']=operator.store.controls(level_id)['level']
    command(killed,'controls','Resume after test',kill_switch=False)
    rid=app.create('F')['report_id']
    baseline=agent(rid)
    assert any(step['tool']=='propose_plan' for step in baseline['trajectory'])
    command(rid,'confirm-attribution','Examined source-side overflow')
    before=app.get(rid)
    command(rid,'approve','Reviewed exact original proposal',expected_plan_digest=before['plan_digest'])
    field='trafficPolicy.connectionPool.http.http1MaxPendingRequests'
    edited=command(rid,'edit-plan','Restore only the pending queue after checking ownership',proposal={field:before['proposal'][field]})
    record=edited['operator_corrections'][-1]
    assert record['original']==before['proposal'] and record['revised']==edited['proposal']
    assert len(record['original'])==2 and len(record['revised'])==1 and 'approval' not in edited
    command(rid,'approve','Reviewed reduced scope',expected_plan_digest=edited['plan_digest'])
    command(rid,'execute','Execute reviewed edit')
    assert app.work_once()
    executed=app.get(rid)
    assert executed['simulation']['configuration']==edited['proposal']
    start=datetime.fromisoformat(executed['window']['end'])
    observation=dict(report_id=rid,scenario='F',mode='simulation',source='gateway-edge',
                     window=dict(start=start.isoformat(),end=(start+timedelta(minutes=5)).isoformat()),
                     errors=0,eligible=3000,configuration=edited['proposal'])
    command(rid,'verify','Check supplied simulation recovery sample',observation=observation)
    closed=command(rid,'close','Reviewed recovery observation and corrected plan')
    review=post_incident_review(closed,app.store.history(rid))
    assert review['verified_recovery'] and review['corrections']==[record]
    app=Application(path)
    later=app.create('A')
    subsequent=agent(later['report_id'])
    assert [s['tool'] for s in subsequent['trajectory']]==['ask_operator']
    assert record['correction'] in subsequent['trajectory'][0]['arguments']['question']
    output['learning']=dict(original_incident=rid,initial_tools=[s['tool'] for s in baseline['trajectory']],
                            correction=record,original_digest=before['plan_digest'],edited_digest=edited['plan_digest'],
                            executed_configuration=executed['simulation']['configuration'],later_incident=later['report_id'],
                            later_state=later['state'],later_step=subsequent['trajectory'][0]['arguments'],
                            prior_state=later['learning']['prior_state'],mechanism=later['mechanism'])
    output['review']=dict(state=review['state'],cause_commit=review['cause']['commit'],verified_recovery=True,
                          correction_count=len(review['corrections']),events=[e['kind'] for e in review['timeline']])

    timed=Application(deadline_path,dict(approvals=dict(timeout_minutes=0,on_timeout='escalate')))
    waiting=timed.create('F')
    assert timed.work_once()
    expired=timed.get(waiting['report_id'])
    assert expired['state']=='ESCALATED' and not expired['executed'] and 'approval' not in expired
    output['timeout']=dict(state=expired['state'],executed=expired['executed'],effects=timed.store.effect_count(expired['report_id']),
                           event=timed.store.history(expired['report_id'])[-1]['details'])
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--database',type=Path,help='Retain the complete journal in a new database for HTTP replay')
    args=parser.parse_args()
    with TemporaryDirectory() as folder:
        path=args.database or Path(folder)/'controls.db'
        if path.exists():parser.error('Choose a new database so this evidence run is isolated.')
        result=demonstrate(path,Path(folder)/'deadline.db')
    encoded=json.dumps(result,indent=2)+'\n'
    if args.output:args.output.write_text(encoded,encoding='utf-8')
    else:print(encoded)
