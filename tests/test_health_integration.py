from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'starter'))
from application import Application
from platform_health import record_health_signals
from notifications import deliver, NotificationHTTP


class HealthIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.app = Application(Path(self.folder.name)/'db.sqlite')

    def worker(self, age=0):
        import time
        stamp = datetime.fromtimestamp(time.time()-age, timezone.utc).isoformat()
        with self.app.store.transaction() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', ('worker', json.dumps({'heartbeat': stamp})))

    def observe(self, active, identity):
        return record_health_signals(self.app.store, dict(observation_id=identity,
            observed_at=datetime.now(timezone.utc).isoformat(), source='integration-test',
            evidence=['local injected observation'], injected=True, page_burn=active,
            controller_reverted=active, backend_available=not active, llm_available=not active))

    def test_runtime_alerts_fire_clear_and_repeated_reads_do_not_extend_journal(self):
        # A historical burning report cannot keep a later recovered observation firing.
        with self.app.store.transaction() as db:
            db.execute('INSERT INTO reports(body) VALUES(?)', (json.dumps(dict(slo_evaluation={
                'availability': {'tiers': [{'fires': True}]}})),))
        self.worker(age=90)
        self.observe(True, 'fire')
        fired = self.app.platform_status()
        self.assertTrue(all(a['firing'] for a in fired['alerts'].values()))
        self.assertTrue(fired['deadman']['firing'])
        self.assertIn('backend', fired['unavailable'])
        self.worker()
        self.observe(False, 'clear')
        cleared = self.app.platform_status()
        self.assertTrue(all(a['transition'] == 'cleared' for a in cleared['alerts'].values()))
        self.assertFalse(cleared['deadman']['firing'])
        with self.app.store.transaction() as db:
            count = db.execute("SELECT count(*) FROM events WHERE kind='platform_alerts'").fetchone()[0]
        self.app.platform_status()
        self.app.platform_status()
        with self.app.store.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE kind='platform_alerts'").fetchone()[0], count)
        # A fresh Application process also consumes the shared latest observation.
        other = Application(self.app.store.path)
        self.assertFalse(other.platform_status()['alerts']['controller_reverted']['firing'])

    def test_reader_cannot_refresh_worker_heartbeat(self):
        self.worker(age=90)
        before = self.app.platform_status()
        after = self.app.platform_status()
        self.assertTrue(before['deadman']['firing'])
        self.assertEqual(before['deadman'], after['deadman'])

    def test_old_signal_cannot_overwrite_new_and_provenance_is_required(self):
        self.observe(True, 'current')
        with self.assertRaises(ValueError):
            record_health_signals(self.app.store, dict(page_burn=False))
        payload = self.observe(False, 'later')
        payload['observation_id'] = 'old'
        payload['observed_at'] = '2000-01-01T00:00:00+00:00'
        with self.assertRaises(ValueError):
            record_health_signals(self.app.store, payload)

    def test_durable_notification_receipt_and_conflicting_replay(self):
        event = dict(id=7, idempotency_key='event:7', kind='action_delivered')
        with self.app.store.transaction() as db:
            first = deliver(db, event)
        with self.app.store.transaction() as db:
            second = deliver(db, event)
            self.assertTrue(second['replayed'])
            self.assertEqual(first['idempotency_key'], second['idempotency_key'])
            self.assertEqual(db.execute('SELECT count(*) FROM notification_receipts').fetchone()[0], 1)
            with self.assertRaises(ValueError):
                deliver(db, dict(event, kind='different'))

    def test_notification_failure_does_not_commit_a_delivery_receipt(self):
        event = dict(id=8, idempotency_key='event:8')
        sender = NotificationHTTP('http://localhost:9876/events')
        with patch.object(sender, 'send', side_effect=TimeoutError('unavailable')):
            with self.assertRaises(TimeoutError):
                with self.app.store.transaction() as db:
                    deliver(db, event, {'notification': sender})
        with self.app.store.transaction() as db:
            receipt = deliver(db, event)
            self.assertFalse(receipt['replayed'])
            self.assertEqual(db.execute('SELECT count(*) FROM notification_receipts').fetchone()[0], 1)

    def test_notification_204_is_success_and_timeout_opens_circuit(self):
        sender = NotificationHTTP('http://localhost:9876/events', breaker_threshold=1)
        event = dict(id=7, idempotency_key='event:7')
        with patch.object(sender.opener, 'open') as send:
            response = send.return_value.__enter__.return_value
            response.status = 204
            response.read1.return_value = b''
            sender.send(event)
            self.assertEqual(send.call_args.args[0].get_header('Idempotency-key'), 'event:7')
        with patch.object(sender.opener, 'open', side_effect=TimeoutError('slow')) as send:
            with self.assertRaises(OSError): sender.send(event)
            with self.assertRaises(OSError): sender.send(event)
            self.assertEqual(send.call_count, 1)


if __name__ == '__main__':
    unittest.main()
