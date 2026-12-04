import json
import os
import subprocess
import sys
import tempfile
import unittest


class RecentChangeProposalTest(unittest.TestCase):
    def test_recent_human_change_can_be_proposed_but_cannot_skip_review(self):
        from starter.core.saga import new_saga,advance_saga
        plan=dict(patch=dict(field='data.capacity',expected='1',value='20'),safety=dict(guard='human_recency',allowed=False))
        saga=new_saga(plan,'recent-change-proposal')
        opened=advance_saga(saga,'open_pr',dict(revision='a'*40,pr='https://github.com/team/mesh/pull/3'))
        self.assertEqual(opened['status'],'AWAITING_APPROVAL')
        with self.assertRaises(ValueError):advance_saga(opened,'ci_pass',dict(revision='a'*40))
from pathlib import Path

from starter.core.saga import advance_saga, compensate_saga, new_saga, plan_git_remediation, safety_chain
from starter.git_remediation import GitPullRequestAdapter, SimulatedClusterAdapter


ROOT = Path(__file__).resolve().parents[1]


class SafetyTests(unittest.TestCase):
    def test_active_deny_window_suspends_direct_self_heal_contention(self):
        context=self.context()
        context.update(mode='direct',app='infra-mesh',controllers=[dict(name='argocd',app='infra-mesh',self_heal=True)],
                       sync_windows=[dict(controller='argocd',kind='deny',active_at_end=True,applications=['infra-mesh'],manual_sync=False)])
        self.assertTrue(safety_chain(context)['allowed'])

    def context(self):
        return dict(now="2026-12-03T02:05:00+06:00", change={
            "at": "2026-12-03T01:25:00+06:00", "author": "person@example.com",
            "message": "pool", "source": "git", "sha": "bad"},
            mode="git_pr", key="one", idempotency_class="idempotent", reversible=True,
            blast_radius=1, autonomy="L2", approved=True)

    def test_each_guard_and_extension(self):
        base = self.context()
        cases = [("human_recency", {"change": dict(base["change"], at=base["now"])}),
                 ("emergency", {"change": dict(base["change"], message="EMERGENCY-42", change_record="CHG-42")}),
                 ("self_heal_ownership", {"mode": "direct", "controllers": [{"name": "argocd", "self_heal": True}]}),
                 ("sync_window", {"sync_windows": [{"kind": "deny", "active_at_end": True}]}),
                 ("idempotency", {"key": ""}), ("blast_radius", {"blast_radius": 3}),
                 ("autonomy_level", {"autonomy": "L0"}), ("approval", {"approved": False})]
        for guard, override in cases:
            with self.subTest(guard=guard):
                result = safety_chain(dict(base, **override))
                self.assertFalse(result["allowed"])
                self.assertEqual(result["guard"], guard)
        self.assertTrue(safety_chain(base)["allowed"])
        self.assertEqual(safety_chain(dict(base, blast_radius=float("nan")))["guard"], "blast_radius")
        self.assertEqual(safety_chain(dict(base, approved="false"))["guard"], "approval")
        self.assertEqual(safety_chain(base, guards=[lambda c, p: ("extra", "held")])["guard"], "extra")

    def test_supplied_variants(self):
        def load(name):
            return json.loads((ROOT / "fixtures/advanced/variants" / (name + ".json")).read_text())
        data = load("gitops-revert-conflict")
        change = next(c for c in data["change_events"] if c.get("sha") == "a41f9c2")
        plan = plan_git_remediation(data, change)
        self.assertEqual(plan["patch"]["value"], "200")
        self.assertEqual(plan["preserved_changes"][0]["change_record"], "CHG-2207")
        self.assertEqual(plan["method"], "field_restore")
        window = plan_git_remediation(load("gitops-sync-window"), change)
        self.assertEqual(window["safety"]["guard"], "sync_window")
        flux = plan_git_remediation(load("gitops-flux-slow"), change)
        self.assertEqual(flux["silent_regression"][0]["within_seconds"], 600)
        ambiguous = next(c for c in load("authorship-ambiguity")["change_events"] if c.get("source") == "k8s_audit" and c.get("verb") == "update")
        self.assertEqual(plan_git_remediation(data, ambiguous)["safety"]["guard"], "git_provenance")


class SagaTests(unittest.TestCase):
    def test_held_compensation_remains_outstanding_and_retryable(self):
        state=new_saga({'patch':{}},'held')
        state['status']='ESCALATED';state['compensations']=[dict(action='undo_sync')]
        held=compensate_saga(state,{'undo_sync':lambda _:dict(status='HELD')})
        self.assertEqual(held['compensation_results'][0]['status'],'held')
        resumed=compensate_saga(held,{'undo_sync':lambda _:dict(status='completed')})
        self.assertEqual(resumed['compensation_results'][-1]['status'],'completed')
    def test_approval_ci_sync_verify_order_and_compensation(self):
        state = new_saga({"patch": {"value": "200"}}, "one")
        with self.assertRaises(ValueError):
            advance_saga(state, "sync_confirmed", {"revision": "fixed"})
        state = advance_saga(state, "open_pr", {"revision": "fixed", "pr": "local:one"})
        with self.assertRaises(ValueError):
            advance_saga(state, "approve", {"plan_digest": "wrong", "actor": "operator"})
        state = advance_saga(state, "approve", {"plan_digest": state["plan_digest"], "actor": "operator", "role": "on-call", "at": "now", "rationale": "restore pool"})
        with self.assertRaises(ValueError):
            advance_saga(state, "ci_pass", {"revision": "other"})
        state = advance_saga(state, "ci_pass", {"revision": "fixed"})
        state = advance_saga(state, "sync_confirmed", {"revision": "fixed"})
        failed = advance_saga(state, "verify", {"cause_removed": True, "symptom_resolved": False})
        self.assertEqual(failed["status"], "ESCALATED")
        self.assertEqual([c["action"] for c in failed["compensations"]],
                         ["undo_sync", "invalidate_ci", "revoke_approval", "close_pr"])
        success = advance_saga(state, "verify", {"cause_removed": True, "symptom_resolved": True, "hold_satisfied": True, "evidence": ["metric:recovered"]})
        self.assertEqual(success["status"], "VERIFIED")
        self.assertNotEqual(success["status"], "RESOLVED")

    def test_compensations_execute_in_reverse_once_and_record_failures(self):
        called = []
        def undo(record):
            called.append(record["action"])
            return {"status": "done"}
        state = dict(status="ESCALATED", compensations=[{"action": "undo_sync"}, {"action": "close_pr"}], events=[])
        result = compensate_saga(state, {"undo_sync": undo, "close_pr": undo})
        self.assertEqual(called, ["undo_sync", "close_pr"])
        compensate_saga(result, {"undo_sync": undo, "close_pr": undo})
        self.assertEqual(len(called), 2)
        failed = compensate_saga(state, {"close_pr": undo})
        self.assertEqual(failed["compensation_results"][0]["status"], "failed")
        self.assertEqual(failed["compensation_results"][1]["status"], "completed")


class GitAdapterTests(unittest.TestCase):
    def crash_after_branch_update(self, folder, operation="execute"):
        def git(*args):
            return subprocess.check_output(["git", "-C", folder, *args], text=True).strip()
        git("init", "-q")
        git("config", "user.email", "test@example.com")
        git("config", "user.name", "Test")
        Path(folder, "rule.json").write_text(json.dumps({"pool": 20, "queue": 10}))
        git("add", "rule.json")
        git("commit", "-qm", "EMERGENCY-42 preserve queue")
        parent = git("rev-parse", "HEAD")
        Path(folder, "README.md").write_text("Unrelated staged work")
        git("add", "README.md")
        command = dict(key="crash-key", path="rule.json", field="pool", expected=20,
                       value=200, base_revision=parent)
        if operation == "undo":
            GitPullRequestAdapter(folder).execute(command)
        program = """
import json, os, sys
from starter.git_remediation import GitPullRequestAdapter
adapter = GitPullRequestAdapter(sys.argv[1])
command = json.loads(sys.argv[2])
artifact, _, _ = adapter._paths(command['key'])
save = adapter._save
def crash(path, value):
    if path == artifact:
        os._exit(73)
    save(path, value)
adapter._save = crash
getattr(adapter, sys.argv[3])(command)
"""
        result = subprocess.run([sys.executable, "-c", program, folder, json.dumps(command), operation],
                                cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 73, result.stderr)
        return git, command, parent

    def test_process_death_recovers_same_commit_and_stale_owner(self):
        with tempfile.TemporaryDirectory() as folder:
            git, command, parent = self.crash_after_branch_update(folder)
            adapter = GitPullRequestAdapter(folder)
            artifact, lock, branch = adapter._paths(command["key"])
            original_revision = git("rev-parse", branch)
            index = git("diff", "--cached")
            self.assertFalse(artifact.exists())
            self.assertGreater(json.loads(lock.read_text())["pid"], 0)
            with self.assertRaisesRegex(ValueError, "different arguments"):
                adapter.execute(dict(command, value=300))
            recovered = adapter.execute(command)
            self.assertTrue(recovered["replayed"])
            self.assertTrue(recovered["recovered"])
            self.assertEqual(recovered["revision"], original_revision)
            self.assertEqual(git("rev-list", "--count", original_revision, "^" + parent, "--"), "1")
            self.assertEqual(git("rev-parse", "HEAD"), parent)
            self.assertEqual(git("diff", "--cached"), index)
            self.assertEqual(json.loads(Path(folder, "rule.json").read_text()), {"pool": 20, "queue": 10})
            self.assertEqual(json.loads(artifact.read_text())["revision"], original_revision)
            self.assertTrue(GitPullRequestAdapter(folder).execute(command)["replayed"])

    def test_process_death_during_undo_recovers_same_compensation_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            git, command, parent = self.crash_after_branch_update(folder, "undo")
            adapter = GitPullRequestAdapter(folder)
            artifact, _, branch = adapter._paths(command["key"])
            revision = git("rev-parse", branch)
            index = git("diff", "--cached")
            recovered = adapter.undo(command)
            self.assertTrue(recovered["replayed"])
            self.assertTrue(recovered["recovered"])
            self.assertEqual(recovered["revision"], revision)
            self.assertEqual(git("rev-list", "--count", revision, "^" + parent, "--"), "2")
            self.assertEqual(json.loads(artifact.read_text())["status"], "pr_closed")
            self.assertEqual(git("diff", "--cached"), index)
            self.assertEqual(git("rev-parse", "HEAD"), parent)

    def test_recovery_refuses_changed_branch_tree(self):
        with tempfile.TemporaryDirectory() as folder:
            git, command, parent = self.crash_after_branch_update(folder)
            adapter = GitPullRequestAdapter(folder)
            artifact, _, branch = adapter._paths(command["key"])
            tree = git("rev-parse", parent + "^{tree}")
            changed = git("commit-tree", tree, "-p", parent, "-m", "Someone changed the recovery branch")
            git("update-ref", branch, changed)
            with self.assertRaisesRegex(ValueError, "recovery branch"):
                adapter.execute(command)
            self.assertEqual(git("rev-parse", branch), changed)
            self.assertFalse(artifact.exists())

    def test_never_steals_a_live_owner_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["git", "init", "-q", folder], check=True)
            adapter = GitPullRequestAdapter(folder)
            adapter.artifacts.mkdir()
            _, lock, _ = adapter._paths("live")
            owner = dict(pid=os.getpid(), status="active")
            lock.write_text(json.dumps(owner))
            command = dict(key="live", path="rule.json", field="pool", expected=20, value=200)
            with self.assertRaisesRegex(ValueError, "live owner"):
                adapter.execute(command)
            self.assertEqual(json.loads(lock.read_text()), owner)
            lock.write_text(json.dumps(dict(owner, status="released")))
            with adapter._locked(lock):
                with self.assertRaisesRegex(ValueError, "live owner"):
                    GitPullRequestAdapter(folder).execute(command)

    def test_real_git_field_restore_dryrun_replay_precondition_and_undo(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            def git(*args):
                return subprocess.check_output(["git", "-C", folder, *args], text=True).strip()
            git("init", "-q")
            git("config", "user.email", "test@example.com")
            git("config", "user.name", "Test")
            manifest = repo / "rule.json"
            manifest.write_text(json.dumps({"pool": 20, "queue": 1024}))
            git("add", "rule.json")
            git("commit", "-qm", "regression: pool reduced")
            bad = git("rev-parse", "HEAD")
            manifest.write_text(json.dumps({"pool": 20, "queue": 10, "emergency": "CHG-2207"}))
            git("add", "rule.json")
            git("commit", "-qm", "EMERGENCY-1142 queue CHG-2207")
            original = git("rev-parse", "HEAD")
            Path(folder, "README.md").write_text("Unrelated staged work")
            git("add", "README.md")
            staged = git("diff", "--cached")
            adapter = GitPullRequestAdapter(repo)
            command = dict(key="restore", path="rule.json", field="pool", expected=20,
                           value=200, base_revision=original)
            preview = adapter.execute(dict(command, dry_run=True))
            self.assertEqual(preview["status"], "dry_run")
            self.assertEqual(git("branch", "--list", "remediation/*"), "")
            result = adapter.execute(command)
            fixed = json.loads(git("show", result["revision"] + ":rule.json"))
            self.assertEqual(fixed, {"pool": 200, "queue": 10, "emergency": "CHG-2207"})
            self.assertEqual(git("rev-parse", "HEAD"), original)
            self.assertEqual(git("diff", "--cached"), staged)
            self.assertIn("EMERGENCY-1142 queue CHG-2207", git("log", "--format=%s", result["revision"]))
            self.assertEqual(git("merge-base", bad, result["revision"]), bad)
            self.assertEqual(json.loads(manifest.read_text())["pool"], 20)
            replay = GitPullRequestAdapter(repo).execute(command)
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["revision"], result["revision"])
            with self.assertRaises(ValueError):
                adapter.execute(dict(command, value=300))
            with self.assertRaises(ValueError):
                adapter.execute(dict(command, key="stale", expected=25))
            undone = adapter.undo(command)
            self.assertEqual(json.loads(git("show", undone["revision"] + ":rule.json"))["pool"], 20)
            self.assertTrue(adapter.undo(command)["replayed"])

    def test_simulated_contract(self):
        adapter = SimulatedClusterAdapter({"pool": 20, "queue": 10})
        command = dict(key="restore", field="pool", expected=20, value=200)
        self.assertEqual(adapter.execute(dict(command, dry_run=True))["status"], "dry_run")
        self.assertEqual(adapter.state["pool"], 20)
        adapter.execute(command)
        self.assertTrue(adapter.execute(command)["replayed"])
        adapter.undo(command)
        self.assertEqual(adapter.state, {"pool": 20, "queue": 10})

    def test_yaml_numeric_fixture_boundary_and_unrelated_emergency_field(self):
        with tempfile.TemporaryDirectory() as folder:
            def git(*args):
                return subprocess.check_output(["git", "-C", folder, *args], text=True).strip()
            git("init", "-q")
            git("config", "user.email", "test@example.com")
            git("config", "user.name", "Test")
            Path(folder, "rule.yaml").write_text("spec:\n  pool: 20\n  queue: 10\n  emergency: CHG-2207\n")
            git("add", "rule.yaml")
            git("commit", "-qm", "emergency queue")
            result = GitPullRequestAdapter(folder).execute(dict(key="yaml", path="rule.yaml", field="spec.pool", expected="20", value="200"))
            import yaml
            self.assertEqual(yaml.safe_load(git("show", result["revision"] + ":rule.yaml")),
                             {"spec": {"pool": 200, "queue": 10, "emergency": "CHG-2207"}})


if __name__ == "__main__":
    unittest.main()
