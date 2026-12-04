"""OTLP anti-corruption boundary: normalize attributes once, preserve raw records."""
from copy import deepcopy
from datetime import datetime, timezone


def attributes(items):
    result = {}
    for item in items:
        kind, value = next(iter(item['value'].items()))
        result[item['key']] = int(value) if kind == 'intValue' else float(value) if kind == 'doubleValue' else value
    if 'http.response.status_code' not in result and 'http.status_code' in result:
        result['http.response.status_code'] = result['http.status_code']
    return result


def normalize(data):
    result = deepcopy(data)
    result['spans'], result['logs'] = [], []
    for resource in data['otlp']['traces'].get('resourceSpans', []):
        service = attributes(resource.get('resource', {}).get('attributes', [])).get('service.name')
        for scope in resource.get('scopeSpans', []):
            for raw in scope['spans']:
                result['spans'].append(dict(id=raw['spanId'], trace_id=raw['traceId'],
                    parent_span_id=raw.get('parentSpanId'), service=service, kind=raw['kind'],
                    timestamp=datetime.fromtimestamp(int(raw['startTimeUnixNano'])/1e9, timezone.utc).isoformat(),
                    duration_ms=(int(raw['endTimeUnixNano'])-int(raw['startTimeUnixNano']))/1e6,
                    attributes=attributes(raw.get('attributes', [])), raw=raw))
    for resource in data['otlp']['logs'].get('resourceLogs', []):
        service = attributes(resource.get('resource', {}).get('attributes', [])).get('service.name')
        for scope in resource.get('scopeLogs', []):
            for raw in scope['logRecords']:
                result['logs'].append(dict(id=f"log:{len(result['logs'])}", service=service,
                    trace_id=raw.get('traceId'), message=raw.get('body', {}).get('stringValue', ''),
                    attributes=attributes(raw.get('attributes', [])), raw=raw))
    return result
