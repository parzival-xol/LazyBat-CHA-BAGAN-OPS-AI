"""Collect selected live ports before domain decisions; retain query provenance and gaps."""
from copy import deepcopy
from datetime import datetime,timedelta
import math

from adapters import AdapterError
from core.impact import cohort_rates
from core.slo import increments
from telemetry import normalize

QUERIES=dict(metrics='{__name__=~"http_requests_.*|istio_requests_total|envoy_cluster_.*|istio_request_duration_milliseconds_.*|payments_requests_total"}',
             logs='{service_name=~".+"}',traces='{ resource.service.name =~ ".+" }')


def expression(config,kind):
    settings=config.get('telemetry',{}).get(kind,{})
    return settings.get('query',QUERIES[kind]) if settings.get('adapter')=='live' else '{}'


def count(record):
    if 'value' in record:return record['value']
    values=record.get('values',[])
    if values and isinstance(values[0],(list,tuple)):values=[float(pair[1]) if pair[1] is not None else None for pair in values]
    changes=increments(values)
    return None if not changes or None in changes else sum(changes)


def live_impact(records,config):
    settings=config['services']['payments-api']
    total=errors=0
    selected={name:[] for name in ('http_requests_total','http_requests_errors_total')}
    cohort_totals = []
    canary_errors = {}
    cohort_labels_complete = True
    excluded={r['id']:0 for r in config['exclusions'] if r['enabled']}
    for record in records:
        labels=record.get('labels',{})
        if record.get('name') not in selected or labels.get('service')!='payments-api' or labels.get('source')!='gateway-edge':continue
        value=count(record)
        if value is None:return dict(error_rate=None,burn_5m=None,objective=settings['objective'],reason='Counter gap or insufficient live coverage.')
        if not {'attempt_number', 'is_canary', 'mesh_rejected'} <= labels.keys():
            cohort_labels_complete = False
        elif float(labels['attempt_number']) == 1:
            canary = str(labels['is_canary']).lower() == 'true'
            shed = str(labels['mesh_rejected']).lower() == 'true'
            population = tuple(sorted(labels.items()))
            if record['name'] == 'http_requests_total':
                cohort_totals.append((value, canary, shed, population))
            elif canary:
                canary_errors[population] = canary_errors.get(population, 0) + value
        matched=[]
        for rule in config['exclusions']:
            if not rule['enabled']:continue
            matches=[]
            for key,want in rule['match'].items():
                label=key[:-3] if key.endswith('_gt') else key
                if label not in labels:return dict(error_rate=None,burn_5m=None,objective=settings['objective'],reason='Missing live exclusion label: '+label)
                raw=labels[label]
                matches.append(float(raw)>want if key.endswith('_gt') else str(raw).lower()==str(want).lower())
            if all(matches):matched.append(rule['id'])
        if record['name']=='http_requests_total':
            for name in matched:excluded[name]+=value
        if not matched:selected[record['name']].append(value)
    cohorts = cohort_rates(None, None, None, None)
    if cohort_labels_complete and cohort_totals:
        canary_total = sum(value for value, canary, _, _ in cohort_totals if canary)
        covered = all(population in canary_errors for value, canary, _, population in cohort_totals if canary and value)
        error_count = sum(canary_errors.values()) if covered else None
        if error_count is not None and not 0 <= error_count <= canary_total:
            raise ValueError('Invalid live canary counter populations.')
        cohorts = cohort_rates(sum(v for v, _, _, _ in cohort_totals),
                               sum(v for v, _, shed, _ in cohort_totals if shed), canary_total, error_count)
    if not all(selected.values()):return dict(error_rate=None,burn_5m=None,objective=settings['objective'],reason='Complete labelled gateway counters are unavailable.',**cohorts)
    total=sum(selected['http_requests_total']);errors=sum(selected['http_requests_errors_total'])
    if total<=0 or not math.isfinite(total+errors) or not 0<=errors<=total:raise ValueError('Invalid live gateway counter populations.')
    return dict(eligible=total,errors=errors,objective=settings['objective'],error_rate=errors/total,
                **cohorts,
                burn_5m=(errors/total)/(1-settings['objective']),excluded=excluded,source='live gateway counters',
                paging='Paired long windows require complete stored counter history.')


def collect(data,config,ports):
    result=normalize(data) if 'counters' in data else deepcopy(data)
    provenance={}
    overrides=config.get('observation_window')
    if overrides:result['window']={**result['window'],**overrides}
    start,end=result['window']['start'],result['window']['end']
    for kind in ('metrics','logs','traces','changes'):
        settings=config.get('telemetry',{}).get(kind,{})
        if settings.get('adapter','fixture')!='live':continue
        try:
            if kind=='changes':
                first=(datetime.fromisoformat(end)-timedelta(hours=72)).isoformat()
                records=ports[kind].list_changes(first,end)
                query=dict(records=records,gaps=[],query_link=ports[kind].http.link('/changes',dict(start=first,end=end)))
            else:query=ports[kind].query(expression(config,kind),start,end)
        except (AdapterError,ValueError,OSError) as error:
            query=dict(records=[],gaps=[dict(reason='backend_unavailable',error=str(error))],query_link=None)
        provenance[kind]=dict(query_link=query['query_link'],gaps=query['gaps'],adapter='live')
        records=query['records']
        if kind=='metrics':
            if 'counters' in result:
                first=datetime.fromisoformat(start).timestamp();step=result['window'].get('step_seconds',60)
                points=int((datetime.fromisoformat(end).timestamp()-first)//step)+1
                result['window']['points']=points
                series=[]
                for record in records:
                    samples={int(float(p[0])):float(p[1]) for p in record.get('values',[]) if p[1] is not None}
                    series.append(dict(name=record['name'],labels=record['labels'],type='counter',
                                       values=[samples.get(int(first+i*step)) for i in range(points)]))
                result['counters']=series
            else:
                result['metric_series']=[dict(r,id=r.get('id',f'live-metric:{i}'),value=count(r)) for i,r in enumerate(records) if count(r) is not None]
                result['live_impact']=live_impact(records,config)
                result['requests']=[]
                result['stream_id']='live:'+settings['endpoint']
        elif kind=='logs':
            logs=[dict(r,attributes=r.get('attributes',r.get('labels',{})),**{k:v for k,v in r.get('labels',{}).items() if k not in r}) for r in records]
            if 'counters' not in result:
                for log in logs:
                    for name in ('upstream_cluster','reporter','response_flags','trace_id'):log.setdefault(name,None)
            result['logs' if 'counters' in result else 'log_lines']=logs
        elif kind=='traces':
            spans=[]
            for record in records:
                attrs=record.get('attributes',record.get('labels',{}))
                if 'http.response.status_code' in attrs:attrs['http.response.status_code']=int(attrs['http.response.status_code'])
                span=dict(record,attributes=attrs,kind=record.get('kind'),duration_ms=record.get('duration_ms',0),
                          span_kind='CLIENT' if record.get('kind')==3 else 'SERVER',status_code='ERROR' if attrs.get('http.response.status_code',0)>=500 else 'OK')
                spans.append(span)
            result['spans' if 'counters' in result else 'trace_spans']=spans
        else:
            if 'counters' not in result:
                canonical=[]
                for record in records:
                    change=dict(record)
                    for old,new in [('sha','commit_sha'),('repo','repository'),('previous','previous_value'),('current','current_value'),('at','committed_at')]:
                        if old in change:change.setdefault(new,change[old])
                    if 'object_name' not in change and change.get('path','').startswith('destinationrules/'):
                        change.update(object_name=change['path'].split('/')[-1].removesuffix('.yaml'),object_kind='DestinationRule')
                    if all(k in change for k in ('object_kind','object_name','field','current_value','previous_value','commit_sha','author','message','committed_at')):canonical.append(change)
                    else:provenance[kind]['gaps'].append(dict(reason='incomplete_change_record',record=record))
                records=canonical
            result['change_events' if 'counters' in result else 'config_revisions']=records
    if 'counters' in result:result['normalized']=True
    result['input_sources']=provenance
    return result
