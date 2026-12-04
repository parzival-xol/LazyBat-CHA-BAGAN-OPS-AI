# Git remediation (R11)

Live GitHub/Actions/Argo operation is implemented in `starter/hosted_integrations.py` and `starter/hosted_worker.py`. The real isolated lifecycle reached **CLOSED / VERIFIED**; see [live evidence and reproduction](REAL_INTEGRATIONS.md).

The domain implementation is `starter/core/saga.py`. The offline Remediation port adapters are `GitPullRequestAdapter` and `SimulatedClusterAdapter` in `starter/git_remediation.py`. The Git adapter is a documented local stand-in for a hosted pull request service: it creates a real branch and commit plus a JSON pull request artifact. It does not publish, merge, invoke remote CI, or contact a cluster.

## Safety and plans

`safety_chain(context, policy=None, guards=None)` returns `allowed`, the refusing `guard`, its `reason`, and checks performed. Its default order is human-recency → emergency → self-heal ownership → sync window → idempotency → blast radius → autonomy level → approval. A guard is a callable taking `(context, policy)` and returning either `None` or `(guard_name, reason)`. Supply another ordered list to add guards without changing existing guards. Policy overrides configure the human-recency window, emergency regex, maximum blast radius and minimum autonomy. An invalid or missing author/time is held for review. Author, merger, bot and Kubernetes service-account identity remain separate in the source change record.

`plan_git_remediation(data, change, now=None)` takes a supplied advanced fixture and a particular change event. It restores only that event's field from `current` to `previous`. Later changes to other fields, including the emergency's `change_record`, are retained in `preserved_changes`. A later change to the same field holds the plan with a precondition refusal. An audit-only change without a matching Git change is held for provenance review. The selected change, not the nearest commit, is the remediation target.

A Git PR changes desired state, so self-heal ownership does not block that proposal. A direct cluster write while Argo self-heal or interval reconciliation owns the object is refused by `self_heal_ownership`. A deny sync window holds execution. Fixture `active_at_end` is an offline observation, not a live cron evaluator: a live controller adapter must supply current `active` state. Windows are checked again using `deny_window` at sync confirmation. The Flux interval creates a prediction that an out-of-band fix can regress within that interval (600 seconds for the supplied 10-minute variant); this is a risk prediction, not a claim that a new live reconciliation was observed.

## State and compensation

```python
state = new_saga(plan, key)
state = advance_saga(state, 'open_pr', {'revision': result['revision'], 'pr': result['pr']})
state = advance_saga(state, 'approve', {
    'plan_digest': state['plan_digest'], 'actor': 'operator@example.com',
    'role': 'on-call', 'at': timestamp, 'rationale': 'Restore the attributed pool limit'})
state = advance_saga(state, 'ci_pass', {'revision': result['revision']})
state = advance_saga(state, 'sync_confirmed', {'revision': result['revision']})
state = advance_saga(state, 'verify', {
    'cause_removed': True, 'symptom_resolved': True,
    'hold_satisfied': True, 'evidence': ['metric:recovered']})
```

The plan's immutable digest binds approval to the action and arguments. CI and sync must name the exact PR commit. Every transition returns a new state and appends its event. Only `VERIFIED` is produced on success; a separate human incident closure is still required. `fail`, `timeout` or failed verification escalates and emits compensations in reverse order: undo sync, invalidate CI, revoke approval, close PR (only steps that completed). `compensate_saga(state, handlers)` invokes named idempotent handlers in that order, retains failed and successful outcomes, continues attempting other compensations when one fails, and suppresses already completed compensations on replay. A successful compensation never erases its original event.

The application persists each state/event, dispatches PR creation and compensation through the transactional outbox, and checks named local lead roles at approval/CI/sync checkpoints. These confirmations are labelled operator-confirmed local stand-ins; the pure functions do not authenticate a real CI or controller callback. Git verification computes cause removal, symptom recovery and the five-minute post-sync hold from supplied counters/configuration before allowing human closure. Approval timeout is dispatched as `timeout`; it never grants approval. A later edit needs a new plan and approval. Terminal sagas cannot resume automatically.

## Adapter contract

Both adapters provide `execute(command)` and `undo(command)`. Commands require a nonempty `key`, dotted `field`, `expected` value and replacement `value`; Git commands also require a repository-relative JSON/YAML `path`. Optional `base_revision` must equal HEAD when creating the PR. `dry_run=True` validates the same field and base preconditions without writing a branch, manifest or request artifact. Numeric strings from fixture change events are converted at the manifest boundary to the existing numeric scalar's type.

The Git adapter uses a private temporary Git index and Git plumbing. It never checks out a branch, changes HEAD, edits the user's index/worktree, resets history, deletes a branch, or reverts an entire commit. Existing unrelated staged files are untouched. A successful execution writes `refs/heads/remediation/<SHA256(key)>` and `.git/remediation/<SHA256(key)>.json`, which contains the patch, immutable base/PR revisions, original command and pending approval/CI/sync states. Replaying the same command reads that durable artifact; key reuse with different arguments fails. A per-key exclusive lock prevents concurrent dispatch of the same key. The artifact is atomically replaced.

Undo adds a compensation commit to the PR branch and marks the local request closed. It checks the current branch revision and field value first; a later edit is held for human review. It does not undo a remote merge or sync. A production sync compensation must itself be an approved Git change, with fresh preconditions, rather than a raw cluster patch. Simulated-cluster state and replay records live in memory; the application's shared durable outbox supplies cross-process idempotency.

Execute and undo save fsynced intent records before moving refs. OS-backed locks release on process death. A retry verifies the recorded base, tree, command identity and commit message; if ref creation succeeded before the final artifact was saved, it recovers that same commit and completes the artifact. An unknown branch or mismatched intent still requires human review. Crash tests exercise both execute and undo on Windows and Linux; recovery does not silently create a second effect.

Limitations: YAML is parsed and reserialized, so comments and formatting are not preserved, although unrelated field values are retained. Numeric array indices are supported; named selectors are refused. Closing a local request or adding a branch compensation commit does not reverse a merged, synced cluster action. The application returns `HELD` for `undo_sync` and records it as outstanding; a separately approved Git rollback is required. Remote hosting, real CI and real controller synchronization require separate adapters and are not claimed by this local implementation. Local roles are caller-supplied demonstration labels, not production identity authentication.

## Verification

From the repository root run `python -m unittest discover -s tests -p test_saga.py -v` and `python -m unittest discover -s tests -p test_application.py -v`. Tests cover guards, configured extensions, GitOps/authorship variants, exact approval/revision matching, fresh verification holds, reverse compensation execution/replay/failure/held outcomes, and real temporary Git repositories exercising dry-run, field preservation, durable replay, stale preconditions, JSON/YAML, execute/undo and interruption recovery. Application tests exercise the integrated local saga through closure; `test_architecture.py` checks the core boundary.
