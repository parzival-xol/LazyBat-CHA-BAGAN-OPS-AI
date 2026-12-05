# CHA-BAGAN OPS AI

An AI-assisted incident commander for payment-service failures, built for the
AI Builders Hackathon 2026. Kolapata Pay is the fictional payments company used
to demonstrate the system.

The implementation includes a local Python CLI, an operator HTTP UI/API, two
API instances behind nginx and a separate action/analysis worker. It measures customer impact,
links failures to configuration evidence, compares recovery options, records
human decisions, simulates remediation, verifies recovery and preserves an
incident audit trail. The separate [connected frontend](docs/FRONTEND.md) runs on
[port 5173](http://127.0.0.1:5173), with real incident data, durable commands
and cached read-only behavior during an API outage.

Start with the [running guide](docs/RUNNING.md) for the current Docker endpoint
(`http://127.0.0.1:8088`), model setup, operator flow and reproduction commands.
See the [requirement evidence checklist](docs/REQUIREMENT_EVIDENCE.md),
[C4 architecture diagrams](docs/ARCHITECTURE.md) and
[five architecture decisions](docs/ARCHITECTURE.md#decisions-and-remaining-evidence)
for implementation boundaries and measured versus simulated evidence.

## Implemented workflows

| Scenario | Demonstrated behavior |
|---|---|
| Corrected A | 4,260 failures / 30,000 requests, 142x five-minute burn, evidence-linked pool attribution and approval-held restoration |
| Corrected B | Excluding 4,242 canary requests leaves 18 failures / 25,758 requests and approximately 0.7x burn |
| Corrected F | Human-recency and emergency holds, approval or rejection, simulated rollback, verification and human closure |
| Advanced M | Recorded rollback replay, persistent failures, separately approved load shedding, undo and fresh verification before closure |
| Remaining A–R workflows | Shared impact/mechanism analysis, multi-window SLOs, controller/safety holds, query gaps and explicit abstention; [scenario evidence](docs/evidence/scenarios.json) and [tests](docs/REQUIREMENT_EVIDENCE.md) show individual outcomes |

Recovery reasoning compares rollback, load shedding and manual review. The
default rules adapter uses evidence-supported explanations and explicitly cites
approval holds. An optional Ollama adapter validates structured output, allowed
actions and evidence references. Invalid or unavailable responses are recorded
for review with a rules fallback.

The submission was verified from an independent clean checkout. See the [clean-checkout verification](docs/evidence/submission-verification.json) and [judging audit](docs/JUDGING_VERIFICATION.md) for the tested workflow and remaining evidence limits.

## Quick start

Use Python 3.12 or newer (the pinned container/CI runtime). From the repository root:

```bash
python -m venv .venv
```

Activate the environment in Git Bash:

```bash
source .venv/Scripts/activate
```

For PowerShell, use `./.venv/Scripts/Activate.ps1`. For Linux or macOS, use
`source .venv/bin/activate`.

```bash
python -m pip install -r starter/requirements.txt
python starter/scenario_a.py A
python starter/scenario_a.py B
python starter/scenario_a.py F
python starter/scenario_a.py M
```

Each investigation prints JSON and saves a report with a report_id in its
scenario-specific SQLite database. Reopen the latest F report with:

```bash
python starter/scenario_a.py F --show
```

The CLI fixture workflow runs without Docker. Docker is needed for the complete
local deployment and real monitoring-stack checks; an installed Ollama model is
needed for model-backed reasoning. The [running guide](docs/RUNNING.md) starts
the combined stack and the optional AI profile.

## Approval and simulated recovery

This PowerShell example creates a new F report and records approval before
executing a simulated rollback:

```powershell
$incident = python starter/scenario_a.py F | ConvertFrom-Json
$reportId = $incident.report_id
python starter/scenario_a.py F --analyze --report-id $reportId --actor "team-lead" --reason "Compare recovery options"
python starter/scenario_a.py F --approve --report-id $reportId --actor "team-lead" --reason "Reviewed emergency change and database risk"
python starter/scenario_a.py F --execute --report-id $reportId --actor "team-lead" --reason "Apply approved rollback in simulation"
python starter/scenario_a.py F --show --report-id $reportId
```

The report enters VERIFYING. Closure (RESOLVED) requires a recorded successful
recovery verification and a separate human decision. History records actors, rationales,
evidence, plan digests and state transitions. Repeated action execution produces
no additional simulated effect.

See the [workflow guide](starter/README.md) for rejection, observation files,
Prometheus verification, M load shedding, undo, expiry and model configuration.

## Incident lifecycle and decision history

Every incident follows the Section 9 status set: DETECTED, ATTRIBUTING,
ATTRIBUTED, NEEDS_REVIEW, PLANNING, AWAITING_APPROVAL, EXECUTING, VERIFYING,
RESOLVED and ESCALATED. The state machine in
[`starter/core/lifecycle.py`](starter/core/lifecycle.py) is the only code that
changes an incident's status. The store refuses to save a status set any other
way. Each transition, and each refused command, is recorded as a typed domain
event (incident_detected, cause_attributed, plan_proposed, action_executed,
action_replayed, action_refused, recovery_verified, incident_resolved and the
others in Section 9).

| Situation | Status change |
|---|---|
| Failed verification | VERIFYING → PLANNING (a new plan or a fresh observation follows) |
| Escalated incident taken back by a lead | ESCALATED → PLANNING with the `resume` command; the escalation reason is kept |
| Errors return after closure | RESOLVED → ATTRIBUTING with the `reopen` command; the closure record is kept |
| A new incident matches a closed one | It is linked as a recurrence |

Read the history with `GET /incidents/{id}/events` (or `/history/{id}`) and the
lifecycle, rebuilt from those events, with `GET /incidents/{id}/lifecycle`.
Non-rollback ladder steps run through `plan-step`, `approve`, `execute`, `verify`
and `close`, with `undo-step` to reverse them. These steps run end to end in
simulation:

- quarantine of a crash-looping replica (scenario E);
- fall back from a failing canary (scenario B);
- circuit break of amplifying retries (scenario D).
Each incident also carries a recovery-ladder plan (least to most invasive) and a
Section 3 severity label: SEV-1, SEV-2, SEV-3 or UNATTRIBUTED.

### Demo roles

Roles are labels sent with each command, not authentication.

| Role | May do |
|---|---|
| `operator` | Investigate, run the agent, execute an approved plan, record verification, recompute the indicator, edit plans and correct attribution |
| `team-lead`, `service-owner` | Everything an operator may do, plus approve, reject, change autonomy controls, resume an escalated incident and reopen a resolved one |

### Resetting demo data

Each CLI scenario writes `scenario-<letter>.sqlite3` in the folder where you run
it, unless you pass `--db`. To start again, delete those files (and any `--db`
file you named). The Docker deployment keeps its database in the
`platform-data` volume. To clear it, stop the stack and remove that volume:
`docker compose -f stack/docker-compose.platform.yml down -v`. Fixture data in
`fixtures/` is read-only and is never modified, so the next run starts from the
same inputs.

## Technology

| Component | Implementation |
|---|---|
| Incident logic and CLI | Python |
| Operator interface and availability | Python HTTP UI/API, two instances behind nginx, separate worker |
| Persistence | SQLite |
| Configuration | YAML with PyYAML |
| Reasoning | Deterministic rules and optional Ollama HTTP adapter |
| Recovery verification | Prometheus HTTP adapter |
| Demo telemetry | Python synthetic metrics exporter |
| Supplied monitoring stack | OpenTelemetry Collector, Prometheus, Loki, Tempo and Grafana |
| Tests | Python unittest |
| Local monitoring deployment | Docker Compose |
| Separate `FrontEnd` integration | Connected API data/commands; build, transport/polling tests and browser lifecycle/outage checks |

Configuration templates live in [starter/config/](starter/config/).
Monitoring startup instructions are in the [stack guide](stack/README.md) and
the [workflow guide](starter/README.md).

## Tests and CI

Run the complete application suite from the repository root:

```bash
python -m unittest discover -s tests -p 'test_*.py'
```

The suite covers A–R behavior, SLO arithmetic, live-port contracts, persistence,
approvals, duplicate execution, leases, load-shedding undo/expiry, verification,
closure, guardrails, learning, Git crash recovery and dependency health. Adapter
tests use local HTTP servers or controlled responses without requiring Docker or
Ollama; they need localhost socket access. Real deployment, Collector and model
evidence is linked in the [checklist](docs/REQUIREMENT_EVIDENCE.md), separately
from unit-test results.

Validate the supplied fixture data separately:

```bash
python tools/check_fixtures.py
python tests/check_cases.py
```

[GitHub Actions](.github/workflows/fixtures.yml) runs on pushes and pull requests.
It installs the dependencies, runs the application tests, checks fixture
consistency and verifies deterministic fixture regeneration.

## Repository layout

| Path | Contents |
|---|---|
| starter/scenario_a.py | Shared CLI for A–R |
| starter/core/ | Pure domain arithmetic, lifecycle, typed pipeline, guardrails, learning and Git saga |
| starter/application.py, server.py, worker.py | Shared command service, operator HTTP UI/API and queued dispatch |
| starter/adapters.py, observations.py | Configurable fixture/live ports and collected evidence provenance |
| starter/scenario_m.py | M investigation and recorded-history verification |
| starter/load_shedding.py | Follow-up planning, approval, simulation, undo and expiry |
| starter/live_verification.py | Prometheus verification adapter |
| starter/telemetry_demo.py | Synthetic telemetry exporter |
| starter/reasoning.py | Evidence-linked rules and Ollama comparisons |
| starter/config/ | SLO, safety and reasoning configuration |
| tests/test_*.py | Application regression tests |
| fixtures/ | Supplied baseline, corrected, advanced and model-fault data |
| stack/ | Local monitoring services, two APIs, worker, nginx and optional Ollama |
| tools/ | Supplied fixture generation, validation and replay tools |
| statement/ | Original hackathon statement |
| docs/ | Running guide, C4/ADRs, contracts, requirement checklist and recorded evidence |

Local incident databases, .env, generated observation data and the virtual
environment are excluded from Git. A fresh clone creates its own demo reports.

## Current scope and limitations

This implementation builds on the organizer's starter material (the problem
statement, fixtures, the monitoring stack under `stack/` and the starter
skeleton) and supplies local implementations/tests across R1–R17. Third-party
software is used through its published packages and images: PyYAML, React, Vite,
Tailwind CSS, Recharts, lucide-react, nginx, OpenTelemetry Collector,
Prometheus, Loki, Tempo, Grafana and Ollama, each under its own licence. The [checklist](docs/REQUIREMENT_EVIDENCE.md)
records evidence and limits per requirement; it is not production certification
or organizer acceptance. Full requirements and corrected readings are
in the [problem statement](statement/CHA-BAGAN-OPS-AI-statement.pdf).

Remediation and admission policies are report-local simulations. Healthy demo
counters do not establish that a simulated policy caused recovery. Five-minute
baseline fixtures cannot establish longer-window paging conditions.

Measured local records now include a validated Ollama comparison, a persisted
bounded-agent run ending in review without action, two-instance failover and
worker/Collector/model interruption. The pipeline evidence includes real backend
queries and a 90-second Collector outage. Page/controller alert conditions in
the resilience proof are explicitly injected.

[Real GitHub/Actions/Argo integration](docs/REAL_INTEGRATIONS.md) is now verified
through a closed incident: hosted PR, successful exact-head CI, actual merge and
controller sync, then13,258 real HTTP requests with zero errors over five minutes.
The explicit operator decision is recorded as an authenticated application-approval
status, not a native PR review. Offline adapters remain for fixture tests.
A synced rollback still requires a separately approved compensating Git change. Roles are local labels, not production IAM;
SQLite is single-host storage. Budget coverage is partial, organizer calibration
truth is unavailable, and supplied J's inconsistent no-overflow evidence causes
abstention. Frontend connection/browser validation is recorded in [frontend evidence](docs/evidence/frontend.json).
