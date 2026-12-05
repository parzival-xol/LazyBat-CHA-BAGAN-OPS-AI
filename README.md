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

### AI approach

Recovery reasoning compares rollback, load shedding and manual review. The
default rules adapter uses evidence-supported explanations and explicitly cites
approval holds. An optional Ollama adapter validates structured output, allowed
actions and evidence references. Invalid or unavailable responses are recorded
for review with a rules fallback. To run the Docker app with the local
Qwen2.5 0.5B model, set `OPS_CONFIG=starter/config/platform-ai.yaml`; see
[Use the local model in the app](docs/RUNNING.md#use-the-local-model-in-the-app).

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
Section 8 severity label: SEV-1, SEV-2, SEV-3 or UNATTRIBUTED, with the reason.

### Demo roles

Roles are labels sent with each command, not authentication. Anyone can pick
any role; there is no login.

| Role (API / CLI `--role`) | Frontend role menu | May do |
|---|---|---|
| `viewer` | not in the menu (API and CLI only) | Read incidents, history and health. Every command is refused. |
| `operator` | SRE / Operator | Create and investigate incidents, run the agent, execute an approved plan, record verification, recompute the indicator, edit plans and correct attribution |
| `team-lead` | Team lead | Everything an operator may do, plus approve, reject, change autonomy controls and the kill switch, resume an escalated incident and reopen a resolved one |
| `service-owner` | Service owner | The same rights as `team-lead` |

The CLI defaults to `--role team-lead`. A suggested demo cast: `demo-operator`
(operator) investigates and executes, `demo-lead` (team-lead) approves, rejects
and closes. Every command also needs an actor name and a reason, which are
recorded in the incident history.

### Resetting and seeding demo data

**Reset the CLI data.** Each CLI scenario writes `scenario-<name>.sqlite3` (for
example `scenario-f.sqlite3`) in the folder where you run it, unless you pass
`--db`. Delete those files, and any `--db` file you named, to start again:

```bash
rm -f scenario-*.sqlite3
```

**Reset the Docker deployment.** Incidents live in the `stack_platform-data`
volume. Stop the stack, remove only that volume, and start again:

```bash
docker compose -p stack -f stack/docker-compose.yml -f stack/docker-compose.platform.yml down
docker volume rm stack_platform-data
docker compose -p stack -f stack/docker-compose.yml -f stack/docker-compose.platform.yml --profile ai up -d --build
```

Do not use `down -v` here: it also deletes `stack_ollama-data`, so the model
would have to be downloaded again.

**Seed demo incidents.** A fresh database is empty. Create the baseline
incidents from the CLI:

```bash
for s in A B C D E F G H; do python starter/scenario_a.py $s > /dev/null; done
```

Or, against the running Docker stack:

```bash
for s in A B C D E F G H; do
  curl -s -X POST http://127.0.0.1:8088/incidents -H 'Content-Type: application/json' -d "{\"scenario\":\"$s\"}" > /dev/null
done
```

Use any name from `GET /scenarios` (A–R and the variants) in place of the letters.

**Regenerate the fixtures.** The application reads `fixtures/`, which is never
changed at runtime. The shipped data uses seed 20261203. To try another seed, as
judges may, regenerate it in place, run the scenarios, then restore the shipped
data:

```bash
python tools/make_fixtures.py --seed 7
python tools/make_fixtures.py --seed 7 --verified-advanced
git restore fixtures
```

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

## Credits and reused resources

**Organizer material.** These come from the hackathon organizers' starter
repository: the problem statement (`statement/`), the fixtures and their
generator (`fixtures/`, `tools/make_fixtures.py`), the monitoring stack
(`stack/docker-compose.yml` with the Collector, Prometheus, Loki, Tempo and
Grafana configuration and fault injectors), and the starter skeleton
(`starter/demo.py`, `starter/load_fixture.py` and the `starter/config/*.example.yaml`
templates). The incident logic, operator UI and API, worker, platform compose
files, tests and documentation are the team's own work, built on top of it.

**Python packages.** [PyYAML](https://pyyaml.org/) (MIT). Everything else uses
the Python standard library.

**Frontend packages.** [React](https://react.dev/) and React DOM (MIT),
[React Router](https://reactrouter.com/) (MIT), [Recharts](https://recharts.org/)
(MIT), [lucide-react](https://lucide.dev/) icons (ISC), and for building:
[Vite](https://vitejs.dev/) with its React plugin, [TypeScript](https://www.typescriptlang.org/),
[Tailwind CSS](https://tailwindcss.com/), PostCSS and Autoprefixer (all MIT, TypeScript Apache-2.0).

**Fonts and images.** The [Rubik](https://fonts.google.com/specimen/Rubik) font
is loaded from Google Fonts (SIL Open Font License). The woven-grid background
was generated with [Book of Shapes](https://bookofshapes.com/); its licence is in
[FrontEnd/public/backgrounds/LICENSE.txt](FrontEnd/public/backgrounds/LICENSE.txt).

**Container images and services.** nginx, Ollama, OpenTelemetry Collector
(contrib), Prometheus, Grafana Loki, Grafana Tempo and Grafana, used as
published images under their own licences. The optional local model is
[Qwen2.5 0.5B](https://ollama.com/library/qwen2.5), pulled through Ollama.

**Development tools.** Ruff for linting, GitHub Actions for CI. AI coding
assistants were used during development; every change was reviewed and tested
by the team.

## Current scope and limitations

The [checklist](docs/REQUIREMENT_EVIDENCE.md)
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
controller sync, then 13,258 real HTTP requests with zero errors over five minutes.
The explicit operator decision is recorded as an authenticated application-approval
status, not a native PR review. Offline adapters remain for fixture tests.
A synced rollback still requires a separately approved compensating Git change. Roles are local labels, not production IAM;
SQLite is single-host storage. Budget coverage is partial, organizer calibration
truth is unavailable, and supplied J's inconsistent no-overflow evidence causes
abstention. Frontend connection/browser validation is recorded in [frontend evidence](docs/evidence/frontend.json).
