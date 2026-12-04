"""Durable local notification receipts and an optional bounded HTTP sink."""
import hashlib
import json
import math
from threading import BoundedSemaphore, Lock
import time
from urllib.parse import urlparse
from urllib.request import Request, build_opener

from adapters import NoRedirect


def deliver(db, event, configuredports=None):
    """Caller commits receipt and outbox acknowledgement in the same transaction."""
    if not isinstance(event, dict) or not isinstance(event.get('idempotency_key'), str) or not event['idempotency_key'].strip():
        raise ValueError('Notification requires a stable event idempotency key.')
    body = json.dumps(event, sort_keys=True, allow_nan=False)
    if len(body.encode()) > 100000:
        raise ValueError('Notification exceeds the payload limit.')
    identity = event['idempotency_key']
    digest = hashlib.sha256(body.encode()).hexdigest()
    db.execute('CREATE TABLE IF NOT EXISTS notification_receipts('
               'key TEXT PRIMARY KEY,digest TEXT NOT NULL,body TEXT NOT NULL)')
    existing = db.execute('SELECT digest,body FROM notification_receipts WHERE key=?', (identity,)).fetchone()
    if existing:
        if existing[0] != digest:
            raise ValueError('Notification identity reused with different arguments.')
        return dict(json.loads(existing[1]), replayed=True)
    sink = (configuredports or {}).get('notification')
    if sink:
        sink.send(dict(event))
    receipt = dict(idempotency_key=identity, delivered_at=time.time(),
                   sink='configured' if sink else 'local', replayed=False)
    db.execute('INSERT INTO notification_receipts VALUES(?,?,?)', (identity, digest, json.dumps(receipt)))
    return receipt


class NotificationHTTP:
    """Reuse one sender so its circuit, bulkhead and call budget cover all deliveries."""
    def __init__(self, endpoint, timeout_seconds=3, max_bytes=65536, max_calls=1000,
                 concurrency=2, breaker_threshold=3, cooldown_seconds=30):
        parsed = urlparse(endpoint)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError('Notification endpoint must be HTTP(S) without credentials.')
        if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in
               (timeout_seconds, max_bytes, max_calls, concurrency, breaker_threshold, cooldown_seconds)):
            raise ValueError('Notification budgets must be positive.')
        self.endpoint, self.timeout, self.max_bytes = endpoint, timeout_seconds, int(max_bytes)
        self.max_calls, self.threshold, self.cooldown = int(max_calls), int(breaker_threshold), cooldown_seconds
        self.calls = self.failures = 0
        self.open_until = 0
        self.lock = Lock()
        self.bulkhead = BoundedSemaphore(int(concurrency))
        self.opener = build_opener(NoRedirect())

    def send(self, event):
        identity = event.get('idempotency_key')
        if not isinstance(identity, str) or not identity.strip() or len(identity) > 200 or '\r' in identity or '\n' in identity:
            raise ValueError('Bounded notification idempotency key required.')
        body = json.dumps(event, allow_nan=False).encode()
        if len(body) > 100000:
            raise ValueError('Notification exceeds the payload limit.')
        if not self.bulkhead.acquire(blocking=False):
            raise OSError('Notification concurrency budget exhausted.')
        try:
            with self.lock:
                if time.monotonic() < self.open_until:
                    raise OSError('Notification circuit open.')
                if self.calls >= self.max_calls:
                    raise OSError('Notification call budget exhausted.')
                self.calls += 1
            try:
                request = Request(self.endpoint, data=body, method='POST',
                                  headers={'Content-Type': 'application/json', 'Idempotency-Key': identity})
                with self.opener.open(request, timeout=self.timeout) as response:
                    if not 200 <= response.status < 300:
                        raise OSError('Notification sink rejected delivery.')
                    deadline, size = time.monotonic() + self.timeout, 0
                    while size <= self.max_bytes:
                        if time.monotonic() > deadline:
                            raise OSError('Notification response deadline exceeded.')
                        chunk = response.read1(min(65536, self.max_bytes + 1 - size))
                        if not chunk:
                            break
                        size += len(chunk)
                    if size > self.max_bytes:
                        raise OSError('Notification response exceeds limit.')
                with self.lock:
                    self.failures = 0
                return dict(accepted=True, idempotency_key=identity)
            except Exception:
                with self.lock:
                    self.failures += 1
                    if self.failures >= self.threshold:
                        self.open_until = time.monotonic() + self.cooldown
                raise
        finally:
            self.bulkhead.release()
