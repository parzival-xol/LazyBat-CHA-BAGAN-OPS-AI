"""Pure counter arithmetic. Missing intervals stay unknown; reporters are never added."""
import math
import json


def seconds(window):
    return int(window[:-1]) * {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}[window[-1]]


def increments(values):
    if any(v is not None and (type(v) not in (int, float) or not math.isfinite(v) or v < 0) for v in values):
        raise ValueError('Counters must contain finite nonnegative numbers or explicit gaps.')
    return [None if a is None or b is None else b-a if b >= a else b
            for a, b in zip(values, values[1:])]


def evaluate(totals, errors, *, objective, step_seconds=60, method='occurrences',
             min_requests=1, ladder=(), intervals=False):
    if not 0 < objective < 1 or method not in ('occurrences', 'timeslices'):
        raise ValueError('Invalid objective or budgeting method.')
    if len(totals) != len(errors) or len(totals) < (1 if intervals else 2) or step_seconds <= 0 or min_requests < 0:
        raise ValueError('Matching counters need at least two samples and a positive interval.')
    if intervals:
        for values in (totals,errors):
            if any(v is not None and (type(v) not in (int,float) or not math.isfinite(v) or v<0) for v in values):
                raise ValueError('Interval counts must be nonnegative finite numbers or explicit gaps.')
    ts, es = (totals,errors) if intervals else (increments(totals),increments(errors))
    if any(e > t for t, e in zip(ts, es) if t is not None and e is not None):
        raise ValueError('Failed requests cannot exceed total requests in an interval.')
    known = [(t,e) for t,e in zip(ts,es) if t is not None and e is not None]
    total, failed = sum(t for t,e in known), sum(e for t,e in known)
    gaps = [i+1 for i,(t,e) in enumerate(zip(ts,es)) if t is None or e is None]
    slices = [e/t > 1-objective+1e-12 for t,e in known if t > 0]
    rate = (failed/total if method == 'occurrences' else sum(slices)/len(slices)) if total and not gaps else None
    burn = rate/(1-objective) if rate is not None else None
    allowed = total*(1-objective) if method == 'occurrences' else len(slices)*(1-objective)
    spent = failed if method == 'occurrences' else sum(slices)
    result = dict(eligible=total, errors=failed, error_rate=rate, burn_rate=burn,
        objective=objective, method=method, coverage_seconds=len(ts)*step_seconds,
        low_traffic=total < min_requests, no_data=bool(gaps) or total == 0, gap_intervals=gaps,
        observed_budget=dict(allowed=allowed, consumed=spent, remaining=allowed-spent,
                             scope='observed window; not a complete 30-day budget'), tiers=[])
    for tier in ladder:
        windows = {}
        for name in ('long','short'):
            n = seconds(tier[name]) // step_seconds
            if n < 1 or n > len(ts):
                windows[name] = dict(window=tier[name], burn_rate=None, reason='Insufficient coverage')
            else:
                count=n if intervals else n+1
                view = evaluate(totals[-count:], errors[-count:], objective=objective,
                                step_seconds=step_seconds, method=method, min_requests=min_requests,intervals=intervals)
                windows[name] = dict(window=tier[name], burn_rate=view['burn_rate'],
                                     low_traffic=view['low_traffic'], no_data=view['no_data'])
        valid = all(w['burn_rate'] is not None for w in windows.values())
        fires = (all(w['burn_rate']+1e-10 >= tier['factor'] and not w['low_traffic'] for w in windows.values())
                 if valid else None)
        result['tiers'].append(dict(tier=tier['tier'], factor=tier['factor'], fires=fires, **windows))
    return result


def combine(series):
    """Reset each constituent before summing; an aggregate reset is ambiguous."""
    if not series: return []
    deltas = [increments(s['values']) for s in series]
    if len({len(d) for d in deltas}) != 1: raise ValueError('Counter lengths differ.')
    return [None if None in group else sum(group) for group in zip(*deltas)]


def evaluate_telemetry(data, config):
    settings = config['services']['payments-api']
    counters = data['counters']
    # The supplied data lacks full gateway counters. Label this proxy SLI explicitly.
    aggregate = [c for c in counters if c['name'] == 'istio_requests_total'
                 and c['labels'].get('reporter') == 'destination'
                 and c['labels'].get('destination_service') == 'payments-api'
                 and not any(k in c['labels'] for k in ('pod','route'))]
    def view(series, good=None):
        if not series: return dict(no_data=True, reason='No matching counters', tiers=[])
        total = combine(series)
        bad = [c for c in series if (c['labels'].get('outcome') == 'error' or str(c['labels'].get('response_code','')).startswith('5'))]
        errors = combine(bad) if bad else [0]*len(total)
        if good is not None:
            good_values = combine(good)
            errors=[None if t is None or g is None or g>t else t-g for t,g in zip(total,good_values)]
        options=dict(objective=config.get('latency',{}).get('objective',.99) if good is not None else settings['objective'],
                        step_seconds=data['window']['step_seconds'],
                        method=settings.get('budgeting_method','occurrences'),
                        min_requests=config.get('low_traffic', {}).get('min_requests',100),intervals=True)
        result=evaluate(total,errors,ladder=config['burn_rate_ladder'],**options)
        n=max(1,300//data['window']['step_seconds'])
        result['recent']=evaluate(total[-n:],errors[-n:],**options)
        return result
    result = dict(availability=view(aggregate), merchants={}, routes={}, latency={})
    result['availability'].update(scope='payments destination proxy SLI', complete_edge=False)
    for merchant in sorted({c['labels']['merchant'] for c in counters if 'merchant' in c['labels']}):
        series = [c for c in counters if c['name'] == 'payments_requests_total' and c['labels'].get('merchant') == merchant]
        result['merchants'][merchant] = view(series)
    for route in sorted({c['labels']['route'] for c in counters if 'route' in c['labels']}):
        series = [c for c in counters if c['name'] == 'istio_requests_total' and c['labels'].get('route') == route]
        if series: result['routes'][route] = view(series)
        buckets = [c for c in counters if c['name'] == 'istio_request_duration_milliseconds_bucket' and c['labels'].get('route') == route]
        all_bucket = [c for c in buckets if c['labels'].get('le') == '+Inf']
        good = [c for c in buckets if c['labels'].get('le') == str(config.get('latency',{}).get('threshold_ms',300))]
        if all_bucket and good: result['latency'][route] = view(all_bucket, good)
    result['no_data_alert'] = any(None in c['values'][-2:] for c in counters)
    result['historical_gaps'] = any(None in c['values'] for c in counters)
    return result


def prometheus_rules(config):
    """Export paired occurrence rules for the documented gateway-edge counter contract."""
    service=config['services']['payments-api']
    if service.get('budgeting_method','occurrences')!='occurrences':
        raise ValueError('Prometheus export uses occurrence counters; evaluate timeslices in the application.')
    def selector(extra=None):
        labels=['service="payments-api"','source="gateway-edge"']
        for key,value in (extra or {}).items():
            if key.endswith('_gt'):
                if value!=1:raise ValueError('Rule export supports the documented attempt_number_gt: 1 exclusion.')
                labels.append(key[:-3]+'=~"[2-9]|[1-9][0-9]+"')
            else:labels.append(key+'='+json.dumps(str(value).lower() if type(value) is bool else str(value)))
        return '{'+','.join(labels)+'}'
    def rate(metric,window):
        value=f'rate({metric}{selector()}[{window}])'
        for exclusion in config['exclusions']:
            if exclusion['enabled']:
                value=f'({value} unless rate({metric}{selector(exclusion["match"])}[{window}]))'
        return 'sum('+value+')'
    rules=[]
    allowed=1-service['objective']
    for tier in config['burn_rate_ladder']:
        burns=[f'(({rate("http_requests_errors_total",tier[w])}) / ({rate("http_requests_total",tier[w])}) / {allowed}) >= {tier["factor"]}' for w in ('long','short')]
        rules.append(dict(alert=f'PaymentsBurnTier{tier["tier"]}',expr=' and '.join(burns),
                          labels=dict(service='payments-api',tier=str(tier['tier'])),
                          annotations=dict(summary='Both configured burn windows exceed their threshold')))
    return dict(groups=[dict(name='payments-slo',rules=rules)])
