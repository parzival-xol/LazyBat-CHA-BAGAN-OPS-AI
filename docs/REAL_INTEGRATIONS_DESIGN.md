# Real PR, CI and GitOps integration

## Approved objective and approach

Replace operator-confirmed PR/CI/sync stand-ins with provider observations while
retaining the existing immutable plan, shared outbox, approval and verification
gates. The user explicitly requested implementation and end-to-end verification.

GitHub is selected because the configured origin is
`parzival-xol/LazyBat-CHA-BAGAN-OPS-AI`. Publish the existing isolated field-restore
commit to a deterministic branch and create/reconcile a hosted PR through the
GitHub REST API. Read named required CI checks from that exact head commit;
missing, pending, failed or mismatched checks cannot advance the saga. Merge only
after exact-plan human approval and provider CI validation, with an expected-head
precondition. Record the actual merge commit separately from the approved head.

Use a real Argo CD API adapter for controller observations. A target application,
project, repository and revision must match configuration. A successful sync
operation at the deployed merge commit and Healthy/Synced application status are
required. Controller status does not substitute for measured customer recovery:
the existing fresh five-minute SLO hold remains mandatory.

An isolated local Kubernetes cluster with the real controller and an existing
test cluster are both viable test targets. The user's choice is pending; do not
create or mutate a cluster before that choice. A local real controller is valid
integration evidence; a mocked HTTP endpoint remains a contract test only.

## Changes and verification

- Add hosted provider adapters using the existing bounded HTTP transport;
  credentials come from named environment variables, never report snapshots.
- Wire provider-selected PR opening and provider-verified CI/sync into the
  existing application/outbox; retain fixture mode for offline regressions.
- Prevent caller-supplied `ci_pass`/`sync_confirmed` flags from bypassing provider
  observations when the hosted adapter is selected.
- Reconcile ambiguous publication outcomes by deterministic branch/head identity;
  never force-push or overwrite unrelated changes. A merged PR cannot be closed
  as compensation: propose a separately approved field restoration instead.
- Test stale heads, missing/failed checks, wrong sync revisions, unhealthy status,
  authentication failures, ambiguous retries and preserved unrelated fields.
- Run a hosted PR, real CI, approved merge, real controller reconciliation and
  fresh measured recovery. Save provider URLs, SHAs, controller observations and
  measurement timestamps, with secrets omitted, in the evidence checklist.

## Current prerequisites

Initial discovery found no usable credential; the named Git credential-manager
account subsequently authenticated repository access. The isolated integration
branch has been published while preserving the user's index. Cluster setup and
PR/CI/sync/recovery verification completed; the real incident is CLOSED/VERIFIED.
See [observed results and exact approval source](REAL_INTEGRATIONS.md).

Ruling: opening a review PR is allowed for the human-recency hold because it
proposes a change without deploying it. Exact-head human approval still gates
CI progression/merge; emergency and other hard refusals remain enforced.

Ruling: GitHub native reviews remain the default. The single-owner demonstration
records the user's explicit approval as a separate authenticated GitHub application
status, bound to the exact plan/head and checked for repository authority. The
combined-status endpoint omits creator metadata, so validation reads status history.
No native review or application-performed merge is claimed. Argo automatic sync is
observed; a conflicting manual SHA sync is not forced.
