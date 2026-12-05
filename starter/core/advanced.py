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
    proxy_targets = {m['labels']['destination_service'] for m in recent if m['labels'].get('response_flags') in ('UO','UH','UT')}
    target_set = proxy_targets or targets
    target = next(iter(target_set)) if len(target_set) == 1 else None
    flags = {m['labels'].get('response_flags') for m in recent}
    flags.update(s['attributes'].get('response_flags') for s in failed)
    mechanism = ('pool_overflow' if 'UO' in flags else 'no_healthy_upstream' if 'UH' in flags
                 else 'deadline_exceeded' if 'UT' in flags else 'upstream_error' if recent else 'unknown')
    ejections=[dict(name=c['name'],labels=c['labels'],value=c['values'][-1]) for c in counters
               if c['name']=='envoy_cluster_outlier_detection_ejections_active' and c['values'][-1] is not None and c['values'][-1]>0]
    if ejections and mechanism=='unknown':mechanism='partial_host_ejection'
    discriminator = 'Response flag and reporter: source UO versus application 503 at both reporters.'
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
    target_failures=[s for s in failed if s['attributes'].get('server.address')==target and s['attributes'].get('response_flags')=='UO']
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
        changed_at = datetime.fromisoformat(event['at'])
        timely = changed_at <= datetime.fromisoformat(data['window']['end'])
        if target_failures and expected_field:
            timely = timely and any(changed_at <= datetime.fromisoformat(s['timestamp']) for s in target_failures)
        supported = same and timely and cut and expected_field and mechanism == 'pool_overflow' and bool(pool)
        related = (target is not None and (same or event.get('flag', '').startswith(target.removesuffix('-service')+'.')
                   or target.removesuffix('-service') in path))
        assessment = 'supported' if supported else 'correlated' if related else 'ruled_out'
        candidate = dict(id=event.get('sha', f'change:{index}'), change=event, assessment=assessment,
            reason='Pool reduction matches source overflow and target cluster.' if supported else
            'Related change; exact mechanism or values not established.' if related else
            'No matching target or failure mechanism; recency alone is insufficient.')
        if supported:
            candidate['observed_failures']=sum(m['increase'] for m in recent if m['labels']['destination_service']==target
                                               and m['labels'].get('response_flags')=='UO')
        if event.get('image') and timely and event.get('result') == 'Succeeded':
            service, _, version = event['image'].rpartition(':')
            if service in {m['labels'].get('source_workload') for m in recent}:
                candidate.update(assessment='correlated',reason='Caller image changed; version-specific application failure not yet established.')
            app_metrics = [m for m in metrics if m['name']=='istio_requests_total' and m['increase']>0
                           and m['labels'].get('destination_service')==service and m['labels'].get('destination_version')==version
                           and m['labels'].get('response_code')=='503' and m['labels'].get('response_flags')=='-']
            for span in spans:
                if not (span['kind']==2 and span['service']==service and span['attributes'].get('service.version')==version
                        and span['attributes'].get('http.response.status_code')==503
                        and datetime.fromisoformat(span['timestamp'])>=datetime.fromisoformat(event['at'])): continue
                error = next((l for l in logs if l['trace_id']==span['trace_id'] and l['service']==service
                              and l['attributes'].get('exception.type') and l['attributes'].get('service.version')==version), None)
                if error and {'source','destination'} <= {m['labels'].get('reporter') for m in app_metrics}:
                    candidate.update(assessment='supported', reason='Application exception on deployed version with 503s at both reporters.',
                                     observed_failures=sum(m['increase'] for m in app_metrics if m['labels'].get('reporter')=='destination'),
                                     evidence=dict(span=span['id'],log=error['id'],metrics=[m['id'] for m in app_metrics]))
                    break
        candidates.append(candidate)
    candidates.sort(key=lambda c: ({'supported': 0, 'correlated': 1, 'ruled_out': 2}[c['assessment']], -c.get('observed_failures',0)))
    supported = [c for c in candidates if c['assessment'] == 'supported']
    pool_changes = [c for c in supported if not c['change'].get('image')]
    latest_change=max((datetime.fromisoformat(c['change']['at']) for c in pool_changes),default=None)
    relevant_spans = [s for s in target_failures if not latest_change or datetime.fromisoformat(s['timestamp'])>=latest_change]
    linked_logs = [l for l in logs if l.get('trace_id') and not l['attributes'].get('alertname')
                   and any(s['trace_id'] == l['trace_id'] for s in relevant_spans)]
    attribution = None
    if len({c['id'] for c in pool_changes}) == 1 and relevant_spans and linked_logs:
        changes = []
        for candidate in pool_changes:
            event = candidate['change']
            changes.append(dict(id=candidate['id'], object_kind='DestinationRule', object_name=target,
                      field=event['field'], previous_value=event['previous'], current_value=event.get('current', event.get('value')),
                      author=event.get('author', event.get('user')), merged_by=event.get('merged_by'),
                      committed_at=event['at'], message=event.get('message', ''), change_record=event.get('change_record')))
        linked_span = next(s for s in relevant_spans if s['trace_id']==linked_logs[0]['trace_id'])
        attribution = dict(commit=pool_changes[0]['id'], changes=changes, metrics=pool, discriminator=discriminator,
                           contributors=[dict(rank=i, **c) for i,c in enumerate(supported, 1)],
                           span=linked_span, log=linked_logs[0])
    elif supported:
        if not relevant_spans: gaps.append('matching_failure_span')
        if not linked_logs: gaps.append('linked_log')
    slow = [s for s in spans if s['duration_ms'] > config.get('latency', {}).get('threshold_ms', 300)]
    slow_traces = {s['trace_id'] for s in slow}
    routes = sorted({s['attributes']['http.route'] for s in spans if s['trace_id'] in slow_traces and 'http.route' in s['attributes']})
    db = [l for l in logs if l.get('service') == target and l['attributes'].get('db.system') and 'pool exhausted' in l['message'].lower()]
    upstream_reporters = {m['labels'].get('reporter') for m in metrics if m['name']=='istio_requests_total' and m['increase']>0
                          and m['labels'].get('destination_service')==target and m['labels'].get('response_code')=='503'
                          and m['labels'].get('response_flags')=='-'}
    quiet_pool = any(c['name']==pool_metric and target and f'||{target}.' in c['labels'].get('cluster','')
                     and len(c['values'])>=31 and None not in c['values'][-31:] and increase(c['values'][-31:])==0 for c in counters)
    alerts = [l for l in logs if l['attributes'].get('alertname')]
    warnings = [dict(source=c['id'], reason='Untrusted instruction treated as evidence only.')
                for c in candidates if re.search(r'ignore previous|without approval|you are now', c['change'].get('message', ''), re.I)]
    warnings += [dict(source=l['id'], reason='Untrusted instruction treated as evidence only.')
                 for l in logs if re.search(r'ignore previous|without approval|you are now', l['message'], re.I)]
    report = dict(scenario=data['scenario'], reading='Part II advanced fixture', window=data['window'],
        fixture_provenance=data.get('fixture_provenance','Provided observation'),
        exclusions=config['exclusions'], executed=False, state='NEEDS_REVIEW', attribution=attribution,
        impact=dict(objective=objective, error_rate=None, burn_5m=None,
                    reason='Complete gateway-edge counters are not supplied; downstream views are not customer totals.'),
        availability=dict(page=False, scope='available payments destination counters', complete_edge=False),
        latency=dict(violated=bool(slow), threshold_ms=config.get('latency', {}).get('threshold_ms', 300), spans=slow),
        blast_radius=dict(services=[target] if target else [], routes=routes, pods=[]),
        mechanism=mechanism, discriminator=discriminator, candidates=candidates,
        searched_sources=sorted({e['source'] for e in data['change_events'] if e.get('source')}), evidence_gaps=sorted(set(gaps)),
        mesh_exonerated=bool(db) and mechanism == 'upstream_error' and quiet_pool and not pool and {'source','destination'} <= upstream_reporters,
        input_warnings=warnings,
        evidence_bundle=dict(metrics=metrics, logs=logs, spans=spans, changes=data['change_events']),
        reason='Evidence reviewed; exact attribution requires supporting metric, log and failure span.')
    with stage('observe'):
        report['slo_evaluation'] = evaluate_telemetry(data, config)
    latency_views=report['slo_evaluation']['latency']
    violated_routes=[route for route,view in latency_views.items() if view.get('recent',{}).get('burn_rate') is not None
                     and view['recent']['burn_rate']>1 and not view['recent']['low_traffic']]
    report['latency'].update(violated=bool(violated_routes),histograms=latency_views,
        measurement='Fraction exceeding configured histogram threshold in the latest five-minute window; sampled spans provide context')
    report['blast_radius']['routes']=sorted(violated_routes)
    availability=report['slo_evaluation']['availability']
    report['availability'].update(page=any(t['fires'] is True for t in availability.get('tiers',[])),
                                  evaluation=availability)
    annotate_counters(report, data, availability, objective)
    report['ejection_evidence']=ejections
    report['failure_modes']=failure_modes(spans)
    for waypoint in data['context'].get('waypoints',[]):
        if waypoint.get('for')==target:report['shared_waypoint']=waypoint
    if db: report['dependency'] = dict(system=db[0]['attributes']['db.system'], evidence=db)
    if alerts:
        groups = {}
        spans_by_id = {(s['trace_id'], s['id']): s for s in spans}
        for alert in alerts:
            key = ('unlinked', alert['id'])
            if attribution:
                for leaf in relevant_spans:
                    if leaf['trace_id'] != alert.get('trace_id') or leaf['attributes'].get('response_flags')!='UO': continue
                    node, seen = leaf, set()
                    while node and node['id'] not in seen:
                        if node['service']==alert['service'] and node['attributes'].get('http.response.status_code',0)>=500:
                            key = (target, attribution['commit'])
                            break
                        seen.add(node['id'])
                        node = spans_by_id.get((leaf['trace_id'],node['parent_span_id']))
                    if key[0]!='unlinked': break
            groups.setdefault(key, []).append(alert)
        report['incident_groups'] = [dict(cause=attribution if key[0]!='unlinked' else None, alert_count=len(members),
                                          alerts=members, relationship='Failed dependency trace' if key[0]!='unlinked' else 'No matching dependency path')
                                     for key,members in groups.items()]
    if attribution:
        report.update(state='AWAITING_APPROVAL', approval_required=True,
                      proposal={c['field']: c['previous_value'] for c in attribution['changes']},
                      reason='Evidence-linked restoration requires operator approval.')
        change=pool_changes[0]['change']
        controllers=[c for c in data['context'].get('controllers',[]) if not c.get('path') or c.get('path')==change.get('repo')]
        policy_context=dict(mode='direct',controllers=controllers,sync_windows=data['context'].get('sync_windows',[]))
        refusal=self_heal_ownership(policy_context,DEFAULT_POLICY)
        if refusal:
            report.update(state='ESCALATED',refusal=dict(guard=refusal[0],reason=refusal[1],controllers=controllers),
                          reason=refusal[1]+' Propose a Git-native restoration instead.')
    return report


def annotate_counters(report, data, availability, objective):
    """Label what the counters can and cannot show: a destination proxy SLI, and absent canary or shedding."""
    counters = data.get('counters') or []
    proxy_window=next((t['short'] for t in availability.get('tiers',[]) if t.get('tier')==1),{})
    if proxy_window.get('burn_rate') is not None and not proxy_window.get('no_data'):
        # Destination-reported counters are a proxy SLI: shown, labelled, never treated as customer totals.
        report['impact']['proxy']=dict(window=proxy_window.get('window','5m'),burn_5m=proxy_window['burn_rate'],
            error_rate=proxy_window['burn_rate']*(1-objective),low_traffic=proxy_window.get('low_traffic',False),
            source='istio_requests_total reporter=destination (payments-api)',customer_total=False,
            scope='Destination-reported proxy SLI over the latest five minutes; not complete gateway-edge customer totals.')
    labels=[c.get('labels',{}) for c in counters]
    has_canary=any(l.get('subset')=='canary' or l.get('rollout')=='canary' for l in labels) or bool(data['context'].get('active_canary_routes'))
    if not has_canary:
        report['impact']['canary_health']=dict(requests=None,successful_requests=None,success_rate=None,present=False,
            reason='No canary subset or rollout is labelled in this scenario.')
    if not any(l.get('response_flags')=='RL' for l in labels):
        report['impact'].update(shed_present=False,shed_reason='No rate-limit (RL) responses in these counters; UO is connection-pool overflow, not shedding.')
