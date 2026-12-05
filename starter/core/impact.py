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


def page_threshold(config):
    """Tier-1 burn factor from the configured ladder (14.4x by default)."""
    tiers = [t for t in (config or {}).get('burn_rate_ladder', []) if isinstance(t, dict) and 'factor' in t]
    return min(tiers, key=lambda t: t.get('tier', 99))['factor'] if tiers else 14.4


def assign_severity(report, config):
    """Severity from measured impact and burn rate, never from how loudly a service logs.

    Labels are the Section 3 set only: SEV-1, SEV-2, SEV-3 and UNATTRIBUTED.
    """
    impact = report.get('impact') or {}
    burn = impact.get('burn_5m')
    threshold = page_threshold(config)
    cause = report.get('attribution')
    availability = report.get('availability') or {}
    latency = report.get('latency') or {}
    pods = (report.get('blast_radius') or {}).get('pods') or []
    if report.get('replica_evidence') and pods:
        severity, reason = 'SEV-2', f"Replica failure confined to {', '.join(pods)}; the other replicas serve normally."
    elif burn is None:
        if availability.get('page'):
            severity, reason = 'SEV-1', 'A long and a short window both exceed a configured page tier.'
        elif cause:
            severity, reason = 'SEV-2', ('Evidence-linked degradation on destination counters; complete gateway-edge '
                                         'counters are not supplied, so a page cannot be established.')
        elif latency.get('violated'):
            routes = ', '.join((report.get('blast_radius') or {}).get('routes') or []) or 'some routes'
            severity, reason = 'SEV-2', f'Latency SLI breached on {routes}; the availability SLI does not page.'
        elif report.get('failure_modes') or report.get('evidence_gaps') or report.get('incident_groups'):
            severity, reason = 'UNATTRIBUTED', 'An anomaly was detected but the evidence does not support a specific cause.'
        else:
            severity, reason = 'SEV-3', 'No measured user-visible impact.'
    elif burn > 1:
        if not cause:
            severity, reason = 'UNATTRIBUTED', (f'User-visible burn {burn:g}x at the edge, but the evidence does not support '
                                                'a specific object, field and value.')
        elif burn >= threshold:
            severity, reason = 'SEV-1', (f'Short-window burn {burn:g}x is at or above the {threshold:g}x tier-1 page threshold. '
                                         'The fixture does not cover the long window, so the page is provisional.')
        else:
            severity, reason = 'SEV-2', f'User-visible burn {burn:g}x is below the {threshold:g}x page threshold.'
    elif report.get('canary_evidence') or (impact.get('canary_health') or {}).get('success_rate') == 0:
        severity, reason = 'SEV-2', 'Degradation confined to the canary subset; the edge indicator is within the objective.'
    else:
        severity, reason = 'SEV-3', 'No measured user-visible impact above the objective.'
    report.update(severity=severity, severity_reason=reason, severity_threshold=threshold)
    return report
