# ADR 001: Restore Git desired state through a compensable review saga

Status: accepted; pure saga, application outbox integration and crash-recoverable
local Git adapter implemented. Hosted GitHub/Actions and a real local Argo CD
controller are now integrated and measured; see [real integration evidence](../REAL_INTEGRATIONS.md).

Context: directly patching a controller-owned cluster object can appear to fix
an incident until Argo CD or Flux reconciles it back. Reverting a whole commit
can also erase unrelated later changes. A successful local command does not prove
GitOps sync or customer recovery.

Decision: `core/saga.py` proposes a field-level restore with an expected current
value and retains later unrelated changes. A later change to the same field is a
precondition refusal. The ordered safety chain considers human recency, emergency
change, controller ownership, sync window, idempotency, blast radius, autonomy
and exact-plan approval. Direct controller-owned writes are refused; the Git PR
mode changes desired state instead. Controller intervals produce an explicit
silent-regression risk prediction, not a claim of observed regression.

Saga states separate plan, local PR opening, named human approval, CI, confirmed
sync and verification. CI and sync must identify the immutable PR revision.
Verification requires cause removed, symptom resolved, hold satisfied and
evidence. Failure escalates and emits completed-step compensations in reverse
order; `compensate_saga` invokes supplied handlers and retains success/failure
records, skipping already completed compensations on a retained-state retry.
Held compensations remain held rather than being counted complete. The application
persists state/events, queues local PR creation and dispatches compensations.

`GitPullRequestAdapter` creates real local Git objects and a remediation branch,
plus a JSON PR-request artifact with approval/CI/sync pending. It preserves the
worktree and validates the field precondition. Fsynced execute/undo intent records
allow retry after interrupted artifact persistence to recover the same matching
commit; unexpected branch contents are held for review. Compensation creates a
local restoration commit when the PR branch matches the expected revision or its
recorded recoverable compensation intent.

Consequences: local Git operations and deterministic saga transitions can be
reviewed without credentials. A local PR-request file is not a hosted pull
request, CI run, merge or controller acknowledgement. Supplied approval/sync
events are explicitly operator-confirmed local stand-ins. The application binds
approval/CI/sync to the revision and computes cause removal, symptom recovery and
the fresh five-minute hold from supplied verification counters before allowing
human closure. Already synced cluster compensation remains `HELD`, requiring a
separately approved Git rollback; recording the remaining compensation plan does
not complete it. `tests/test_saga.py` covers policy, local Git contracts and
execute/undo crash recovery on Windows and Linux; application tests cover the
integrated local saga. Hosted GitOps operation is not claimed by these tests.

## Hosted extension (2026-12-04)

The live adapter replaces operator assertions with provider API observations.
Approval binds a real repository-authorized native review or an explicitly
configured authenticated application-approval status to the exact plan/head.
The demo uses the latter and does not claim a native review. PR and deployed
merge SHAs remain distinct. Argo automatic sync is observed rather than overridden.
Fresh real HTTP counters and the live resource field gate five-minute recovery.
Network operations run outside SQLite locks, with fenced results, bounded retries
and shared action reservations. The success-path integration is measured;
post-sync compensation still requires a new approved Git change.

## Alternatives considered

A direct Kubernetes patch has lower latency, but reconciliation can restore the faulty Git value. A whole-commit revert also removes unrelated edits. A field-level PR leaves ownership with Git and requires an additional review and sync cycle.
