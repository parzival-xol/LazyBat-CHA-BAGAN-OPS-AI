from datetime import datetime, timedelta, timezone
import json
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'starter'))
from core.budget import calculate
from budgets import BudgetLedger

@contextmanager
def database(path):
    db = sqlite3.connect(path)
    try:
        with db: yield db
    finally: db.close()

BASE = datetime(2026, 12, 1, tzinfo=timezone.utc)

def config(objective=.9, days=1, services=('api',)):
    return {'services': {s: {'objective': objective, 'window_days': days} for s in services}, 'exclusions': []}

def data(start=0, minutes=2, failed=True, stream='live:test'):
    return {'stream_id': stream, 'window': {'start': (BASE + timedelta(minutes=start)).isoformat(), 'end': (BASE + timedelta(minutes=start + minutes)).isoformat()},
            'requests': [{'timestamp': (BASE + timedelta(minutes=m)).isoformat(), 'service': 'api', 'outcome': 'error' if failed else 'success', 'attempt_number': 1}
                         for m in range(start, start + minutes)]}

class BudgetTest(unittest.TestCase):
    def test_complete_window_and_changed_objective(self):
        rows = [{'timestamp': (BASE + timedelta(minutes=i)).isoformat(), 'eligible': 100, 'errors': 1, 'coverage_seconds': 60} for i in range(1440)]
        result = calculate(rows, objective=.99, window_days=1, asof=BASE + timedelta(days=1))
        self.assertTrue(result['complete_window'])
        self.assertEqual(result['missing_coverage_seconds'], 0)
        self.assertAlmostEqual(result['remaining'], 0)
        changed = calculate(rows, objective=.98, window_days=1, asof=BASE + timedelta(days=1))
        self.assertAlmostEqual(changed['remaining'], 1440)
        partial = calculate(rows, objective=.99, window_days=30, asof=BASE + timedelta(days=1))
        self.assertFalse(partial['complete_window'])
        self.assertEqual(partial['missing_coverage_seconds'], 29 * 86400)

    def test_restart_overlap_replacement_and_service_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'budget.db')
            with database(path) as db:
                BudgetLedger.ingest(db, 1, data(), config())
                BudgetLedger.ingest(db, 2, data(start=1), config())
            with database(path) as db:
                result = BudgetLedger.evaluate(db, 2, config())
                self.assertEqual(result['services']['api']['observed_eligible'], 3)
                BudgetLedger.ingest(db, 3, data(start=1, failed=False), config())
                result = BudgetLedger.evaluate(db, 3, config())
                self.assertEqual(result['services']['api']['observed_errors'], 1)
                self.assertEqual(result['services']['api']['observed_eligible'], 3)
                BudgetLedger.ingest(db, 4, data(stream='fixture:other'), config())
                self.assertEqual(BudgetLedger.evaluate(db, 4, config())['services']['api']['observed_eligible'], 2)

    def test_rule_window_and_second_service_recompute_from_raw(self):
        original = data()
        original['requests'][0]['attempt_number'] = 2
        original['requests'].append({'timestamp': BASE.isoformat(), 'service': 'worker', 'outcome': 'success', 'attempt_number': 1})
        cfg = config(services=('api', 'worker'))
        with database(':memory:') as db:
            BudgetLedger.ingest(db, 1, original, cfg)
            changed = config(.8, 2, ('api', 'worker'))
            changed['exclusions'] = [{'id': 'retry', 'enabled': True, 'match': {'attempt_number_gt': 1}}]
            result = BudgetLedger.evaluate(db, 1, changed)
            self.assertEqual(result['services']['api']['observed_eligible'], 1)
            self.assertEqual(result['services']['worker']['observed_eligible'], 1)
            self.assertEqual(result['services']['api']['window_days'], 2)
            self.assertAlmostEqual(result['services']['api']['permitted'], .2)

    def test_ledger_complete_trailing_day_and_expiry(self):
        cfg = config(.9, 1)
        payload = data(minutes=2880, failed=False)
        with database(':memory:') as db:
            BudgetLedger.ingest(db, 1, payload, cfg)
            BudgetLedger.ingest(db, 2, payload, cfg)
            latest = BudgetLedger.evaluate(db, 2, cfg)['services']['api']
            self.assertTrue(latest['complete_window'])
            self.assertEqual(latest['observed_eligible'], 1440)
            historical = BudgetLedger.evaluate(db, 1, cfg, asof=BASE + timedelta(days=1))['services']['api']
            self.assertTrue(historical['complete_window'])
            self.assertEqual(historical['observed_eligible'], 1440)
            shifted = BudgetLedger.evaluate(db, 2, cfg, asof=BASE + timedelta(days=2, minutes=1))['services']['api']
            self.assertEqual(shifted['observed_eligible'], 1439)
            self.assertEqual(shifted['missing_coverage_seconds'], 60)

    def test_ledger_obeys_callers_transaction(self):
        with database(':memory:') as db:
            BudgetLedger.schema(db)
            db.execute('BEGIN')
            BudgetLedger.ingest(db, 1, data(), config())
            db.rollback()
            self.assertEqual(db.execute('SELECT count(*) FROM budget_minutes').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM budget_reports').fetchone()[0], 0)

    def test_timeslices_uses_minute_budget_units(self):
        rows = [{'timestamp': BASE + timedelta(minutes=i), 'eligible': 10, 'errors': failed} for i, failed in enumerate((1, 2))]
        result = calculate(rows, objective=.9, window_days=2/1440, asof=BASE + timedelta(minutes=2), method='timeslices')
        self.assertTrue(result['complete_window'])
        self.assertEqual(result['consumed'], 1)
        self.assertAlmostEqual(result['permitted'], .2)
        self.assertEqual(result['observed_errors'], 3)

    def test_invalid_counts_and_missing_history(self):
        with self.assertRaises(ValueError):
            calculate([{'timestamp': BASE, 'eligible': 1, 'errors': 2}], objective=.9, window_days=1, asof=BASE + timedelta(days=1))
        empty = calculate([], objective=.9, window_days=1, asof=BASE)
        self.assertTrue(empty['no_data'])
        self.assertFalse(empty['complete_window'])
        self.assertIsNone(empty['error_rate'])
        with self.assertRaises(ValueError): calculate([], objective=1, window_days=1, asof=BASE)

    def test_advanced_requires_explicit_counter_selector_and_missing_services(self):
        payload = {'scenario': 'renamed', 'window': {'start': BASE.isoformat(), 'end': (BASE + timedelta(minutes=2)).isoformat(), 'step_seconds': 60},
                   'context': {'services': [{'id': 'other', 'edge_path': True}]},
                   'counters': [{'name': 'requests', 'labels': {'service': 'api', 'response_code': '503'}, 'values': [10, 12, None]}]}
        with database(':memory:') as db:
            BudgetLedger.ingest(db, 1, payload, config())
            report = BudgetLedger.evaluate(db, 1, config())
            self.assertTrue(report['gaps'])
            self.assertIn('other', [s['service'] for s in report['unknown_services']])
            cfg = config()
            cfg['services']['api']['budget_counter_selector'] = {'name': 'requests', 'labels': {'service': 'api'}}
            BudgetLedger.ingest(db, 2, payload, cfg)
            report = BudgetLedger.evaluate(db, 2, cfg)
            self.assertEqual(report['services']['api']['observed_errors'], 2)
            self.assertFalse(report['services']['api']['complete_edge'])
            self.assertFalse(report['services']['api']['complete_window'])

if __name__ == '__main__': unittest.main()
