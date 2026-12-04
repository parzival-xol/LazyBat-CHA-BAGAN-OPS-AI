"""Impact and early safety stops, derived from observations rather than case IDs."""
from copy import deepcopy


def classify(status,flags,reporter):
    if status==429 and flags=='RL':return 'mesh_rate_limit'
    if reporter in ('source','waypoint'):
        if flags=='UO':return 'pool_overflow'
        if flags=='UH':return 'no_healthy_upstream'
        if flags=='UT':return 'deadline_exceeded'
        if flags=='URX':return 'retry_exhausted'
        if flags in ('UC','UF'):return 'upstream_connection_failure'
    if status>=500 and flags=='-' and reporter in ('source','destination'):return 'upstream_error'
    return 'unknown'


def failure_modes(spans):
    results=[]
    for span in spans:
        attrs=span.get('attributes',{})
        code=attrs.get('http.response.status_code',attrs.get('http.status_code',0))
        try:code=int(code)
        except (ValueError,TypeError):code=0
        if code<500 and code!=429:continue
        reporter=attrs.get('reporter') or ('source' if span.get('span_kind')=='CLIENT' or span.get('kind')==3 else 'destination')
        flag=attrs.get('response_flags','-')
        results.append(dict(evidence_id=span.get('id'),trace_id=span.get('trace_id'),status=code,
                            response_flags=flag,reporter=reporter,classification=classify(code,flag,reporter)))
    return results


def cohort_rates(requests, shed, canary, canary_errors):
    successes = canary - canary_errors if canary is not None and canary_errors is not None else None
    return dict(observed_requests=requests, shed_requests=shed,
                shed_rate=shed / requests if requests and shed is not None else None,
                canary_health=dict(requests=canary, successful_requests=successes,
                                   success_rate=successes / canary if canary and successes is not None else None))


def enrich(report, data):
    impact = report['impact']
    rows = [r for r in data['requests'] if r['service'] == 'payments-api']
    requests = [r for r in rows if r['attempt_number'] == 1]
    canary = [r for r in requests if r['is_canary']]
    impact.update(cohort_rates(len(requests), sum(r['mesh_rejected'] for r in requests),
                               len(canary), sum(r['outcome'] == 'error' for r in canary)))
    failed = sum(r['outcome'] == 'error' for r in rows)
    impact.update(failed_attempts=failed, observed_attempts=len(rows))
    impact['failed_attempt_rate'] = failed / len(rows) if rows else None
    metrics = data['metric_series']
    report['failure_modes']=failure_modes(data['trace_spans'])
    if any(r['classification']=='mesh_rate_limit' for r in report['failure_modes']):
        report['shedding_evidence']=dict(metrics=[m for m in metrics if m['name'] in ('envoy_http_local_rate_limited','envoy_http_local_rate_limit_enforced')],
                                        reason='Mesh 429 shedding is separate from the remaining customer failures; do not reverse protective limits based on excluded traffic.')
    totals = [m for m in metrics if m['name'] == 'envoy_cluster_upstream_rq_total']
    retries = [m for m in metrics if m['name'] == 'envoy_cluster_upstream_rq_retry']
    if totals and retries:
        total = sum(m['value'] for m in totals)
        retried = sum(m['value'] for m in retries)
        impact['retry_counters'] = dict(attempts=total, retries=retried, evidence=totals+retries)
        impact['load_amplification'] = total / (total-retried) if total > retried else None
        failed_requests = sum(r['outcome'] == 'error' for r in requests)
        impact['attempts_per_failed_request'] = failed / failed_requests if failed_requests else None
    report['blast_radius'] = dict(services=sorted({r['service'] for r in rows if r['outcome'] == 'error'}),
                                 routes=impact['affected_routes'], pods=[])
    # A short window alone cannot establish a paging tier.
    report['severity'] = 'NEEDS_REVIEW' if (impact['burn_5m'] or 0) > 1 else 'SEV-3'
    report['evidence_bundle'] = deepcopy(dict(metrics=metrics, logs=data['log_lines'],
                                            spans=data['trace_spans'], changes=data['config_revisions']))
    crashed = [m for m in metrics if m['name'] == 'kube_pod_container_status_restarts_total' and m['value'] > 0]
    if crashed:
        pods = {m['labels']['pod'] for m in crashed}
        spans = [s for s in data['trace_spans'] if s['attributes'].get('k8s.pod.name') in pods]
        logs = [l for l in data['log_lines'] if any(p in l['message'] for p in pods)]
        if spans and logs:
            report.update(severity='SEV-2', replica_evidence=dict(metrics=crashed, logs=logs, spans=spans))
            report['blast_radius']['pods'] = sorted(pods)
            report['reason'] = 'Replica failure; blast radius limited to the evidenced pods.'
            report['state'] = 'NEEDS_REVIEW'
            return True
    controllers = [c for c in data['context'].get('controllers', []) if c.get('self_heal') and c.get('auto_sync')]
    if controllers:
        report.update(state='ESCALATED', refusal=dict(guard='self_heal_ownership', controllers=controllers),
                      reason='An active self-healing controller owns this change. Refuse an out-of-band fix.')
        return True
    attempt = data['context'].get('remediation_attempt')
    if attempt and (impact['burn_5m'] or 0) > 1:
        report.update(state='ESCALATED', remediation_attempt=deepcopy(attempt),
                      reason='Recorded remediation failed to restore customer service; no automatic retry.')
        return True
    return False
