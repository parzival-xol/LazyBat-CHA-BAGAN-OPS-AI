"""Bounded background readiness observations for explicitly configured live ports."""
from datetime import datetime, timezone
import hashlib
import json
from threading import BoundedSemaphore, Lock
import time
from urllib.parse import urlparse
from urllib.error import HTTPError
from urllib.request import Request, build_opener
import uuid

from adapters import NoRedirect
from platform_health import record_health_signals


class ReadinessProbe:
    def __init__(self, endpoint, store):
        parsed = urlparse(endpoint)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment):
            raise ValueError('Readiness endpoint must be HTTP(S) without credentials or query.')
        self.endpoint, self.store = endpoint, store
        self.opener = build_opener(NoRedirect())
        self.lock, self.bulkhead = Lock(), BoundedSemaphore(1)
        self.failures, self.open_until, self.last_available = 0, 0, None

    def check(self):
        result = dict(endpoint=self.endpoint, available=self.last_available)
        if not self.bulkhead.acquire(blocking=False):
            return dict(result, skipped='bulkhead_full')
        try:
            with self.lock:
                if time.monotonic() < self.open_until:
                    return dict(result, skipped='circuit_open')
            # One shared rolling budget caps duplicate watchers in both API instances.
            key = 'dependency-probe-budget:' + hashlib.sha256(self.endpoint.encode()).hexdigest()
            with self.store.transaction() as db:
                row = db.execute('SELECT body FROM settings WHERE key=?', (key,)).fetchone()
                now = time.time()
                calls = [at for at in json.loads(row[0]) if at > now - 60] if row else []
                if len(calls) >= 12:
                    return dict(result, skipped='12_per_minute_budget')
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, json.dumps(calls + [now])))
            try:
                request = Request(self.endpoint, method='GET', headers={'Accept': '*/*'})
                with self.opener.open(request, timeout=.5) as response:
                    status = response.status
                    if not 200 <= status < 300:
                        raise OSError(f'Readiness status {status}')
                    # Readiness is the HTTP status, including empty/text 204 responses.
                with self.lock:
                    self.failures, self.last_available = 0, True
                return dict(result, available=True, status=status, measured=True)
            except Exception as error:
                if isinstance(error, HTTPError):
                    error.close()
                with self.lock:
                    self.failures += 1
                    self.last_available = False
                    if self.failures >= 3:
                        self.open_until = time.monotonic() + 30
                return dict(result, available=False, error=type(error).__name__, measured=True)
        finally:
            self.bulkhead.release()


class DependencyWatcher:
    def __init__(self, config, store):
        self.store = store
        self.probes, self.groups = {}, {'backend_available': [], 'llm_available': []}
        telemetry = config.get('telemetry', {})
        paths = {'metrics': '/-/ready', 'logs': '/ready', 'traces': '/ready', 'changes': '/healthz'}
        for kind, path in paths.items():
            options = telemetry.get(kind, {})
            if options.get('adapter', 'fixture') == 'live':
                self._add('backend_available', options['endpoint'].rstrip('/') + path)
        reasoning = config.get('reasoning', {})
        if reasoning.get('adapter', 'rules') == 'llm':
            self._add('llm_available', reasoning['llm']['endpoint'].rstrip('/') + '/api/tags')

    def _add(self, group, endpoint):
        if endpoint not in self.probes:
            self.probes[endpoint] = ReadinessProbe(endpoint, self.store)
        if endpoint not in self.groups[group]:
            self.groups[group].append(endpoint)

    def observe(self):
        checks = {endpoint: probe.check() for endpoint, probe in self.probes.items()}
        with self.store.transaction() as db:
            row = db.execute("SELECT body FROM settings WHERE key='platform-health-signals'").fetchone()
            previous = json.loads(row[0]) if row else {}
        evidence = [json.dumps(check, sort_keys=True) for check in checks.values()]
        availability = {}
        for name, endpoints in self.groups.items():
            states = [checks[endpoint]['available'] if checks[endpoint]['available'] is not None
                      else previous.get(name) for endpoint in endpoints]
            availability[name] = (False if False in states else None if None in states else True) if states else previous.get(name)
            if not states:
                evidence.append(name + ': no configured live dependency; retained previous observation or unknown')
        if not previous:
            evidence.append('No prior incident signal observation: page burn and controller reversion are not evaluated by this watcher')
        observation = dict(observation_id='dependency:' + uuid.uuid4().hex,
            observed_at=datetime.now(timezone.utc).isoformat(), source='dependency-readiness-http', injected=False,
            page_burn=previous.get('page_burn', False), controller_reverted=previous.get('controller_reverted', False),
            evidence=evidence, **availability)
        # The store merges incident conditions atomically, so a concurrent operator or
        # evaluator observation cannot be cleared by an in-flight dependency probe.
        return record_health_signals(self.store, observation, preserve_incident_signals=True)
