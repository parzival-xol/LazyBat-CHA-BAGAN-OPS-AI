"""Exercise the real HTTP adapter and CLI against a local Prometheus API double."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "starter"))
import yaml
from live_verification import collect
from scenario_a import DEFAULT_CONFIG, load_scenario, run, transition
from telemetry_demo import render


class LiveVerificationTest(unittest.TestCase):
    def setUp(self):
        self.report = run(load_scenario("F", corrected=True), yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.report["report_id"] = 1
        transition(self.report, "approve", "operator", "reviewed")
        transition(self.report, "execute", "operator", "simulate")
        self.report["audit_trail"][-1]["recorded_at"] = (
            datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat()
        self.fault = None
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                params = parse_qs(urlparse(self.path).query)
                query = params["query"][0]
                name = query.split("{")[0].replace("timestamp(", "")
                start = float(params["start"][0])
                labels = dict(report_id="1", service="payments-api", source="gateway-edge")
                if name == "incident_simulated_configuration":
                    entries = [(dict(labels, field=f), float(v)) for f,v in owner.report["proposal"].items()]
                else:
                    entries = [(dict(labels, is_canary="false", mesh_rejected="false", attempt_number="1"), None)]
                result = []
                for attributes, gauge in entries:
                    points = []
                    for i in range(21):
                        at = start+i*15
                        value = gauge if gauge is not None else (i*6 if name == "http_requests_errors_total" else i*10000)
                        if owner.fault == "unhealthy" and name == "http_requests_errors_total":
                            value = i*1000
                        if owner.fault == "reset" and gauge is None:
                            value = (i if i < 10 else i-10)*(6 if name == "http_requests_errors_total" else 10000)
                        if query.startswith("timestamp("):
                            value = at-60 if owner.fault == "stale" else at
                        elif owner.fault == "nan":
                            value = "NaN"
                        if owner.fault == "gap" and i == 10:
                            continue
                        points.append([at, str(value)])
                    result.append(dict(metric=attributes, values=points))
                if owner.fault == "missing":
                    result = []
                body = json.dumps(dict(status="success", data=dict(resultType="matrix", result=result))).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}"
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_live_http_cli_verify_and_close(self):
        with tempfile.TemporaryDirectory() as folder:
            database = str(Path(folder)/"audit.db")
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("CREATE TABLE reports (body TEXT NOT NULL)")
                db.execute("INSERT INTO reports VALUES (?)", (json.dumps(self.report),))
            cmd = [sys.executable, str(ROOT/"starter/scenario_a.py"), "F", "--db", database,
                   "--report-id", "1", "--actor", "operator", "--reason", "reviewed live query"]
            self.fault = "missing"
            failed = subprocess.run(cmd+["--verify", "--prometheus", self.endpoint], capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(json.loads(db.execute("SELECT body FROM reports").fetchone()[0]), self.report)
            self.fault = None
            result = subprocess.run(cmd+["--verify", "--prometheus", self.endpoint], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["state"], "VERIFYING")
            self.assertTrue(report["recovery_verified"])
            self.assertAlmostEqual(report["verification"]["burn_rate"], 0.6)
            observation = report["verification"]["observation"]
            self.assertEqual(observation["mode"], "live-prometheus")
            self.assertEqual(len(observation["telemetry"]["evidence"]), 6)
            closed = subprocess.run(cmd+["--close"], capture_output=True, text=True)
            self.assertEqual(closed.returncode, 0, closed.stderr)
            self.assertEqual(json.loads(closed.stdout)["state"], "RESOLVED")

    def test_missing_stale_gapped_and_nonfinite_data_are_refused(self):
        for fault in ("missing", "stale", "gap", "nan"):
            with self.subTest(fault=fault):
                self.fault = fault
                with self.assertRaises(ValueError):
                    collect(self.report, self.endpoint)

    def test_unhealthy_live_window_blocks_closure(self):
        self.fault = "unhealthy"
        observation = collect(self.report, self.endpoint)
        transition(self.report, "verify", "operator", "check", observation, live=True)
        self.assertEqual(self.report["state"], "PLANNING")
        with self.assertRaises(ValueError):
            transition(self.report, "close", "operator", "close")

    def test_reset_aware_counters_and_exclusions(self):
        self.fault = "reset"
        observation = collect(self.report, self.endpoint)
        self.assertEqual(observation["eligible"], 190000)
        self.assertEqual(observation["errors"], 114)
        self.report["exclusions"][0]["match"] = {"is_canary": False}
        observation = collect(self.report, self.endpoint)
        self.assertEqual(observation["eligible"], 0)
        with self.assertRaises(ValueError):
            transition(self.report, "verify", "operator", "check", observation, live=True)

    def test_too_early_and_file_spoofing_refused(self):
        now = datetime.fromisoformat(self.report["audit_trail"][-1]["recorded_at"])
        with self.assertRaises(ValueError):
            collect(self.report, self.endpoint, now=now)
        observation = collect(self.report, self.endpoint)
        with self.assertRaises(ValueError):
            transition(self.report, "verify", "operator", "check", observation)

    def test_exporter_reads_restored_configuration(self):
        text = render(self.report, 0.0006)
        self.assertIn("http_requests_total{", text)
        self.assertIn('source="gateway-edge"', text)
        self.assertIn('maxConnections"} 200', text)
        self.assertIn('http1MaxPendingRequests"} 1024', text)


if __name__ == "__main__":
    unittest.main()
