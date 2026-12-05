import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"starter"))
import yaml
from scenario_a import DEFAULT_CONFIG, transition
from scenario_m import build
from load_fixture import load_advanced
from load_shedding import transition as follow, expire


class LoadSheddingTest(unittest.TestCase):
    def setUp(self):
        self.report = build(load_advanced("M"), yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.report["report_id"] = 1
        for action in ("approve", "execute"):
            transition(self.report, action, "operator", "review")
        transition(self.report, "verify", "operator", "review", fixture_history=True)
        self.plan = dict(route="/v1/payments/charge", admit_percent=80, duration_seconds=300)

    def configure(self):
        follow(self.report, "plan", "operator", "set limits", plan=self.plan)
        follow(self.report, "approve", "operator", "review limits")

    def test_cli_execution_repeat_and_undo_are_persisted(self):
        with tempfile.TemporaryDirectory() as folder:
            database = str(Path(folder)/"m.db")
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("CREATE TABLE reports (body TEXT)")
                db.execute("INSERT INTO reports VALUES (?)", (json.dumps(self.report),))
            cmd = [sys.executable, str(ROOT/"starter/scenario_a.py"), "M", "--db", database,
                   "--report-id", "1", "--actor", "operator", "--reason", "review"]
            def invoke(*flags, success=True):
                result = subprocess.run(cmd+list(flags), capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                return json.loads(result.stdout) if success else result.stderr
            invoke("--execute", "--follow-up", success=False)
            invoke("--plan-follow-up", "--route", self.plan["route"], "--admit-percent", "80",
                   "--duration-seconds", "300")
            invoke("--approve", "--follow-up")
            executed = invoke("--execute", "--follow-up")
            self.assertTrue(executed["simulation"]["admission_policy"]["enabled"])
            self.assertEqual(executed["follow_up"]["state"], "EXECUTED")
            self.assertEqual(executed, invoke("--execute", "--follow-up"))
            invoke("--verify", "--fixture-history", success=False)
            undone = invoke("--undo")
            self.assertEqual(undone["simulation"]["admission_policy"], {"enabled": False})
            self.assertEqual(undone["follow_up"]["state"], "UNDONE")
            self.assertEqual(undone["state"], "VERIFYING")
            self.assertFalse(undone["recovery_verified"])
            self.assertEqual(undone["audit_trail"][-1]["actor"], "operator")
            self.assertEqual(undone, invoke("--show"))
            invoke("--close", success=False)

    def test_reject_and_changed_plans_block_execution(self):
        self.configure()
        self.report["follow_up"]["plan"]["admit_percent"] = 50
        with self.assertRaises(ValueError):
            follow(self.report, "execute", "operator", "attempt")
        follow(self.report, "plan", "operator", "edit", plan=self.plan)
        self.assertNotIn("approval", self.report["follow_up"])
        follow(self.report, "reject", "operator", "reject")
        with self.assertRaises(ValueError):
            follow(self.report, "execute", "operator", "attempt")

    def test_expiration_restores_policy_once(self):
        self.configure()
        now = datetime.now(timezone.utc)
        follow(self.report, "execute", "operator", "run", now=now)
        self.assertFalse(expire(self.report, now+timedelta(seconds=299)))
        self.assertTrue(expire(self.report, now+timedelta(seconds=300)))
        self.assertEqual(self.report["simulation"]["admission_policy"], {"enabled": False})
        self.assertEqual(self.report["follow_up"]["state"], "EXPIRED")
        count = len(self.report["audit_trail"])
        self.assertFalse(expire(self.report, now+timedelta(seconds=301)))
        self.assertEqual(len(self.report["audit_trail"]), count)

    def test_invalid_bounds_and_identity(self):
        for patch in ({"admit_percent": 0}, {"admit_percent": 100}, {"duration_seconds": 0},
                      {"duration_seconds": 86401}, {"route": ""}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                follow(copy.deepcopy(self.report), "plan", "operator", "set", plan=dict(self.plan, **patch))
        with self.assertRaises(ValueError):
            follow(self.report, "plan", "", "set", plan=self.plan)

    def test_undo_requires_fresh_verification_before_closure(self):
        self.configure()
        follow(self.report, "execute", "operator", "run")
        observation = dict(mode="simulation", source="gateway-edge", scenario="M", report_id=1,
                           eligible=30000, errors=18,
                           configuration=self.report["proposal"],
                           window=dict(start="2026-12-03T02:04:00+06:00",
                                       end="2026-12-03T02:09:00+06:00"))
        transition(self.report, "verify", "operator", "healthy synthetic observation", observation)
        self.assertEqual(self.report["state"], "VERIFYING")
        self.assertTrue(self.report["recovery_verified"])
        with self.assertRaises(ValueError):
            transition(self.report, "close", "operator", "close while policy active")
        follow(self.report, "undo", "operator", "restore policy")
        with self.assertRaises(ValueError):
            transition(self.report, "close", "operator", "stale verification")
        with self.assertRaises(ValueError):
            transition(self.report, "verify", "operator", "old observation", observation)
        observation["window"] = dict(start="2026-12-03T02:09:00+06:00",
                                     end="2026-12-03T02:14:00+06:00")
        transition(self.report, "verify", "operator", "fresh synthetic observation", observation)
        transition(self.report, "close", "operator", "reviewed")
        self.assertEqual(self.report["state"], "RESOLVED")


if __name__ == "__main__":
    unittest.main()
