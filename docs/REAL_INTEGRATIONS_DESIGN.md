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

Read-only discovery found no reusable GitHub token or Git credential and no
configured Kubernetes context. GitHub publication/CI and real reconciliation are
**not verified** until authenticated access and a test target are available.
