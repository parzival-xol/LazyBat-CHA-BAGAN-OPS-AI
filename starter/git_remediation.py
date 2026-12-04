"""Remediation port adapters: isolated local Git PR artifacts and a simulated cluster."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
from copy import deepcopy
from contextlib import contextmanager, nullcontext
from pathlib import Path

import yaml


def _digest(command):
    return hashlib.sha256(json.dumps({k: v for k, v in command.items() if k != "dry_run"},
                                   sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _validate(command):
    if not isinstance(command.get("key"), str) or not command["key"].strip():
        raise ValueError("nonempty idempotency key required")
    if not isinstance(command.get("field"), str) or not re.fullmatch(r"[A-Za-z_][\w-]*(?:\[\d+\])?(?:\.[A-Za-z_][\w-]*(?:\[\d+\])?)*", command["field"]):
        raise ValueError("field must be a dotted path with optional numeric indices")
    if not all(k in command for k in ("expected", "value")):
        raise ValueError("expected and value are required")


def _restore(document, field, expected, value):
    tokens = [int(i) if i.isdigit() else i for i in re.findall(r"[\w-]+", field)]
    target = document
    try:
        for token in tokens[:-1]:
            target = target[token]
        actual = target[tokens[-1]]
        # Change-event fixtures encode numeric Git fields as strings; manifests keep numeric types.
        if type(actual) in (int, float) and isinstance(expected, str) and isinstance(value, str):
            expected, value = type(actual)(expected), type(actual)(value)
        if actual != expected or type(actual) is not type(expected):
            raise ValueError("field precondition failed; a later change must not be overwritten")
        target[tokens[-1]] = deepcopy(value)
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError("unknown field path") from error
    return document


class SimulatedClusterAdapter:
    """In-memory test adapter; production dispatch persists idempotency in the shared outbox."""
    def __init__(self, state=None):
        self.state = deepcopy(state or {})
        self.results = {}
        self.undos = {}

    def execute(self, command):
        _validate(command)
        digest = _digest(command)
        if command["key"] in self.results:
            prior = self.results[command["key"]]
            if prior["digest"] != digest:
                raise ValueError("idempotency key reused for different arguments")
            return dict(prior, replayed=True)
        after = _restore(deepcopy(self.state), command["field"], command["expected"], command["value"])
        if command.get("dry_run"):
            return dict(status="dry_run", before=deepcopy(self.state), after=after)
        self.state = after
        result = dict(status="executed", digest=digest, replayed=False)
        self.results[command["key"]] = result
        return result

    def undo(self, command):
        _validate(command)
        if command["key"] not in self.results or self.results[command["key"]]["digest"] != _digest(command):
            raise ValueError("no matching execution to undo")
        if command["key"] in self.undos:
            return dict(self.undos[command["key"]], replayed=True)
        after = _restore(deepcopy(self.state), command["field"], command["value"], command["expected"])
        if command.get("dry_run"):
            return dict(status="dry_run", after=after)
        self.state = after
        result = dict(status="compensated", replayed=False)
        self.undos[command["key"]] = result
        return result


class GitPullRequestAdapter:
    """Create a real Git branch/commit and a local PR request, without changing checkout.

    shortcut: PR publication and merge are local artifacts; use a hosted PR adapter for remote deployment.
    """
    def __init__(self, repo):
        self.repo = Path(repo).resolve()
        git_dir = self._git("rev-parse", "--absolute-git-dir").strip()
        self.artifacts = Path(git_dir) / "remediation"

    def _git(self, *args, data=None, env=None):
        result = subprocess.run(["git", "-C", str(self.repo), *args], input=data,
                                capture_output=True, text=True, env=env)
        if result.returncode:
            raise ValueError("Git operation failed: " + result.stderr.strip())
        return result.stdout

    def _paths(self, key):
        name = hashlib.sha256(key.encode()).hexdigest()
        return self.artifacts / (name + ".json"), self.artifacts / (name + ".lock"), "refs/heads/remediation/" + name

    def _save(self, artifact, result):
        temporary = artifact.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, artifact)

    @staticmethod
    def _process_alive(pid):
        if type(pid) is not int or pid <= 0:
            raise ValueError("Cannot verify remediation lock owner")
        if pid == os.getpid():
            return True
        if os.name == "nt":
            # os.kill(pid, 0) can terminate a process on Windows; query its exit status instead.
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
            kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            process = kernel.OpenProcess(0x1000, False, pid)
            if not process:
                if ctypes.get_last_error() == 87:
                    return False
                raise ValueError("Cannot verify remediation lock owner is dead")
            try:
                code = wintypes.DWORD()
                if not kernel.GetExitCodeProcess(process, ctypes.byref(code)):
                    raise ValueError("Cannot verify remediation lock owner is dead")
                return code.value == 259
            finally:
                kernel.CloseHandle(process)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    @contextmanager
    def _locked(self, path):
        """Keep one stable lock inode; OS locks release on death without a stale-unlink race."""
        try:
            stream = path.open("x+b")
            created = True
        except FileExistsError:
            stream = path.open("r+b")
            created = False
        locked = owner = False
        def write_owner(status):
            stream.seek(0)
            stream.write(json.dumps(dict(pid=os.getpid(), status=status)).encode())
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())
        try:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError as error:
                raise ValueError("remediation key is busy with a live owner") from error
            if not created:
                try:
                    previous = json.loads(stream.read())
                except (ValueError, UnicodeDecodeError) as error:
                    raise ValueError("Cannot verify remediation lock owner; manual review required") from error
                if not isinstance(previous, dict):
                    raise ValueError("Cannot verify remediation lock owner; manual review required")
                if previous.get("status") != "released" and self._process_alive(previous.get("pid")):
                    raise ValueError("remediation key is busy with a live owner")
            write_owner("active")
            owner = True
            yield
        finally:
            try:
                if owner:
                    write_owner("released")
            finally:
                if locked:
                    stream.seek(0)
                    if os.name == "nt":
                        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                stream.close()

    def _patched(self, revision, command, undo=False):
        path = command.get("path")
        if not isinstance(path, str) or "\\" in path or path.startswith(("/", "-")) or any(p in ("", ".", "..") for p in path.split("/")) or ":" in path:
            raise ValueError("repository-relative manifest path required")
        if Path(path).suffix.lower() not in (".json", ".yaml", ".yml"):
            raise ValueError("manifest must be JSON or YAML")
        entry = self._git("ls-tree", revision, "--", path).strip()
        if not entry.startswith(("100644 blob ", "100755 blob ")):
            raise ValueError("manifest must be a tracked regular file")
        text = self._git("show", revision + ":" + path)
        document = json.loads(text) if path.endswith(".json") else yaml.safe_load(text)
        expected, value = (command["value"], command["expected"]) if undo else (command["expected"], command["value"])
        changed = _restore(document, command["field"], expected, value)
        content = json.dumps(changed, indent=2, ensure_ascii=False) + "\n" if path.endswith(".json") else yaml.safe_dump(changed, sort_keys=False)
        return content, entry.split()[0]

    def _tree(self, parent, path, content, mode):
        # A private temporary index avoids touching the user's index or working tree.
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(folder) / "index"))
            self._git("read-tree", parent, env=env)
            blob = self._git("hash-object", "-w", "--stdin", data=content).strip()
            self._git("update-index", "--add", "--cacheinfo", mode, blob, path, env=env)
            return self._git("write-tree", env=env).strip()

    def _commit(self, parent, branch, path, content, mode, message, expected_ref):
        tree = self._tree(parent, path, content, mode)
        env = dict(os.environ, GIT_AUTHOR_NAME="Remediation", GIT_AUTHOR_EMAIL="remediation@localhost",
                   GIT_COMMITTER_NAME="Remediation", GIT_COMMITTER_EMAIL="remediation@localhost")
        revision = self._git("commit-tree", tree, "-p", parent, data=message + "\n", env=env).strip()
        self._git("update-ref", branch, revision, expected_ref)
        return revision

    def _ref(self, branch):
        refs = self._git("for-each-ref", "--format=%(refname) %(objectname)", branch).splitlines()
        return next((row.split()[1] for row in refs if row.split()[0] == branch), None)

    def _recover_revision(self, revision, intent):
        parents = self._git("rev-list", "--parents", "-n", "1", revision).split()
        tree = self._git("rev-parse", revision + "^{tree}").strip()
        message = self._git("show", "-s", "--format=%B", revision).strip()
        if parents != [revision, intent["base_revision"]] or tree != intent["tree"] or message != intent["message"]:
            raise ValueError("recovery branch differs from the recorded command; manual review required")
        return revision

    def execute(self, command):
        _validate(command)
        digest = _digest(command)
        artifact, lock, branch = self._paths(command["key"])
        if command.get("dry_run"):
            parent = self._git("rev-parse", "HEAD").strip()
            if command.get("base_revision", parent) != parent:
                raise ValueError("base revision precondition failed")
            content, _ = self._patched(parent, command)
            return dict(status="dry_run", branch=branch, base_revision=parent, manifest=content)
        self.artifacts.mkdir(exist_ok=True)
        with self._locked(lock):
            if artifact.exists():
                prior = json.loads(artifact.read_text())
                if prior["digest"] != digest:
                    raise ValueError("idempotency key reused for different arguments")
                return dict(prior, replayed=True)
            intent_path = artifact.with_suffix(".intent.json")
            intent = json.loads(intent_path.read_text()) if intent_path.exists() else None
            if intent and intent["digest"] != digest:
                raise ValueError("idempotency key reused for different arguments")
            parent = intent["base_revision"] if intent else self._git("rev-parse", "HEAD").strip()
            if command.get("base_revision", parent) != parent:
                raise ValueError("base revision precondition failed")
            content, mode = self._patched(parent, command)
            tree = self._tree(parent, command["path"], content, mode)
            revision = self._ref(branch)
            if not intent:
                if revision:
                    raise ValueError("recovery branch exists without a recorded intent; manual review required")
                intent = dict(digest=digest, base_revision=parent, tree=tree,
                              message="Restore " + command["field"] + " (field-level remediation)\n\nRemediation-Command: " + digest)
                self._save(intent_path, intent)
            if intent["tree"] != tree:
                raise ValueError("recovery branch intent differs from the field patch")
            recovered = bool(revision)
            if revision:
                revision = self._recover_revision(revision, intent)
            else:
                if self._git("rev-parse", "HEAD").strip() != parent:
                    raise ValueError("base revision precondition failed")
                revision = self._commit(parent, branch, command["path"], content, mode, intent["message"], "")
            patch = self._git("diff", parent, revision, "--", command["path"])
            result = dict(status="pr_open", digest=digest, key=command["key"], branch=branch,
                          revision=revision, base_revision=parent, pr=str(artifact), patch=patch,
                          command=deepcopy(command), replayed=recovered, recovered=recovered,
                          publication="local_request_only", approval="pending", ci="pending", sync="pending")
            self._save(artifact, result)
            return result

    def undo(self, command):
        _validate(command)
        artifact, lock, branch = self._paths(command["key"])
        if not artifact.exists():
            raise ValueError("no matching PR to compensate")
        with (nullcontext() if command.get("dry_run") else self._locked(lock)):
            prior = json.loads(artifact.read_text())
            digest = _digest(command)
            if prior["digest"] != digest:
                raise ValueError("undo arguments differ from original execution")
            if prior.get("compensation"):
                return dict(prior["compensation"], replayed=True)
            parent = prior["revision"]
            current = self._ref(branch)
            if not current:
                raise ValueError("PR branch is missing; human review required before undo")
            content, mode = self._patched(parent, command, undo=True)
            if command.get("dry_run"):
                if current != parent:
                    raise ValueError("PR branch changed; human review required before undo")
                return dict(status="dry_run", manifest=content)
            tree = self._tree(parent, command["path"], content, mode)
            intent_path = artifact.with_suffix(".undo-intent.json")
            intent = json.loads(intent_path.read_text()) if intent_path.exists() else None
            expected = dict(digest=digest, base_revision=parent, tree=tree,
                            message="Compensate field remediation\n\nRemediation-Command: " + digest)
            if intent and intent != expected:
                raise ValueError("Undo intent differs from the recorded command")
            if not intent:
                if current != parent:
                    raise ValueError("PR branch changed; human review required before undo")
                intent = expected
                self._save(intent_path, intent)
            recovered = current != parent
            revision = (self._recover_revision(current, intent) if recovered else
                        self._commit(parent, branch, command["path"], content, mode, intent["message"], parent))
            result = dict(status="compensated", revision=revision, replayed=recovered, recovered=recovered)
            prior["compensation"] = result
            prior["status"] = "pr_closed"
            self._save(artifact, prior)
            return result
