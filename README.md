# CHA-BAGAN OPS AI

An AI-assisted incident commander for payment-service failures, built for the
AI Builders Hackathon 2026. Kolapata Pay is the fictional payments company used
to demonstrate the system.

The current implementation is a local Python CLI. It measures customer impact,
links failures to configuration evidence, compares recovery options, records
human decisions, simulates remediation, verifies recovery and preserves an
incident audit trail.

## Implemented workflows

| Scenario | Demonstrated behavior |
|---|---|
| Corrected A | 4,260 failures / 30,000 requests, 142x five-minute burn, evidence-linked pool attribution and approval-held restoration |
| Corrected B | Excluding 4,242 canary requests leaves 18 failures / 25,758 requests and approximately 0.7x burn |
| Corrected F | Human-recency and emergency holds, approval or rejection, simulated rollback, verification and human closure |
| Advanced M | Recorded rollback replay, persistent failures, separately approved load shedding, undo and fresh verification before closure |

Recovery reasoning compares rollback, load shedding and manual review. The
default rules adapter uses scenario-specific explanations and explicitly cites
approval holds. An optional Ollama adapter validates structured output, allowed
actions and evidence references. Invalid or unavailable responses are recorded
for review with a rules fallback.

## Quick start

Use Python 3.10 or newer. From the repository root:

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

Python and PyYAML are sufficient for the default workflow. Docker is needed for
the optional monitoring stack, and an installed Ollama model is needed for
model-backed reasoning.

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

The report enters AWAITING_VERIFICATION. Closure requires successful recovery
verification and a separate human decision. History records actors, rationales,
evidence, plan digests and state transitions. Repeated action execution produces
no additional simulated effect.

See the [workflow guide](starter/README.md) for rejection, observation files,
Prometheus verification, M load shedding, undo, expiry and model configuration.

## Technology

| Component | Implementation |
|---|---|
| Incident logic and CLI | Python |
| Persistence | SQLite |
| Configuration | YAML with PyYAML |
| Reasoning | Deterministic rules and optional Ollama HTTP adapter |
| Recovery verification | Prometheus HTTP adapter |
| Demo telemetry | Python synthetic metrics exporter |
| Supplied monitoring stack | OpenTelemetry Collector, Prometheus, Loki, Tempo and Grafana |
| Tests | Python unittest |
| Local monitoring deployment | Docker Compose |

Configuration templates live in [starter/config/](starter/config/).
Monitoring startup instructions are in the [stack guide](stack/README.md) and
the [workflow guide](starter/README.md).

## Tests and CI

Run the complete application suite from the repository root:

```bash
python -m unittest discover -s tests -p 'test_*.py'
```

The current suite contains 40 tests covering A/B/F/M, persistence, approvals,
duplicate execution, load-shedding undo and expiry, verification, closure,
reasoning and model-failure handling. Adapter tests use local HTTP test servers
or controlled responses and run without Docker or Ollama.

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
| starter/scenario_a.py | Shared CLI for A, B, F and M |
| starter/scenario_m.py | M investigation and recorded-history verification |
| starter/load_shedding.py | Follow-up planning, approval, simulation, undo and expiry |
| starter/live_verification.py | Prometheus verification adapter |
| starter/telemetry_demo.py | Synthetic telemetry exporter |
| starter/reasoning.py | Evidence-linked rules and Ollama comparisons |
| starter/config/ | SLO, safety and reasoning configuration |
| tests/test_*.py | Application regression tests |
| fixtures/ | Supplied baseline, corrected, advanced and model-fault data |
| stack/ | Local monitoring services and infrastructure templates |
| tools/ | Supplied fixture generation, validation and replay tools |
| statement/ | Original hackathon statement |
| docs/ | Fixture format, suggested API and submission instructions |

Local incident databases, .env, generated observation data and the virtual
environment are excluded from Git. A fresh clone creates its own demo reports.

## Current scope and limitations

This implementation covers a subset of the full R1-R17 challenge and builds on
the organizer's starter material. Full requirements and corrected readings are
in the [problem statement](statement/CHA-BAGAN-OPS-AI-statement.pdf).

Remediation and admission policies are report-local simulations. Healthy demo
counters do not establish that a simulated policy caused recovery. Five-minute
baseline fixtures cannot establish longer-window paging conditions.

A real Ollama run, the complete bounded agent loop, operator UI, Git-native
remediation and the required deployment architecture remain unfinished.
Load-shedding expiry is reconciled on subsequent CLI access. A background expiry
worker and authenticated operator identities remain future work.
