import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"starter"))
import yaml
from load_fixture import load_advanced
from scenario_a import DEFAULT_CONFIG
from scenario_m import build, delta, history
from datetime import datetime


class ScenarioMTest(unittest.TestCase):
    def test_cli_replay_holds_second_step_and_blocks_closure(self):
        with tempfile.TemporaryDirectory() as folder:
            cmd = [sys.executable, str(ROOT/"starter/scenario_a.py"), "M",
                   "--db", str(Path(folder)/"m.db")]
            def invoke(*flags, success=True):
                result = subprocess.run(cmd+list(flags), capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                return json.loads(result.stdout) if success else result.stderr
            initial = invoke()
            self.assertIsNone(initial["impact"]["burn_5m"])
            target = ["--report-id", str(initial["report_id"])]
            operator = ["--actor", "team-lead", "--reason", "Reviewed fixture replay"]
            invoke("--verify", "--fixture-history", *target, *operator, success=False)
            invoke("--approve", *target, *operator)
            executed = invoke("--execute", *target, *operator)
            self.assertEqual(set(executed["simulation"]["configuration"].values()), {"200"})
            verified = invoke("--verify", "--fixture-history", *target, *operator)
            self.assertEqual(verified["verification"]["reason"], "Cause removed, symptom persists.")
            self.assertEqual(verified["state"], "AWAITING_VERIFICATION")
            self.assertTrue(verified["verification"]["configuration_verified"])
            self.assertFalse(verified["verification"]["customer_recovered"])
            self.assertEqual(verified["follow_up"]["state"], "AWAITING_APPROVAL")
            self.assertFalse(verified["follow_up"]["executed"])
            counters = verified["verification"]["observation"]["counters"]
            self.assertEqual(counters[-1]["increase"], 0)
            self.assertTrue(all(c["increase"] > 0 for c in counters[:2]))
            invoke("--close", *target, *operator, success=False)
            invoke("--approve", *target, *operator, success=False)
            self.assertEqual(verified, invoke("--execute", *target, *operator))
            self.assertEqual(verified, invoke("--show", *target))

    def test_no_sync_or_trace_means_no_attribution(self):
        config = yaml.safe_load(DEFAULT_CONFIG.read_text())
        data = load_advanced("M")
        data["change_events"] = [e for e in data["change_events"] if e["source"] != "gitops"]
        with self.assertRaises(ValueError):
            build(data, config)
        data = load_advanced("M")
        data["otlp"]["traces"]["resourceSpans"] = []
        with self.assertRaises(ValueError):
            build(data, config)

    def test_identifiers_can_change_and_missing_counters_fail(self):
        data = load_advanced("M")
        cut, revert, sync = history(data)
        cut["sha"] = "renamed-cut"
        revert["sha"] = sync["revision"] = "renamed-revert"
        report = build(data, yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.assertEqual(report["attribution"]["commit"], "renamed-cut")
        series = copy.deepcopy(data["counters"][0])
        series["values"][-3] = None
        with self.assertRaises(ValueError):
            delta(data, series, datetime.fromisoformat("2026-12-03T01:59:00+06:00"),
                  datetime.fromisoformat("2026-12-03T02:04:00+06:00"))


if __name__ == "__main__":
    unittest.main()
