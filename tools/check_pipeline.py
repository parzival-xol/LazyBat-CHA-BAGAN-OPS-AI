#!/usr/bin/env python3
"""Bounded real OTLP pipeline proof. Fault modes are opt-in; never stops containers."""
import argparse
from copy import deepcopy
import hashlib
import json
import re
from pathlib import Path
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import uuid


def attribute(key, value):
    return {'key': key, 'value': {'stringValue': str(value)}}


def make_probe(run_id, now_ns=None):
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,96}', run_id): raise ValueError('invalid run_id')
    stamp = time.time_ns() if now_ns is None else now_ns
    trace_id = hashlib.sha256(run_id.encode()).hexdigest()[:32]
    client, server = hashlib.sha256((run_id + 'client').encode()).hexdigest()[:16], hashlib.sha256((run_id + 'server').encode()).hexdigest()[:16]
    resource = {'attributes': [attribute('service.name', 'pipeline-proof'), attribute('pipeline.run_id', run_id)]}
    attrs = [attribute('run_id', run_id)]
    common = {'traceId': trace_id, 'startTimeUnixNano': str(stamp), 'endTimeUnixNano': str(stamp + 1000000),
              'status': {'code': 2}, 'attributes': [{'key': 'http.status_code', 'value': {'intValue': '503'}}]}
    spans = [dict(common, spanId=client, name='probe client', kind=3),
             dict(common, spanId=server, parentSpanId=client, name='probe server', kind=2)]
    return {'run_id': run_id, 'timestamp_ns': stamp, 'trace_id': trace_id, 'acknowledged': [], 'payloads': {
        'traces': {'resourceSpans': [{'resource': resource, 'scopeSpans': [{'scope': {'name': 'pipeline-check'}, 'spans': spans}]}]},
        'logs': {'resourceLogs': [{'resource': resource, 'scopeLogs': [{'scope': {'name': 'pipeline-check'}, 'logRecords': [
            {'timeUnixNano': str(stamp), 'observedTimeUnixNano': str(stamp), 'traceId': trace_id, 'spanId': client,
             'severityNumber': 17, 'severityText': 'ERROR', 'body': {'stringValue': 'pipeline-proof:' + run_id}, 'attributes': attrs}]}]}]},
        'metrics': {'resourceMetrics': [{'resource': resource, 'scopeMetrics': [{'scope': {'name': 'pipeline-check'}, 'metrics': [
            {'name': 'pipeline_probe_requests', 'description': 'Unique pipeline proof counter', 'sum': {'aggregationTemporality': 2, 'isMonotonic': True,
             'dataPoints': [{'attributes': attrs, 'startTimeUnixNano': str(stamp - 1000000000), 'timeUnixNano': str(stamp), 'asInt': '1',
                'exemplars': [{'timeUnixNano': str(stamp), 'asInt': '1', 'traceId': trace_id, 'spanId': client}]}]}}]}]}]}}}


def request(url, body=None, accept='application/json'):
    req = Request(url, data=None if body is None else json.dumps(body).encode(),
                  headers={'Content-Type': 'application/json', 'Accept': accept})
    with urlopen(req, timeout=3) as response:
        raw = response.read(2000001)
    if len(raw) > 2000000: raise ValueError('pipeline response exceeds 2 MB')
    return raw.decode() if accept != 'application/json' else json.loads(raw)


def submit(url, payload):
    response = request(url, payload)
    partial = response.get('partialSuccess', {})
    if any(int(value) > 0 for key, value in partial.items() if key.startswith('rejected')):
        raise ValueError('Collector partially rejected telemetry: ' + json.dumps(partial))
    return response


def span_records(payload):
    result = []
    for resource in payload.get('batches', payload.get('resourceSpans', [])):
        for scope in resource.get('scopeSpans', resource.get('instrumentationLibrarySpans', [])):
            result.extend(scope.get('spans', []))
    return result


def assess(metrics, logs, spans, exemplars):
    gaps = []
    if len(metrics) != 1 or float(metrics[0]['value'][1]) != 1:
        gaps.append('metric_missing_or_duplicate')
    if len(logs) != 1: gaps.append('log_missing_or_duplicate')
    ids = {s['spanId'] for s in spans}
    if len(ids) != 2: gaps.append('trace_incomplete')
    for span in spans:
        if span.get('kind') in (3, 'SPAN_KIND_CLIENT') and not any(
                other.get('parentSpanId') == span['spanId'] for other in spans):
            gaps.append('orphan_client_span')
    if spans and not all(any(a['key'] == 'http.response.status_code' for a in s.get('attributes', [])) for s in spans):
        gaps.append('semconv_normalization_missing')
    if not any(x.get('exemplars') for x in exemplars): gaps.append('exemplar_missing')
    return {'status': 'DEGRADED' if gaps else 'HEALTHY', 'gaps': gaps,
            'signal_counts': {'metrics': len(metrics), 'logs': len(logs), 'spans': len(ids)}}


def save(path, state):
    if path:
        temporary = path.with_suffix(path.suffix + '.tmp')
        temporary.write_text(json.dumps(state, indent=2), encoding='utf-8')
        temporary.replace(path)


def check(args):
    state = json.loads(args.state.read_text(encoding='utf-8')) if args.state and args.state.exists() else make_probe(args.run_id or uuid.uuid4().hex)
    save(args.state, state)
    calls, failures, links = 0, [], {}
    payloads = deepcopy(state['payloads'])
    if args.fault == 'broken-traceparent':
        # Inject the result of failed propagation: server starts a different trace.
        payloads['traces']['resourceSpans'][0]['scopeSpans'][0]['spans'][1]['traceId'] = hashlib.sha256((state['run_id'] + 'broken').encode()).hexdigest()[:32]
    for signal in ('traces', 'logs', 'metrics'):
        if signal in state['acknowledged']: continue
        calls += 1
        try:
            if signal == 'traces' and args.fault == 'split-tail-sampler':
                if not args.endpoint_b: raise ValueError('split fault requires --endpoint-b')
                first, second = deepcopy(payloads[signal]), deepcopy(payloads[signal])
                first['resourceSpans'][0]['scopeSpans'][0]['spans'] = first['resourceSpans'][0]['scopeSpans'][0]['spans'][:1]
                second['resourceSpans'][0]['scopeSpans'][0]['spans'] = second['resourceSpans'][0]['scopeSpans'][0]['spans'][1:]
                # Only the error half is guaranteed retention; the OK half gets 10% sampling.
                first['resourceSpans'][0]['scopeSpans'][0]['spans'][0]['status'] = {'code': 1}
                submit(args.endpoint + '/v1/traces', first)
                calls += 1
                submit(args.endpoint_b + '/v1/traces', second)
            else:
                submit(args.endpoint + '/v1/' + signal, payloads[signal])
            state['acknowledged'].append(signal)
            save(args.state, state)
        except (OSError, ValueError) as error:
            failures.append({'signal': signal, 'error': str(error)})
    result = {'run_id': state['run_id'], 'trace_id': state['trace_id'], 'fault': args.fault,
              'delivery_failures': failures, 'acknowledged': state['acknowledged'], 'status': 'DEGRADED',
              'outbound_calls': calls, 'gaps': ['collector_unavailable'] if failures else []}
    if failures:
        return result
    first, last = state['timestamp_ns'] / 1e9 - 30, time.time() + 5
    query = 'pipeline_probe_requests_total{run_id="' + state['run_id'] + '"}'
    log_query = '{service_name="pipeline-proof"} |= "pipeline-proof:' + state['run_id'] + '"'
    links['metrics'] = args.prometheus + '/api/v1/query?' + urlencode({'query': query})
    links['logs'] = args.loki + '/loki/api/v1/query_range?' + urlencode({'query': log_query, 'start': str(int(first*1e9)), 'end': str(int(last*1e9)), 'limit': 10})
    links['traces'] = args.tempo + '/api/traces/' + state['trace_id']
    links['exemplars'] = args.prometheus + '/api/v1/query_exemplars?' + urlencode({'query': query, 'start': first, 'end': last})
    metrics, logs, spans, exemplars = [], [], [], []
    deadline = time.monotonic() + args.wait_seconds
    while True:
        for key, url in links.items():
            calls += 1
            try:
                payload = request(url)
                result.get('query_errors', {}).pop(key, None)
                if key == 'metrics': metrics = payload['data']['result']
                elif key == 'logs': logs = [value for stream in payload['data']['result'] for value in stream.get('values', [])]
                elif key == 'traces': spans = span_records(payload)
                else: exemplars = payload.get('data', [])
            except (OSError, ValueError, KeyError) as error:
                result.setdefault('query_errors', {})[key] = str(error)
        if metrics and logs and spans or time.monotonic() >= deadline: break
        time.sleep(min(3, max(0, deadline-time.monotonic())))
    result.update(assess(metrics, logs, spans, exemplars))
    result.update(query_links=links, outbound_calls=calls, span_ids=sorted({s['spanId'] for s in spans}),
                  duplicate_effects_observed=(len(logs) > 1 or len(spans) > len({s['spanId'] for s in spans}) or any(float(m['value'][1]) != 1 for m in metrics)))
    calls += 1
    try:
        text = request(args.exporter + '/metrics', accept='application/openmetrics-text; version=1.0.0; charset=utf-8')
        result['exporter_exemplar_present'] = any(state['trace_id'] in line and '# {' in line for line in text.splitlines())
    except (OSError, ValueError) as error:
        result['exporter_error'] = str(error)
    result['outbound_calls'] = calls
    if args.fault == 'broken-traceparent': result['fault_observed'] = 'orphan_client_span' in result['gaps']
    elif args.fault == 'split-tail-sampler': result['fault_observed'] = 'trace_incomplete' in result['gaps']
    elif args.fault == 'dropped-exemplars': result['fault_observed'] = result.get('exporter_exemplar_present', False) and 'exemplar_missing' in result['gaps']
    elif args.fault == 'outage': result['fault_observed'] = False
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', default='http://localhost:4318')
    parser.add_argument('--endpoint-b')
    parser.add_argument('--prometheus', default='http://localhost:9090')
    parser.add_argument('--loki', default='http://localhost:3100')
    parser.add_argument('--tempo', default='http://localhost:3200')
    parser.add_argument('--exporter', default='http://localhost:8889')
    parser.add_argument('--fault', choices=['baseline', 'broken-traceparent', 'split-tail-sampler', 'dropped-exemplars', 'outage'], default='baseline')
    parser.add_argument('--run-id')
    parser.add_argument('--state', type=Path, help='persist signal acknowledgements; reuse to resume after outage')
    parser.add_argument('--wait-seconds', type=float, default=35)
    args = parser.parse_args()
    if not 0 <= args.wait_seconds <= 90: parser.error('wait must be between 0 and 90 seconds')
    result = check(args)
    if args.fault == 'outage' and result.get('delivery_failures'): result['fault_observed'] = True
    print(json.dumps(result, indent=2))
    if result.get('delivery_failures') and args.fault != 'outage': return 1
    if args.fault not in ('baseline', 'outage') and not result.get('fault_observed'): return 1
    if result.get('fault_observed'): return 0
    return 0 if set(result.get('gaps', [])) <= {'exemplar_missing'} and result.get('signal_counts') == {'metrics': 1, 'logs': 1, 'spans': 2} else 1


if __name__ == '__main__': raise SystemExit(main())
