"""Bounded in-process platform telemetry with OTLP/HTTP JSON export."""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
import json
import math
import secrets
from threading import RLock
import time
from urllib.request import Request, urlopen

_UNSET = object()


def record_health_signals(store, payload, *, preserve_incident_signals=False):
    """Persist a complete latest observation; callers enforce operator authorization."""
    required = {'observation_id', 'observed_at', 'source', 'evidence', 'page_burn',
                'controller_reverted', 'backend_available', 'llm_available'}
    if not isinstance(payload, dict) or not required <= set(payload) or set(payload) - required - {'injected'}:
        raise ValueError('A complete health observation with provenance is required.')
    for key in ('page_burn', 'controller_reverted', 'backend_available', 'llm_available'):
        if type(payload[key]) is not bool and not (key.endswith('_available') and payload[key] is None):
            raise ValueError('Observed health conditions must be booleans; unobserved availability may be null.')
    if 'injected' in payload and type(payload['injected']) is not bool:
        raise ValueError('Injected evidence must be explicitly boolean.')
    for key in ('observation_id', 'source'):
        if not isinstance(payload[key], str) or not payload[key].strip() or len(payload[key]) > 200:
            raise ValueError('Bounded observation identity and source are required.')
    if not isinstance(payload['evidence'], list) or not 1 <= len(payload['evidence']) <= 30 or any(
            not isinstance(item, str) or not item.strip() or len(item) > 2000 for item in payload['evidence']):
        raise ValueError('Provide bounded observed evidence references.')
    try:
        stamp = datetime.fromisoformat(payload['observed_at'])
        if stamp.utcoffset() is None or stamp.timestamp() > time.time() + 5:
            raise ValueError('Observation time requires a timezone and cannot be in the future.')
    except (TypeError, ValueError) as error:
        raise ValueError('Invalid health observation time.') from error
    body = json.dumps(payload, sort_keys=True)
    with store.transaction() as db:
        key = 'health-observation:' + payload['observation_id']
        duplicate = db.execute('SELECT body FROM settings WHERE key=?', (key,)).fetchone()
        if duplicate:
            if duplicate[0] != body:
                raise ValueError('Health observation ID reused with different evidence.')
            return json.loads(body)
        prior = db.execute("SELECT body FROM settings WHERE key='platform-health-signals'").fetchone()
        if prior and datetime.fromisoformat(json.loads(prior[0])['observed_at']).timestamp() >= stamp.timestamp():
            raise ValueError('Health observation must be newer than the current observation.')
        if preserve_incident_signals and prior:
            latest = json.loads(prior[0])
            payload = dict(payload, page_burn=latest['page_burn'], controller_reverted=latest['controller_reverted'])
            payload['evidence'] = list(payload['evidence']) + ['Retained incident signals from observation ' + latest['observation_id']]
            body = json.dumps(payload, sort_keys=True)
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', ('platform-health-signals', body))
        db.execute('INSERT INTO settings VALUES(?,?)', (key, body))
        db.execute('INSERT INTO events(report_id,kind,at,payload) VALUES(?,?,?,?)',
                   (0, 'platform_health_observed', store.now(), body))
    return json.loads(body)


def evaluate_alerts(signals, previous=None, now=None):
    """Evaluate observed conditions; page_burn already includes the paired SLO windows."""
    previous = previous or {}
    now = time.time() if now is None else now
    definitions = {
        'page_burn': (bool(signals.get('page_burn')), 'Paired burn windows exceed a page tier',
                      'R8 paired long AND short windows', 'No page tier is crossed'),
        'worker_queue': (bool(signals.get('worker_stalled')) or signals.get('queue_age_seconds', 0) > 60,
                         'Worker heartbeat older than 30s or oldest queued action older than 60s',
                         'Heartbeat age 30s; queue age 60s', 'Worker heartbeat fresh and queue age <=60s'),
        'controller_reverted': (bool(signals.get('controller_reverted')),
                                'Controller has reverted a platform action',
                                'Latest reconciliation observation', 'Later reconciliation confirms no reverted action'),
    }
    return {name: dict(firing=firing, condition=condition, window=window,
                       recovery_condition=recovery, observed_at=now,
                       transition=('firing' if firing else 'cleared')
                       if firing != bool(previous.get(name, {}).get('firing')) else 'unchanged',
                       evidence=dict(signals))
            for name, (firing, condition, window, recovery) in definitions.items()}


class PlatformHealth:
    def __init__(self, collector_endpoint=None, service_name='incident-platform'):
        if collector_endpoint and not collector_endpoint.startswith(('http://', 'https://')):
            raise ValueError('Collector endpoint must be HTTP or HTTPS.')
        self.endpoint = collector_endpoint.rstrip('/') if collector_endpoint else None
        self.service_name = service_name
        self.lock = RLock()
        self.parent = ContextVar('platform_span', default=None)
        self.spans, self.logs, self.requests = deque(maxlen=1000), deque(maxlen=1000), deque(maxlen=10000)
        self.request_count = self.error_count = self.dropped = 0
        self.duration_sum = 0
        self.last_heartbeat = None
        self.collector_available = True
        self.alerts = {}

    @contextmanager
    def span(self, name, kind='stage'):
        if kind not in ('stage', 'tool', 'llm'):
            raise ValueError('Unknown span category.')
        parent = self.parent.get()
        trace_id, span_id = (parent[0] if parent else secrets.token_hex(16)), secrets.token_hex(8)
        token = self.parent.set((trace_id, span_id))
        start, failed = time.time_ns(), False
        try:
            yield span_id
        except BaseException:
            failed = True
            raise
        finally:
            end = time.time_ns()
            self.parent.reset(token)
            span = dict(traceId=trace_id, spanId=span_id, name=str(name), kind=1,
                        startTimeUnixNano=str(start), endTimeUnixNano=str(end),
                        attributes=[dict(key='platform.call.kind', value={'stringValue': kind})],
                        status={'code': 2 if failed else 1})
            if parent:
                span['parentSpanId'] = parent[1]
            log = dict(timeUnixNano=str(end), severityNumber=17 if failed else 9,
                       severityText='ERROR' if failed else 'INFO', traceId=trace_id, spanId=span_id,
                       body={'stringValue': f'{kind}:{name}: {"failed" if failed else "completed"}'})
            with self.lock:
                self.dropped += int(len(self.spans) == self.spans.maxlen)
                self.spans.append(span)
                self.logs.append(log)

    def heartbeat(self, now=None):
        with self.lock:
            self.last_heartbeat = time.time() if now is None else now

    def record_request(self, duration_seconds, success=True):
        if not isinstance(duration_seconds, (int, float)) or not math.isfinite(duration_seconds) or duration_seconds < 0:
            raise ValueError('Request duration must be finite and nonnegative.')
        with self.lock:
            self.requests.append((time.time(), duration_seconds, bool(success)))
            self.request_count += 1
            self.error_count += int(not success)
            self.duration_sum += duration_seconds

    def snapshot(self, now=None, worker_heartbeat=None, queue_depth=0, queue_age_seconds=0,
                 action_success=0, action_failure=0, controller_reverted=False, page_burn=False,
                 backend_available=True, llm_available=True, platform_heartbeat=_UNSET):
        now = time.time() if now is None else now
        with self.lock:
            recent = [r for r in self.requests if now - 300 <= r[0] <= now]
            errors = sum(not r[2] for r in recent)
            dependencies = [('backend', backend_available), ('llm', llm_available), ('collector', self.collector_available)]
            unavailable = [name for name, available in dependencies if available is False]
            unknown = [name for name, available in dependencies if available is None]
            signals = dict(page_burn=page_burn,
                           worker_stalled=worker_heartbeat is None or now - worker_heartbeat > 30,
                           queue_age_seconds=queue_age_seconds, controller_reverted=controller_reverted)
            self.alerts = evaluate_alerts(signals, self.alerts, now)
            heartbeat = self.last_heartbeat if platform_heartbeat is _UNSET else platform_heartbeat
            dead = heartbeat is None or now - heartbeat > 30
            return dict(mode='degraded' if unavailable else 'unknown' if unknown else 'normal',
                        unavailable=unavailable, unknown_dependencies=unknown,
                        telemetry_export='configured' if self.endpoint else 'disabled',
                        own_slo=dict(objective=.999, window_seconds=300, requests=len(recent), errors=errors,
                                     error_rate=errors / len(recent) if recent else None,
                                     burn_rate=(errors / len(recent)) / .001 if recent else None,
                                     budget_remaining_requests=.001 * len(recent) - errors,
                                     status=('no_data' if not recent else 'healthy' if errors / len(recent) <= .001 else 'burning'),
                                     request_rate=len(recent) / 300,
                                     mean_latency_seconds=sum(r[1] for r in recent) / len(recent) if recent else None,
                                     measurement='Instrumented API handlers; rolling 300s; arithmetic mean; observed traffic concurrency'),
                        deadman=dict(firing=dead, last_heartbeat=heartbeat, threshold_seconds=30),
                        worker=dict(healthy=not signals['worker_stalled'], heartbeat=worker_heartbeat),
                        queue=dict(depth=queue_depth, oldest_age_seconds=queue_age_seconds),
                        actions=dict(success=action_success, failure=action_failure), alerts=self.alerts,
                        requests_total=self.request_count, errors_total=self.error_count,
                        duration_seconds_sum=self.duration_sum, telemetry_dropped_total=self.dropped)

    def prometheus(self, snapshot=None):
        snapshot = snapshot or self.snapshot()
        samples = dict(platform_requests_total=snapshot['requests_total'],
                       platform_errors_total=snapshot['errors_total'],
                       platform_request_duration_seconds_sum=snapshot['duration_seconds_sum'],
                       platform_request_duration_seconds_count=snapshot['requests_total'],
                       platform_worker_healthy=int(snapshot['worker']['healthy']),
                       platform_queue_depth=snapshot['queue']['depth'],
                       platform_queue_age_seconds=snapshot['queue']['oldest_age_seconds'],
                       platform_action_success_total=snapshot['actions']['success'],
                       platform_action_failure_total=snapshot['actions']['failure'],
                       platform_deadman_firing=int(snapshot['deadman']['firing']),
                       platform_telemetry_dropped_total=self.dropped)
        return ''.join(f'{name} {value}\n' for name, value in samples.items()) + ''.join(
            f'platform_alert_firing{{alert="{name}"}} {int(alert["firing"])}\n'
            for name, alert in snapshot['alerts'].items())

    def flush(self):
        """Explicit bounded exporter: callers schedule it off request handlers."""
        if not self.endpoint:
            return False
        with self.lock:
            spans, logs = list(self.spans), list(self.logs)
            self.spans.clear()
            self.logs.clear()
            metrics = [(name, value) for name, value in (
                ('platform.requests', self.request_count), ('platform.errors', self.error_count),
                ('platform.request.duration.sum', self.duration_sum), ('platform.telemetry.dropped', self.dropped))]
        resource = {'attributes': [dict(key='service.name', value={'stringValue': self.service_name})]}
        now = str(time.time_ns())
        payloads = {
            'traces': {'resourceSpans': [dict(resource=resource, scopeSpans=[{'spans': spans}])]},
            'logs': {'resourceLogs': [dict(resource=resource, scopeLogs=[{'logRecords': logs}])]},
            'metrics': {'resourceMetrics': [dict(resource=resource, scopeMetrics=[{'metrics': [
                dict(name=name, gauge={'dataPoints': [dict(timeUnixNano=now, asDouble=value)]})
                for name, value in metrics]}])]}}
        success = True
        for signal, payload in payloads.items():
            try:
                req = Request(f'{self.endpoint}/v1/{signal}', data=json.dumps(payload).encode(),
                              headers={'Content-Type': 'application/json'}, method='POST')
                with urlopen(req, timeout=.5) as response:
                    if not 200 <= response.status < 300:
                        raise OSError('Collector rejected payload')
            except (OSError, ValueError):
                success = False
                with self.lock:
                    self.dropped += len(spans) if signal == 'traces' else len(logs) if signal == 'logs' else 1
        self.collector_available = success
        return success
