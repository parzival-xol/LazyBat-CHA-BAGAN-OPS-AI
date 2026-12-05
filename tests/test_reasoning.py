import copy
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"starter"))
import yaml
from scenario_a import DEFAULT_CONFIG, load_scenario, run, transition
from reasoning import analyze, context, output_schema, rules, validate
from scenario_m import build
from load_fixture import load_advanced
from load_shedding import transition as follow


class ReasoningTest(unittest.TestCase):
    def setUp(self):
        self.report = run(load_scenario("F", corrected=True), yaml.safe_load(DEFAULT_CONFIG.read_text()))
        self.report["report_id"] = 1
        self.config = yaml.safe_load((ROOT/"starter/config/agent.example.yaml").read_text())

    def model_config(self):
        config = copy.deepcopy(self.config)
        config["reasoning"]["adapter"] = "llm"
        config["reasoning"]["llm"]["model"] = "test-model"
        return config

    def test_model_schema_requires_three_distinct_actions(self):
        options = output_schema(context(self.report))['properties']['options']
        self.assertEqual([item['properties']['action']['const'] for item in options['prefixItems']],
                         ['rollback', 'load_shedding', 'manual_review'])
        self.assertEqual((options['minItems'], options['maxItems']), (3, 3))

    def test_rules_cli_persists_comparison_without_approval(self):
        with tempfile.TemporaryDirectory() as folder:
            database = str(Path(folder)/"report.db")
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("CREATE TABLE reports (body TEXT NOT NULL)")
                db.execute("INSERT INTO reports VALUES (?)", (json.dumps(self.report),))
            cmd = [sys.executable, str(ROOT/"starter/scenario_a.py"), "F", "--db", database,
                   "--report-id", "1"]
            result = subprocess.run(cmd+["--analyze", "--actor", "operator", "--reason", "compare"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            saved = json.loads(subprocess.check_output(cmd+["--show"]))
            self.assertEqual(saved, report)
            self.assertEqual(report["state"], "AWAITING_APPROVAL")
            self.assertFalse(report["executed"])
            self.assertNotIn("approval", report)
            self.assertEqual(report["reasoning"]["comparison"]["recommendation"], "manual_review")
            self.assertEqual(report["reasoning"]["adapter"], "rules")
            review = next(option for option in report["reasoning"]["comparison"]["options"]
                          if option["action"] == "manual_review")
            for ref in ("approval_hold:0", "approval_hold:1"):
                self.assertIn(ref, review["evidence_ids"])
                self.assertTrue(saved["reasoning"]["input"]["evidence"][ref]["active"])

    def test_model_request_and_valid_response(self):
        output = rules(context(self.report))
        body = dict(done=True, message=dict(content=json.dumps(output)), eval_count=12, prompt_eval_count=30)
        with patch("reasoning.urlopen", return_value=io.BytesIO(json.dumps(body).encode())) as transport:
            analyze(self.report, self.model_config(), "operator", "compare")
            request = transport.call_args.args[0]
            payload = json.loads(request.data)
            self.assertEqual(payload["model"], "test-model")
            self.assertFalse(payload["stream"])
            self.assertEqual(payload['format']['properties']['recommendation']['enum'],['rollback','manual_review'])
        for option in payload['format']['properties']['options']['prefixItems']:
            self.assertNotIn('invented', option['properties']['evidence_ids']['items']['enum'])
            self.assertEqual(request.full_url, "http://localhost:11434/api/chat")
        self.assertEqual(self.report["reasoning"]["status"], "COMPLETE")
        self.assertEqual(self.report["reasoning"]["tokens"]["output"], 12)
        self.assertFalse(self.report["executed"])

    def test_invented_evidence_and_forbidden_action_are_rejected(self):
        for fault in ("evidence", "action", "fields", "malformed"):
            report = copy.deepcopy(self.report)
            output = rules(context(report))
            if fault == "evidence":
                output["options"][0]["evidence_ids"] = ["invented"]
            elif fault == "action":
                output["recommendation"] = "delete_database"
            elif fault == "fields":
                output["execute"] = True
            content = "invalid JSON" if fault == "malformed" else json.dumps(output)
            body = dict(done=True, message=dict(content=content))
            with self.subTest(fault=fault), patch("reasoning.urlopen",
                    return_value=io.BytesIO(json.dumps(body).encode())):
                analyze(report, self.model_config(), "operator", "compare")
            self.assertEqual(report["reasoning"]["status"], "NEEDS_REVIEW")
            self.assertEqual(report["reasoning"]["fallback"], "rules")
            self.assertEqual(report["state"], "AWAITING_APPROVAL")
            self.assertFalse(report["executed"])

    def test_outage_preserves_observations_and_records_review(self):
        original = copy.deepcopy(self.report["attribution"])
        with patch("reasoning.urlopen", side_effect=OSError("model unavailable")):
            analyze(self.report, self.model_config(), "operator", "compare")
        self.assertEqual(self.report["attribution"], original)
        self.assertEqual(self.report["reasoning"]["status"], "NEEDS_REVIEW")
        self.assertEqual(self.report["reasoning"]["model_calls"], 1)
        failed_record = copy.deepcopy(self.report["audit_trail"][-1]["analysis"])
        analyze(self.report, self.config, "operator", "review fallback")
        self.assertEqual(self.report["audit_trail"][-2]["analysis"], failed_record)

    def test_closed_incident_only_recommends_review(self):
        self.report["state"] = "RESOLVED"
        output = rules(context(self.report))
        self.assertEqual(output["recommendation"], "manual_review")
        analyze(self.report, self.config, "operator", "retrospective")
        self.assertEqual(self.report["state"], "RESOLVED")

    def test_f_cites_both_holds_and_describes_unexecuted_rollback(self):
        data = context(self.report)
        output = validate(rules(data), data)
        options = {option["action"]: option for option in output["options"]}
        hold_refs = {"approval_hold:0", "approval_hold:1"}
        for action in ("rollback", "manual_review"):
            self.assertTrue(hold_refs <= set(options[action]["evidence_ids"]))
            self.assertIn("22 minutes", options[action]["rationale"])
            self.assertIn("Emergency", options[action]["rationale"])
        self.assertIn("tanvir.ahmed", options["manual_review"]["rationale"])
        self.assertIn("from 20 to 200", options["rollback"]["rationale"])
        self.assertIn("from 10 to 1024", options["rollback"]["rationale"])
        self.assertNotIn("already executed", options["rollback"]["rationale"])
        self.assertIn("No post-rollback", options["load_shedding"]["rationale"])
        self.assertEqual(data["evidence"]["approval_hold:0"]["principal"], "tanvir.ahmed@kolapata.example")
        self.assertEqual(data["evidence"]["approval_hold:0"]["change_age_minutes"], 22)

    def test_approval_releases_historical_holds(self):
        transition(self.report, "approve", "operator", "reviewed")
        data = context(self.report)
        self.assertEqual(data["approval_holds"], [])
        self.assertFalse(data["evidence"]["approval_hold:0"]["active"])
        output = validate(rules(data), data)
        self.assertEqual(output["recommendation"], "rollback")
        self.assertIn("operator approval", output["options"][0]["rationale"])

    def test_missing_hold_citations_are_rejected(self):
        data = context(self.report)
        output = rules(data)
        output["options"][2]["evidence_ids"] = ["lifecycle"]
        with self.assertRaisesRegex(ValueError, "active approval holds"):
            validate(output, data)

    def test_m_explains_persistent_symptoms_and_rejected_followup(self):
        report = build(load_advanced("M"), yaml.safe_load(DEFAULT_CONFIG.read_text()))
        report["report_id"] = 1
        transition(report, "approve", "operator", "reviewed")
        transition(report, "execute", "operator", "replay")
        transition(report, "verify", "operator", "post-sync review", fixture_history=True)
        data = context(report)
        output = validate(rules(data), data)
        self.assertEqual(output["recommendation"], "load_shedding")
        self.assertIn("already executed", output["options"][0]["rationale"])
        self.assertIn("Cause removed, symptom persists.", output["options"][1]["rationale"])
        self.assertIn("ledger-service", output["options"][1]["rationale"])
        self.assertIn("verification:latest", output["options"][1]["evidence_ids"])
        follow(report, "plan", "operator", "set policy",
               plan=dict(route="/charge", admit_percent=80, duration_seconds=300))
        follow(report, "reject", "operator", "unsafe scope")
        rejected = validate(rules(context(report)), context(report))
        self.assertEqual(rejected["recommendation"], "manual_review")
        self.assertIn("REJECTED", rejected["options"][1]["rationale"])


if __name__ == "__main__":
    unittest.main()
