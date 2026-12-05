# Architecture as implemented

This describes the local implementation on 2026-12-04. A configured container,
an implemented adapter and a measured end-to-end recovery are separate evidence
levels. Consult [the requirement evidence checklist](REQUIREMENT_EVIDENCE.md) for
acceptance results, [adapter contracts](ADAPTERS.md) for query semantics and
[platform telemetry](PLATFORM_HEALTH.md) for export/retention limits. See the
[running guide](RUNNING.md) for commands and the evidence below for measured
local deployment, pipeline and model runs. [Real integration evidence](REAL_INTEGRATIONS.md)
now covers a hosted GitHub PR/Actions run and real Argo CD on isolated local
Kubernetes, with a measured five-minute HTTP recovery hold.

## C4 context

Solid relationships describe local application interfaces. Dashed relationships
describe configurable external adapters and deployment connections; their
individual evidence is listed below rather than inferred from the diagram.

```mermaid
flowchart LR
  operator["Person: local operator / team lead / service owner"]
  platform["System: CHA-BAGAN OPS AI\nIncident analysis, human approval and remediation"]
  fixture["External input: supplied fixture telemetry and change history"]
  signals["External systems: Prometheus, Loki and Tempo\nlocal Collector stack"]
  git["External system: local Git repository\nbranch and PR-request JSON artifact"]
  configsrc["Configuration owners: flagd definition and Kubernetes ConfigMap API"]
  platform -.->|"Configured read-only discovery"| configsrc
  ai["External system: optional local Ollama model"]
  github["External system: GitHub PRs and Actions"]
  argo["Real Argo CD in isolated local Kubernetes"]
  platform -.->|"Exact-head PR, approval and CI observations"| github
  platform -.->|"Verified TLS, revision and live resource"| argo
  operator -->|"HTTP UI/API; explicit actor, role and rationale"| platform
  fixture -->|"Recorded observations and fault outputs"| platform
  platform -.->|"Bounded query adapters; optional own OTLP signals"| signals
  platform -.->|"Field-level restore adapter; local request artifact"| git
  platform -.->|"Reasoning adapter; validated JSON or labelled fallback"| ai
```

Role switching is a local demonstration boundary. Command payloads name an actor
and role; code checks roles for protected commands. There is no authenticated
identity provider or proof that a caller actually owns the supplied role. Run the
demonstration on a trusted local machine; these labels are not production access
control.

## C4 containers

```mermaid
flowchart TB
  operator["Person: operator\nBrowser UI / HTTP client"]
  fixture["Files: fixtures\nrequests, counters, logs, spans, changes"]
  git["Local Git repository\nremediation branch + PR-request artifact"]
  model["Optional Ollama\n/api/generate"]
  subgraph app["System: incident platform"]
    frontend["React frontend + nginx static container\nhost 127.0.0.1:5173\n/api proxy; cached read-only evidence"]
    nginx["nginx container :8080\nhost 127.0.0.1:8088\npassive upstream failure detection"]
    a["API A\nPython ThreadingHTTPServer\nApplication + domain core"]
    b["API B\nPython ThreadingHTTPServer\nApplication + domain core"]
    worker["Worker\nindependent Python process\nqueued bounded agent + action dispatch"]
    db[("Shared SQLite file\nevents, commands, outbox, effects\ncontrols, corrections, stream budgets, receipts")]
    telemetry["PlatformHealth adapter\nbounded OTLP JSON buffers"]
  end
  subgraph obs["Local observability stack; separate Compose configuration"]
    collector["OpenTelemetry Collector\nOTLP receiver + processors"]
    prom[("Prometheus\nmetrics")]
    loki[("Loki\nlogs")]
    tempo[("Tempo\ntraces")]
    grafana["Grafana\nbackend exploration"]
  end
  sources["Read-only sources: flagd definition file and Kubernetes ConfigMap API"]
  a -.->|"configuration reads"| sources
  b -.->|"configuration reads"| sources
  github["GitHub · PR, review/status and Actions checks"]
  argo["Argo CD · scoped application and controller"]
  workload["Demo workload · Kubernetes namespace"]
  cli["Platform CLI · incident analysis and model comparison"]
  operator --> cli
  cli -->|"stored report and audit"| db
  cli -->|"bounded /api/chat"| model
  worker -.->|"credentialed GitHub API · approved change"| github
  worker -.->|"verified TLS · sync and resource observations"| argo
  argo -->|"reads approved desired state"| github
  argo -->|"reconcile desired configuration"| workload
  worker -.->|"recovery counters"| workload
  operator --> nginx
  operator --> frontend
  frontend -->|"same-origin /api requests"| nginx
  nginx --> a
  nginx --> b
  a --> db
  b --> db
  worker -->|"claim, execute local effect, journal atomically"| db
  fixture -->|"current scenario analysis input"| a
  fixture -->|"current scenario analysis input"| b
  a -.->|"selected live collection ports"| prom
  a -.->|"selected live collection ports"| loki
  a -.->|"selected live collection ports"| tempo
  worker -.->|"configurable query adapters"| prom
  worker -.->|"configurable query adapters"| loki
  worker -.->|"configurable query adapters"| tempo
  worker -.->|"configurable reasoning adapter"| model
  worker -.->|"separate Git remediation adapter"| git
  a -.-> telemetry
  b -.-> telemetry
  worker -.-> telemetry
  telemetry -.->|"OTLP HTTP traces, logs, metrics"| collector
  collector -.->|"OTLP"| tempo
  collector -.->|"OTLP HTTP"| loki
  prom -.->|"scrape Collector exporter"| collector
  grafana -.-> prom
  grafana -.-> loki
  grafana -.-> tempo
```

API A and B use the same application service and SQLite volume. The worker is a
separate process, so queued action execution is not performed in an HTTP handler.
Incident creation collects the selected fixture/live ports before domain
analysis; `observations.collect` replaces the selected signal with queried
records and retains query provenance/gaps. `tests/test_live_investigation.py`
checks that configuration changes the decision inputs. Initial collection and
analysis run synchronously in the application. A separate `run-agent` command
queues bounded investigation through the worker. That path constructs adapters,
invokes typed tools, persists each step and reloads operator controls before
dispatch. Its tool sequence is explicitly orchestrated; the reasoning adapter
provides a recovery comparison inside the proposal step. Human questions pause
the chain; a later command resumes with retained trajectory and budgets. L2/L3
diagnostic refresh is separately scoped from remediation. The core `Pipeline`
uses typed `StageResult` values, requiring a recorded reason for a stopped stage.

`stack/docker-compose.platform.yml` provides API A, API B, worker, nginx and the
shared volume. `stack/docker-compose.yml` provides Collector, Prometheus, Loki,
Tempo and Grafana. Use their composed deployment on a common Compose network to
resolve `otel-collector`; starting the platform file alone does not create that
service. `stack/lb/platform.conf` uses passive upstream failures. Docker health
checks probe readiness, but nginx does not poll those readiness endpoints. A
stopped instance is discovered through failed requests and the configured passive
timeout, rather than an asserted active health-check interval.

## Code and dependency direction

| Boundary | Implemented responsibility |
| --- | --- |
| `starter/core/` | Pure SLO, incident lifecycle, impact, advanced attribution, bounded agent, learning and Git saga state/policy |
| `starter/core/ports.py` | Domain-owned structural contracts for metrics, logs, traces, changes, reasoning, remediation, notification, audit, clock and incident commands |
| `starter/adapters.py` | Fixture/live query strategies, normalization, bounded HTTP, correlation, rules/LLM/fault reasoning and notifications |
| `starter/agent_runner.py` | Worker investigation composition, typed query/proposal/action tools, persisted steps and live controls |
| `starter/observations.py`, `starter/budgets.py` | Selected live collection/provenance and durable budget observations scoped by stream |
| `starter/hosted_integrations.py`, `starter/hosted_worker.py` | Real GitHub/Actions/Argo ports and leased provider dispatch outside database locks |
| `starter/git_remediation.py` | Simulated cluster and real local Git object/branch operations; local PR-request artifacts |
| `starter/application.py` | Fixture composition, command validation, shared-store transactions and queued simulated action dispatch |
| `starter/store.py` | SQLite event snapshots, read projection, command deduplication, outbox and effect ledger |
| `starter/server.py`, `starter/worker.py` | HTTP driving adapter/UI and independently startable action consumer |
| `starter/platform_health.py` | Own signal adapter, SLO/dead-man state, alert evaluator and Prometheus text |
| `starter/dependency_health.py`, `starter/notifications.py` | Background readiness probes and durable local notification receipts/optional bounded HTTP delivery |

Compatibility modules in `starter/` preserve existing imports while domain code
lives under `core/`. The AST test in `tests/test_architecture.py` rejects listed
transport/database/adapter imports in core; structural protocols do not by
themselves prove that every production call site uses dependency injection.

`build_adapters(config, fixture)` switches metrics/logs/traces/changes independently
between `fixture` and `live` using configuration. Reasoning switches between
`rules`, `llm` and `fault`. Returned query results carry records, actual backend
query URLs and gaps. Fixture selectors intentionally support a subset of backend
query syntax, and the live change endpoint is a local aggregation contract, not
four vendor integrations. See `tests/test_adapters.py` and `tests/test_saga.py` for
executable contracts. Both initial collection and queued `run-agent` use selected
ports; a successful factory swap alone is not a live deployment demonstration.
The recorded local pipeline proof queries all three real backends.

## Incident lifecycle, domain events and the read side

The incident is the aggregate. Its status follows the Section 9 state machine.

- **State pattern.** [`core/lifecycle.py`](../starter/core/lifecycle.py) has one
  class per status. Each class lists its allowed next statuses, the semantic
  event it raises on entry, and any guard. For example, RESOLVED needs a recorded
  verification and a closure record, and PLANNING → VERIFYING needs an executed
  action. `move()` is the only way to change status. Each call appends a
  transition record and pending domain events to the report.
- **Persistence choke point.** `Store.save()` refuses a report whose `state`
  differs from its recorded lifecycle status. This means a status cannot be set
  outside the state machine. Pending events are drained and published inside the
  same SQLite transaction as the snapshot.
- **Observer.** [`core/events.py`](../starter/core/events.py) defines the
  Section 9 event names and an `EventBus`. The store subscribes two handlers:
  - the audit projection, which writes the `domain_events` table;
  - the notifier, which writes one outbox row per saved change.

  A new subscriber needs no change to any publisher (see
  `tests/test_lifecycle.py`).
- **Refusals are events.** A refused command records `action_refused` or
  `closure_refused` without changing the incident.
- **CQRS read side.** `domain_history()` returns the typed events.
  `lifecycle_view()` rebuilds the status by folding `status_changed` events
  through the same state machine and reports whether the rebuilt status matches
  the stored one.

Section 9 lists the main forward path. These extra transitions are allowed and
documented in `EXTENSIONS`, each with a reason:

| From | To | Reason |
|---|---|---|
| PLANNING | VERIFYING | Re-observe an action that already ran |
| AWAITING_APPROVAL, EXECUTING | PLANNING | The plan was edited |
| An early status (DETECTED, ATTRIBUTING, ATTRIBUTED, NEEDS_REVIEW) | ESCALATED | Escalated early |
| AWAITING_APPROVAL | ESCALATED | Approval timed out |
| ATTRIBUTED, PLANNING | NEEDS_REVIEW | Corrected attribution |

Older stored names map onto the Section 9 set when a report is loaded:

| Old name | Section 9 status |
|---|---|
| OBSERVED | DETECTED |
| APPROVED | EXECUTING |
| AWAITING_VERIFICATION, READY_TO_CLOSE | VERIFYING |
| CLOSED | RESOLVED |
| REJECTED | NEEDS_REVIEW |

Evidence files recorded before this change use the old names. The Git saga keeps
its own statuses. `align_incident()` in [`core/saga.py`](../starter/core/saga.py)
moves the incident along with the saga, one legal step at a time.

The recovery ladder ([`core/ladder.py`](../starter/core/ladder.py)) gives every
incident an ordered plan, using these steps in order:

1. retry with backoff
2. refresh
3. circuit break
4. fall back
5. roll back
6. quarantine
7. escalate

Each step carries an idempotency class, a reversibility assessment and a blast
radius. Only idempotent, reversible steps that no safety check holds are
auto-eligible. Restarting the failing service is never proposed.

A rollback runs through the attributed-change proposal. Other steps run through
the ladder executor in the same module, using these commands:

1. `plan-step` selects a step. An operator may do this.
2. `approve` or `reject` decides on it. A lead must do this, and approval is
   bound to the step's digest.
3. `execute` is queued and applied once by the worker. A replay records
   `action_replayed`.
4. `verify` checks two things separately: that the step's effect is observed
   (cause removed), and that burn is at or under 1 (symptom resolved).
5. `close` records the budget consumed and resolves the incident.

`undo-step` applies the step's compensation and returns the incident to
PLANNING. Each attempt has its own digest, so a re-run after an undo is a new
effect.

Each executor has a precondition check, a snapshot of the state before the
step, an effect and a compensation. The snapshot is read from the incident's
recorded mesh context.

| Step | Example | Precondition | Effect (simulated) | Cause removed when |
|---|---|---|---|---|
| quarantine `remove_pod_from_endpoints` | E | One evidenced pod, replica evidence, the pod is in the serving set, a healthy peer remains | Pod removed from endpoints | `quarantined_pod_requests` is 0 |
| fall back `shift_canary_weight_to_stable` | B | Canary failure evidence and exactly one active canary route matching the target, with weight above 0 | Canary weight set to 0 | `canary_requests` is 0 |
| circuit break `reduce_retry_budget` | D | Measured retry amplification and an active retry budget | Retry attempts set to 0 | `retried_requests` is 0 |

The plan now takes the fall-back target from the canary evidence and the
circuit-break target from the attributed retry change, instead of fixed names.
Escalation and steps without an executor stay recommendations, and `plan-step`
refuses them by name. Severity uses
the Section 3 labels (SEV-1, SEV-2, SEV-3, UNATTRIBUTED) and records a reason
(`core/impact.py`).

## Persistence and safety limits

The store writes a snapshot projection, its typed domain events and its outbox
notification in one transaction. Snapshot replay (`/incidents/{id}/replay`)
selects successive stored snapshots. The lifecycle status is also rebuilt from
domain events, but the rest of the report is not event-sourced.
Command-key reuse checks a canonical digest, returning the original result or
refusing different arguments. Action queue insertion and incident history commit
together. For simulated effects, the worker records the effect and delivery in
the same SQLite transaction. This proves a local atomic boundary; an external
Git, network or Kubernetes operation cannot become atomic merely by placing its
result in SQLite. External adapters need their own idempotent/reconciliation
contracts. Git plan/open-PR commands dispatch through the outbox; operator
checkpoints bind approval, CI and sync to the exact revision. Local Git execution
and undo persist fsynced intent records and recover a matching commit after a
process interruption. A branch differing from the recorded intent is held
for review. Compensation of an already synced cluster action remains `HELD`
until a separately approved Git rollback; a held result is not completed recovery.

Outbox agent leases fence expired owners, and queued restoration/follow-up
actions retain their exact plan digests. Notifications commit local receipts
with acknowledgement, while optional HTTP sinks receive the stable event
idempotency key. A remote sink must honor that key to deduplicate an ambiguous
network retry. The CLI uses the shared command/effect path for saved decisions
and can dispatch the local worker path immediately for compatibility.

SQLite serializes writers and is suitable for two local processes sharing one
local filesystem. It is not database replication or host-level high availability.
Readiness checks the state store and worker heartbeat and reports dependency
mode. Background probes check only configured live ports with shared request
budgets; fixture/rules dependencies retain prior or unknown availability. Status
reads never renew the worker heartbeat. Alert history records state transitions,
using the latest explicit signal observation rather than all historical burns.
Losing the database prevents safe writes and database-backed incident reads.

## Decisions and remaining evidence

- [ADR 001: GitOps remediation saga](adr/001-gitops-saga.md)
- [ADR 002: guardrails outside the model](adr/002-external-guardrails.md)
- [ADR 003: pure core and ports](adr/003-core-and-ports.md)
- [ADR 004: shared SQLite journal and outbox](adr/004-shared-store-outbox.md)
- [ADR 005: missing telemetry and explicit SLI scope](adr/005-telemetry-and-sli-scope.md)

Measured local evidence is retained in these files:

| Evidence | What it establishes | Limits |
| --- | --- | --- |
| [Deployment](evidence/deployment.json) | Two serving APIs, a killed API/worker, replay, one effect and matching event reconstruction | Check its recorded endpoint/time; an older run used host port 8080, current host port is 8088 |
| [Collector pipeline](PIPELINE_EVIDENCE.md) | Three real backend queries, propagation/sampler/exemplar fault consequences and a measured 90-second Collector outage | Synthetic telemetry and checker-local resumability; not a production workload |
| [Model comparison](evidence/model-run.json) | A validated Qwen2.5 0.5B response, 18.537 seconds, recorded input/output | One local call; no accuracy benchmark |
| [Agent with real model](evidence/agent-real-model.json) | Recorded LLM comparison inside the persisted agent trajectory | Agent ends `NEEDS_REVIEW` after seven steps; no action executed |
| [Resilience](evidence/resilience.json) | Actual worker/Collector/Ollama kills, preserved model input, one queued effect and three alerts firing/clearing | Page burn and controller reversion explicitly injected; no real controller reversal claimed |

Remaining limits include local role labels rather than production IAM, local
offline PR/CI/sync confirmations alongside the measured hosted-provider path, and
held sync rollback pending separate approval.
The supplied J seed has no observed overflow peak and only successful traces;
that case abstains, while controlled tests exercise the overflow mechanism.
Unavailable organizer truth leaves calibration unmeasured. The store does not
contain a complete 30-day workload history, and budget coverage is labelled.
