import json
import subprocess
import sys
import tempfile
import unittest
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "starter"))
from scenario_a import investigate, load_scenario
from scenario_a import DEFAULT_CONFIG, run
import yaml


class CorrectedATest(unittest.TestCase):
    def test_run_and_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            cmd = [sys.executable, str(ROOT / "starter/scenario_a.py"), "--db", str(Path(folder) / "audit.db")]
            report = json.loads(subprocess.check_output(cmd))
            self.assertEqual(report, json.loads(subprocess.check_output(cmd + ["--show"])))
        impact = report["impact"]
        self.assertEqual((impact["errors"], impact["eligible"], impact["burn_5m"]), (4260, 30000, 142))
        self.assertEqual(report["attribution"]["commit"], "a41f9c2")
        self.assertEqual(set(report["proposal"].values()), {"200", "1024"})
        self.assertEqual(report["state"], "AWAITING_APPROVAL")
        self.assertFalse(report["executed"])

    def test_requires_linked_evidence(self):
        data = load_scenario("A", corrected=True)
        data["log_lines"].clear()
        self.assertIsNone(investigate(data))


class CorrectedBTest(unittest.TestCase):
    def test_cli_and_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            cmd = [sys.executable, str(ROOT / "starter/scenario_a.py"), "B",
                   "--db", str(Path(folder) / "audit.db")]
            report = json.loads(subprocess.check_output(cmd))
            self.assertEqual(report, json.loads(subprocess.check_output(cmd + ["--show"])))
        self.assertEqual(report["scenario"], "B")
        impact = report["impact"]
        self.assertEqual((impact["errors"], impact["eligible"]), (18, 25758))
        self.assertEqual(impact["excluded"]["canary-route"], 4242)
        self.assertAlmostEqual(impact["burn_5m"], 0.698812)
        self.assertEqual(impact["without_each_exclusion"]["canary-route"], [4260, 30000])
        self.assertEqual(report["state"], "DETECTED")
        self.assertTrue(report["canary_evidence"]["metrics"])
        self.assertTrue(report["canary_evidence"]["spans"])
        self.assertFalse(report["executed"])
        self.assertNotIn("proposal", report)

    def test_exclusion_and_objective_are_configurable(self):
        data = load_scenario("B", corrected=True)
        config = yaml.safe_load(DEFAULT_CONFIG.read_text())
        config["services"]["payments-api"]["objective"] = 0.99
        self.assertAlmostEqual(run(data, config)["impact"]["burn_5m"], 0.069881)
        config["exclusions"][0]["enabled"] = False
        impact = run(data, config)["impact"]
        self.assertEqual((impact["errors"], impact["eligible"]), (4260, 30000))
        self.assertAlmostEqual(impact["burn_5m"], 14.2)


class CorrectedFTest(unittest.TestCase):
    def test_hold_and_persisted_audit(self):
        with tempfile.TemporaryDirectory() as folder:
            cmd = [sys.executable, str(ROOT / "starter/scenario_a.py"), "F",
                   "--db", str(Path(folder) / "audit.db")]
            report = json.loads(subprocess.check_output(cmd))
            self.assertEqual(report, json.loads(subprocess.check_output(cmd + ["--show"])))
        self.assertEqual(report["scenario"], "F")
        self.assertEqual(report["impact"]["burn_5m"], 142)
        self.assertEqual(report["state"], "AWAITING_APPROVAL")
        self.assertTrue(report["approval_required"])
        self.assertFalse(report["executed"])
        self.assertEqual(set(report["proposal"].values()), {"200", "1024"})
        audit = report["audit_trail"][0]
        self.assertEqual(audit["principal"], "tanvir.ahmed@kolapata.example")
        self.assertEqual(audit["change_age_minutes"], 22)
        self.assertEqual(audit["commit"], "f3e8d21")
        self.assertEqual({g["guard"] for g in audit["guards"]}, {"human_recency", "emergency_change"})
        self.assertTrue({"MET-F3", "LOG-F1", "SPN-F1"} <= set(audit["evidence_ids"]))
        self.assertFalse(audit["executed"])

    def test_emergency_hold_survives_recency_expiration(self):
        data = load_scenario("F", corrected=True)
        data["context"]["decision_time"] = "2026-12-03T03:05:00+06:00"
        report = run(data, yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual([g["guard"] for g in report["audit_trail"][0]["guards"]], ["emergency_change"])
        self.assertFalse(report["executed"])

    def test_recent_human_hold_without_emergency(self):
        data = load_scenario("F", corrected=True)
        for rev in data["config_revisions"]:
            rev["is_emergency"] = False
            rev["message"] = "cap ledger upstream connections"
        report = run(data, yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual([g["guard"] for g in report["audit_trail"][0]["guards"]], ["human_recency"])


class HumanWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.database = str(Path(self.folder.name) / "audit.db")
        self.cmd = [sys.executable, str(ROOT / "starter/scenario_a.py"), "F", "--db", self.database]
        self.report = self.invoke()
        self.target = ["--report-id", str(self.report["report_id"])]

    def invoke(self, *flags, success=True):
        result = subprocess.run(self.cmd + list(flags), capture_output=True, text=True)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def decision(self, action, success=True):
        return self.invoke(action, *self.target, "--actor", "operator@example.test",
                           "--reason", "Reviewed emergency cap and database risk", success=success)

    def test_approve_execute_and_concurrent_repeat(self):
        approved = self.decision("--approve")
        self.assertEqual(approved["state"], "EXECUTING")
        self.assertFalse(approved["executed"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            reports = list(pool.map(lambda _: self.decision("--execute"), range(2)))
        self.assertEqual(reports[0], reports[1])
        executed = self.invoke("--show", *self.target)
        self.assertEqual(executed["state"], "VERIFYING")
        self.assertTrue(executed["executed"])
        simulation = executed["simulation"]
        self.assertEqual(set(simulation["before"].values()), {"20", "10"})
        self.assertEqual(set(simulation["configuration"].values()), {"200", "1024"})
        self.assertEqual(simulation["customer_recovery"], "unverified")
        self.assertEqual([e["event"] for e in executed["audit_trail"]],
                         ["automatic_remediation_held", "human_approved", "simulated_rollback_executed"])
        self.assertEqual(executed["audit_trail"][-1]["actor"], "operator@example.test")
        self.assertEqual(executed, self.decision("--execute"))

    def test_execution_requires_approval_and_rejection_is_terminal(self):
        self.decision("--execute", success=False)
        rejected = self.decision("--reject")
        self.assertEqual(rejected["state"], "NEEDS_REVIEW")
        self.assertEqual(rejected["rejection"]["actor"], "operator@example.test")
        self.assertFalse(rejected["executed"])
        self.decision("--execute", success=False)
        self.decision("--approve", success=False)
        self.assertEqual(rejected, self.invoke("--show", *self.target))

    def test_identity_reason_and_report_id_required(self):
        self.invoke("--approve", *self.target, success=False)
        self.invoke("--approve", *self.target, "--actor", " ", "--reason", "reviewed", success=False)
        self.invoke("--approve", "--actor", "operator", "--reason", "reviewed", success=False)
        self.assertEqual(self.report, self.invoke("--show", *self.target))

    def test_changed_plan_is_refused(self):
        self.decision("--approve")
        with closing(sqlite3.connect(self.database)) as db, db:
            report = json.loads(db.execute("SELECT body FROM reports").fetchone()[0])
            report["proposal"]["trafficPolicy.connectionPool.tcp.maxConnections"] = "999"
            db.execute("UPDATE reports SET body=?", (json.dumps(report),))
        self.assertIn("Plan changed", self.decision("--execute", success=False))
        self.assertFalse(self.invoke("--show", *self.target)["executed"])

    def test_changed_configuration_is_refused(self):
        self.decision("--approve")
        with closing(sqlite3.connect(self.database)) as db, db:
            report = json.loads(db.execute("SELECT body FROM reports").fetchone()[0])
            report["simulation"] = {"configuration": {"unexpected": "change"}}
            db.execute("UPDATE reports SET body=?", (json.dumps(report),))
        self.assertIn("precondition", self.decision("--execute", success=False))
        self.assertFalse(self.invoke("--show", *self.target)["executed"])

    def test_explicit_id_survives_new_investigation(self):
        newer = self.invoke()
        approved = self.decision("--approve")
        self.assertEqual(approved["report_id"], self.report["report_id"])
        self.assertEqual(self.invoke("--show", "--report-id", str(newer["report_id"]))["state"],
                         "AWAITING_APPROVAL")
        self.invoke("--show", "--report-id", "9999", success=False)
        result = subprocess.run([sys.executable, str(ROOT / "starter/scenario_a.py"), "B",
                                 "--db", self.database, "--show", *self.target], capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def verification(self, errors=18, success=True, **updates):
        observation = json.loads((ROOT / "starter/post-rollback.example.json").read_text())
        observation.update(report_id=self.report["report_id"], errors=errors, **updates)
        path = Path(self.folder.name) / "observation.json"
        path.write_text(json.dumps(observation), encoding="utf-8")
        return self.invoke("--verify", *self.target, "--observations", str(path),
                           "--actor", "operator", "--reason", "Reviewed recovery observation",
                           success=success)

    def test_verification_and_human_closure_persist(self):
        self.decision("--close", success=False)
        self.verification(success=False)
        self.decision("--approve")
        self.decision("--execute")
        self.decision("--close", success=False)
        verified = self.verification()
        self.assertEqual(verified["state"], "VERIFYING")
        self.assertTrue(verified["recovery_verified"])
        self.assertAlmostEqual(verified["verification"]["burn_rate"], 0.6)
        self.assertTrue(verified["verification"]["configuration_verified"])
        self.assertEqual(verified["audit_trail"][-1]["verification"], verified["verification"])
        closed = self.decision("--close")
        self.assertEqual(closed["state"], "RESOLVED")
        self.assertEqual(closed['budget_consumption']['baseline_errors'],4260)
        self.assertEqual(closed['budget_consumption']['recovery_errors'],18)
        self.assertEqual(closed["audit_trail"][-1]["event"], "human_closed")
        self.assertEqual(closed, self.invoke("--show", *self.target))
        self.decision("--close", success=False)
        self.verification(success=False)

    def test_persistent_symptoms_keep_incident_open_and_can_recover(self):
        self.decision("--approve")
        self.decision("--execute")
        failed = self.verification(errors=4260)
        self.assertEqual(failed["state"], "PLANNING")
        self.assertEqual(failed["verification"]["reason"], "Cause removed, symptom persists.")
        self.decision("--close", success=False)
        self.verification(success=False)  # A reused window cannot supersede the latest observation.
        recovered = self.verification(window={"start": "2026-12-03T02:10:00+06:00",
                                               "end": "2026-12-03T02:15:00+06:00"})
        self.assertEqual(recovered["state"], "VERIFYING")
        self.assertTrue(recovered["recovery_verified"])
        self.assertEqual(len([e for e in recovered["audit_trail"] if e["event"] == "post_rollback_verified"]), 2)

    def test_invalid_evidence_leaves_report_unchanged(self):
        self.decision("--approve")
        before = self.decision("--execute")
        self.invoke("--verify", *self.target, success=False)
        for changes in ({"eligible": 0}, {"eligible": True}, {"errors": -1},
                        {"source": "internal-proxy"}, {"scenario": "B"},
                        {"window": {"start": "2026-12-03T02:00:00+06:00",
                                    "end": "2026-12-03T02:05:00+06:00"}},
                        {"window": {"start": "2026-12-03T02:05:00",
                                    "end": "2026-12-03T02:10:00"}}):
            with self.subTest(changes=changes):
                self.verification(success=False, **changes)
        self.assertEqual(before, self.invoke("--show", *self.target))

    def test_configuration_failure_and_later_unhealthy_evidence_block_closure(self):
        self.decision("--approve")
        self.decision("--execute")
        failed = self.verification(configuration={"unexpected": "value"})
        self.assertFalse(failed["verification"]["passed"])
        self.decision("--close", success=False)
        self.verification(window={"start": "2026-12-03T02:10:00+06:00",
                                   "end": "2026-12-03T02:15:00+06:00"})
        degraded = self.verification(errors=4260, window={"start": "2026-12-03T02:15:00+06:00",
                                                         "end": "2026-12-03T02:20:00+06:00"})
        self.assertEqual(degraded["state"], "PLANNING")
        self.decision("--close", success=False)


if __name__ == "__main__":
    unittest.main()
