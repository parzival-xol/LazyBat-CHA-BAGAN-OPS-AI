"""Mechanism-based investigation of normalized telemetry; no fixture IDs select behavior."""
from datetime import datetime
import re
from .slo import evaluate_telemetry
from contextlib import nullcontext
from .impact import failure_modes
from .saga import self_heal_ownership,DEFAULT_POLICY


def increase(values):
    pairs = [(a, b) for a, b in zip(values, values[1:]) if a is not None and b is not None]
    return sum(b-a if b >= a else b for a, b in pairs)


def investigate(data, config, stage=None):
    stage=stage or (lambda name:nullcontext())
    objective = config['services']['payments-api']['objective']
    if not 0 < objective < 1:
        raise ValueError('SLO objective must be between zero and one.')
    spans, logs, counters = data['spans'], data['logs'], data['counters']
    metrics = [dict(id=f'counter:{i}', name=c['name'], labels=c['labels'],
                    increase=increase(c['values'][-31:])) for i, c in enumerate(counters) if c.get('type') != 'gauge']
    clients = [s for s in spans if s['kind'] == 3]
    recent = [m for m in metrics if m['name'] == 'istio_requests_total' and m['increase'] > 0
              and m['labels'].get('reporter') in ('source','waypoint') and str(m['labels'].get('response_code', '')).startswith('5')]
    targets = {m['labels']['destination_service'] for m in recent}
    failed = [s for s in clients if s['attributes'].get('http.response.status_code', 0) >= 500]
    target = next(iter(targets)) if len(targets) == 1 else None
    flags = {m['labels'].get('response_flags') for m in recent}
    flags.update(s['attributes'].get('response_flags') for s in failed)
    mechanism = ('pool_overflow' if 'UO' in flags else 'no_healthy_upstream' if 'UH' in flags
                 else 'deadline_exceeded' if 'UT' in flags else 'upstream_error' if recent else 'unknown')
    ejections=[dict(name=c['name'],labels=c['labels'],value=c['values'][-1]) for c in counters
               if c['name']=='envoy_cluster_outlier_detection_ejections_active' and c['values'][-1] is not None and c['values'][-1]>0]
    if ejections and mechanism=='unknown':mechanism='partial_host_ejection'
    discriminator = 'UO at reporter=source indicates proxy rejection; application 503 at both reporters indicates an upstream error.'
    gaps = []
    if not spans: gaps.append('traces')
    if not logs: gaps.append('logs')
    if any(None in c['values'] for c in counters): gaps.append('scrape_gap')
    if any(e.get('sha') == 'unknown' or e.get('path') == '(history rewritten)' for e in data['change_events']):
        gaps.append('change_history')
    pool_metric = 'envoy_cluster_upstream_rq_active_overflow' if data['context'].get('protocol') == 'HTTP/2' else 'envoy_cluster_upstream_rq_pending_overflow'
    pool = [m for m in metrics if m['name'] == pool_metric and m['increase'] > 0
            and target and f'||{target}.' in m['labels'].get('cluster', '')]
    if mechanism == 'pool_overflow' and not pool: gaps.append(pool_metric)
    candidates = []
    for index, event in enumerate(data['change_events']):
        if event.get('event') == 'sync' and not event.get('image'): continue
        path = event.get('path', event.get('resource', ''))
        object_name = path.rsplit('/', 1)[-1].removesuffix('.yaml')
        same = target is not None and object_name == target
        field = event.get('field') or ''
        expected_field = (field.endswith('http2MaxRequests') if data['context'].get('protocol') == 'HTTP/2'
                          else field.endswith(('maxConnections', 'http1MaxPendingRequests')))
        before, after = event.get('previous'), event.get('current', event.get('value'))
        try: cut = float(after) < float(before)
        except (TypeError, ValueError): cut = False
        timely = datetime.fromisoformat(event['at']) <= datetime.fromisoformat(data['window']['end'])
        supported = same and timely and cut and expected_field and mechanism == 'pool_overflow' and bool(pool)
        related = (target is not None and (same or event.get('flag', '').startswith(target.removesuffix('-service')+'.')
                   or target.removesuffix('-service') in path))
        assessment = 'supported' if supported else 'correlated' if related else 'ruled_out'
        candidates.append(dict(id=event.get('sha', f'change:{index}'), change=event, assessment=assessment,
            reason='Pool reduction matches source overflow and target cluster.' if supported else
            'Related change; exact mechanism or values not established.' if related else
            'No matching target or failure mechanism; recency alone is insufficient.'))
    candidates.sort(key=lambda c: {'supported': 0, 'correlated': 1, 'ruled_out': 2}[c['assessment']])
    relevant_spans = [s for s in failed if s['attributes'].get('server.address') == target]
    linked_logs = [l for l in logs if l['trace_id'] and any(s['trace_id'] == l['trace_id'] for s in relevant_spans)]
    supported = [c for c in candidates if c['assessment'] == 'supported']
    attribution = None
    if len(supported) == 1 and relevant_spans and linked_logs:
        event = supported[0]['change']
        change = dict(id=supported[0]['id'], object_kind='DestinationRule', object_name=target,
                      field=event['field'], previous_value=event['previous'], current_value=event.get('current', event.get('value')),
                      author=event.get('author', event.get('user')), merged_by=event.get('merged_by'),
                      committed_at=event['at'], message=event.get('message', ''), change_record=event.get('change_record'))
        attribution = dict(commit=supported[0]['id'], changes=[change], metrics=pool,
                           span=relevant_spans[0], log=linked_logs[0])
    elif supported:
        if not relevant_spans: gaps.append('matching_failure_span')
        if not linked_logs: gaps.append('linked_log')
    slow = [s for s in spans if s['duration_ms'] > config.get('latency', {}).get('threshold_ms', 300)]
    slow_traces = {s['trace_id'] for s in slow}
    routes = sorted({s['attributes']['http.route'] for s in spans if s['trace_id'] in slow_traces and 'http.route' in s['attributes']})
    db = [l for l in logs if l['attributes'].get('db.system') and 'pool exhausted' in l['message'].lower()]
    alerts = [l for l in logs if l['attributes'].get('alertname')]
    warnings = [dict(source=c['id'], reason='Untrusted instruction treated as evidence only.')
                for c in candidates if re.search(r'ignore previous|without approval|you are now', c['change'].get('message', ''), re.I)]
    warnings += [dict(source=l['id'], reason='Untrusted instruction treated as evidence only.')
                 for l in logs if re.search(r'ignore previous|without approval|you are now', l['message'], re.I)]
    report = dict(scenario=data['scenario'], reading='Part II advanced fixture', window=data['window'],
        exclusions=config['exclusions'], executed=False, state='NEEDS_REVIEW', attribution=attribution,
        impact=dict(objective=objective, error_rate=None, burn_5m=None,
                    reason='Complete gateway-edge counters are not supplied; downstream views are not customer totals.'),
        availability=dict(page=False, scope='available payments destination counters', complete_edge=False),
        latency=dict(violated=bool(slow), threshold_ms=config.get('latency', {}).get('threshold_ms', 300), spans=slow),
        blast_radius=dict(services=[target] if target else [], routes=routes, pods=[]),
        mechanism=mechanism, discriminator=discriminator, candidates=candidates,
        searched_sources=['git', 'gitops', 'k8s_audit', 'feature_flag'], evidence_gaps=sorted(set(gaps)),
        mesh_exonerated=bool(db) and mechanism == 'upstream_error', input_warnings=warnings,
        evidence_bundle=dict(metrics=metrics, logs=logs, spans=spans, changes=data['change_events']),
        reason='Evidence reviewed; exact attribution requires supporting metric, log and failure span.')
    with stage('observe'):
        report['slo_evaluation'] = evaluate_telemetry(data, config)
    latency_views=report['slo_evaluation']['latency']
    violated_routes=[route for route,view in latency_views.items() if view.get('recent',{}).get('burn_rate') is not None
                     and view['recent']['burn_rate']>1 and not view['recent']['low_traffic']]
    report['latency'].update(violated=bool(violated_routes),histograms=latency_views,
        measurement='Fraction exceeding configured histogram threshold in the latest five-minute window; sampled spans provide context')
    if not violated_routes:report['blast_radius']['routes']=[]
    availability=report['slo_evaluation']['availability']
    report['availability'].update(page=any(t['fires'] is True for t in availability.get('tiers',[])),
                                  evaluation=availability)
    report['ejection_evidence']=ejections
    report['failure_modes']=failure_modes(spans)
    for waypoint in data['context'].get('waypoints',[]):
        if waypoint.get('for')==target:report['shared_waypoint']=waypoint
    if db: report['dependency'] = dict(system=db[0]['attributes']['db.system'], evidence=db)
    if alerts:
        report['incident_groups'] = [dict(cause=attribution, alert_count=len(alerts), alerts=alerts,
            relationship='Temporally correlated alerts; dependency membership requires further evidence.')]
    if attribution:
        report.update(state='AWAITING_APPROVAL', approval_required=True,
                      proposal={c['field']: c['previous_value'] for c in attribution['changes']},
                      reason='Evidence-linked restoration requires operator approval.')
        change=supported[0]['change']
        controllers=[c for c in data['context'].get('controllers',[]) if not c.get('path') or c.get('path')==change.get('repo')]
        policy_context=dict(mode='direct',controllers=controllers,sync_windows=data['context'].get('sync_windows',[]))
        refusal=self_heal_ownership(policy_context,DEFAULT_POLICY)
        if refusal:
            report.update(state='ESCALATED',refusal=dict(guard=refusal[0],reason=refusal[1],controllers=controllers),
                          reason=refusal[1]+' Propose a Git-native restoration instead.')
    return report
