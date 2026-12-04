# Starter kit

## Compare recovery options with a reasoning adapter

Run a fresh F investigation and compare its recovery options:

```powershell
$incident = python starter/scenario_a.py F | ConvertFrom-Json
$reportId = $incident.report_id
python starter/scenario_a.py F --analyze --report-id $reportId --actor "team-lead" --reason "Compare recovery options"
$review = python starter/scenario_a.py F --show --report-id $reportId | ConvertFrom-Json
$review.reasoning.comparison | ConvertTo-Json -Depth 10
python tests/test_reasoning.py
```

The default rules adapter compares rollback, load_shedding and manual_review.
F's recent emergency change leads to manual_review. A verified M incident with
persistent failures and an unexecuted follow-up makes load shedding eligible for
consideration. A closed incident supports retrospective analysis and recommends
manual review. Analysis appends an audit event and saves its input, comparison,
evidence references and duration. It does not approve or execute an action.

Explanations reflect the saved lifecycle and verification result. Before F's
rollback, the comparison names the proposed 20-to-200 connection restoration and
10-to-1024 queue restoration. rollback and manual_review explicitly cite
approval_hold:0 and approval_hold:1. Their evidence records contain guard,
reason, principal, change age, commit and whether the hold remains active.
Inspect those records in PowerShell:

```powershell
$review.reasoning.input.evidence.'approval_hold:0' | ConvertTo-Json
$review.reasoning.input.evidence.'approval_hold:1' | ConvertTo-Json
$review.reasoning.adapter
```

Expected adapter is rules. Approving a report marks its original holds historical
in subsequent analyses. M's failed post-rollback verification explains why load
shedding is considered and cites verification:latest and follow_up. A rejected,
undone or expired follow-up is unavailable. Closed incidents receive retrospective
explanations. Active hold citations are enforced for model output too.
Previously saved comparisons are historical snapshots. Rerun --analyze to save
the updated explanation and a new audit entry. Run python tests/test_reasoning.py
before choosing a model.

The existing agent.example.yaml config selects the reasoning adapter. Use
--agent-config PATH to load a copy. For the model path, install and start Ollama,
install a model appropriate for your machine and identify it with ollama list.
Then replace YOUR_INSTALLED_MODEL with that exact name:

```powershell
ollama list
python starter/scenario_a.py F --analyze --report-id $reportId --model YOUR_INSTALLED_MODEL --actor "team-lead" --reason "Review local model recovery comparison"
```

--model selects the llm adapter for this invocation. --ollama-url can override
the configured endpoint, which defaults to http://localhost:11434.
The adapter uses POST /api/chat with stream=false and format=json, following
the [Ollama chat API](https://docs.ollama.com/api/chat).
Analysis sends the saved evidence to the configured endpoint.

Each model call is bounded by the configured timeout (at most 60 seconds), one
request and a response-size limit. Code validates the JSON structure, action
allowlist, current action eligibility and all evidence IDs. Extra fields, invented
references and unavailable recommendations are refused. Logs and change text are
passed as untrusted evidence. This validation checks references and structure;
operators still assess the model's interpretation of the evidence.

Invalid or unavailable model responses are recorded with status NEEDS_REVIEW,
the rejected response or error, preserved input and a rules fallback. The stored
incident lifecycle and approvals are unaffected by reasoning output.
reasoning.adapter: rules remains the default. This is a single comparison step;
the broader autonomous tool loop and the fixture-based R fault adapter remain
future work. Tests use controlled model responses and require no installed model.

## Scenario M — restoration succeeds while failures continue

Run from pset_final in PowerShell. This path uses the supplied advanced fixture
directly and requires no Docker stack or manually created healthy observations:

```powershell
$incident = python starter/scenario_a.py M | ConvertFrom-Json
$reportId = $incident.report_id
$incident | Select-Object report_id, state, reason
python starter/scenario_a.py M --approve --report-id $reportId --actor "team-lead" --reason "Reviewed the recorded pool-restoration plan"
python starter/scenario_a.py M --execute --report-id $reportId --actor "team-lead" --reason "Replay the recorded rollback in simulation"
python starter/scenario_a.py M --verify --fixture-history --report-id $reportId --actor "team-lead" --reason "Check the post-sync counters in Scenario M"
python starter/scenario_a.py M --show --report-id $reportId
python tests/test_scenario_m.py
```

M's history already contains a pool cut, a reversing Git change and a successful
GitOps sync. The first commands approve and simulate a replay of that recorded
restoration. The investigator links the original cut to a pre-rollback
overflow counter, client span and log. It proposes restoring the single changed
connection limit from 20 to 200. M has no pending-request-limit change.

Verification uses the final five minutes of the fixture (01:59–02:04 +06:00),
after its 01:51 sync. In the shipped seed, pending overflow increases by zero,
while ledger 503s increase by 1,649 at the caller and 1,636 at the destination.
These are separate views of downstream traffic and are never added together.
The report records "Cause removed, symptom persists." Configuration restoration
is verified and customer recovery stays false. State remains
AWAITING_VERIFICATION. The audit stores the revert, successful sync, counter
labels, indices, window and increases.

follow_up proposes load_shedding scoped to ledger-service, with state
AWAITING_APPROVAL and executed=false. Its traffic scope, limit, duration and undo
plan require operator decisions. Use --follow-up to target this separate action.

### Plan, approve, execute and undo load shedding

Continue with the same M report ID after fixture verification. These example
settings admit 80% of requests on the charge route for 300 seconds. The remaining
20% would be shed by the simulated admission policy. They are demonstration
settings that an operator explicitly chooses. The policy is restricted to the
existing ledger-service scope. Its undo restores the prior admission policy.

```powershell
python starter/scenario_a.py M --plan-follow-up --report-id $reportId --route /v1/payments/charge --admit-percent 80 --duration-seconds 300 --actor "team-lead" --reason "Review a five-minute admission-control simulation"
python starter/scenario_a.py M --approve --follow-up --report-id $reportId --actor "team-lead" --reason "Approve these scope and admission settings"
python starter/scenario_a.py M --execute --follow-up --report-id $reportId --actor "team-lead" --reason "Apply the approved simulated policy"
python starter/scenario_a.py M --show --report-id $reportId
python starter/scenario_a.py M --undo --report-id $reportId --actor "team-lead" --reason "Restore previous admission policy"
python tests/test_load_shedding.py
```

Plan inputs require an explicit route, admission percentage 1–99 and duration
1–86,400 seconds. The one-day maximum bounds this local demo policy. Editing an
approved plan resets its approval. Use --reject --follow-up to reject a planned
action. Execution requires the follow-up's own approval and checks its plan
digest. Repeating execution returns the existing result without another event.
The plan, operator, rationale, policy and state are saved in the audit trail
inside the same database transaction.

Execution writes report-local simulation state. It does not alter the live
proxy, reject real requests or manufacture healthy counters. EXECUTED and
expires_at describe the temporary policy. Expiry is reconciled on the next CLI
read or action, restoring the prior policy and recording an expiry event.
There is no background expiry worker. --undo restores it immediately and records
UNDONE. No second execution occurs after rejection, undo or expiry.

The incident stays AWAITING_VERIFICATION. M's existing fixture observations
predate this intervention, so --verify --fixture-history is refused afterward.
Fresh file-based or live observations are required. Closure also requires the
temporary policy to be undone or expired and recovery verified afterward.

These commands demonstrate refusal and repeat safety after verification:

```powershell
python starter/scenario_a.py M --close --report-id $reportId --actor "team-lead" --reason "Attempt closure before recovery"
python starter/scenario_a.py M --execute --report-id $reportId --actor "team-lead" --reason "Repeat rollback request"
python -m unittest discover -s tests -p 'test_*.py'
```

Closure exits with an error. Repeat execution returns the saved result without
another rollback event. The fixture lacks a direct retry counter and complete
gateway-edge customer counts. Retry-sustained overload remains a hypothesis,
and the report leaves the customer-wide error rate and burn unknown.

## Verify through the local Prometheus stack

Start Docker Desktop's Linux engine. From pset_final, start or update the stack:

```powershell
docker compose -f stack/docker-compose.yml up -d
docker compose -f stack/docker-compose.yml restart prometheus
$incident = python starter/scenario_a.py F | ConvertFrom-Json
$reportId = $incident.report_id
python starter/scenario_a.py F --approve --report-id $reportId --actor "team-lead" --reason "Reviewed emergency cap and database risk"
python starter/scenario_a.py F --execute --report-id $reportId --actor "team-lead" --reason "Simulate approved rollback"
$reportId
```

In a second PowerShell terminal, also in pset_final, substitute the printed ID:

```powershell
python starter/telemetry_demo.py --report-id 6
```

The exporter binds port 9108 and publishes synthetic counters at 100 requests
per second and 0.06% errors. It reads the saved simulated configuration.
Prometheus scrapes host.docker.internal:9108 every 15 seconds through the added
incident-simulation job. This is a real HTTP scrape/query workflow with synthetic
payment traffic. Its configuration gauges describe the simulated report.
Keep the exporter running and allow at least 5 minutes 30 seconds of scrapes.
Check the incident-simulation job at http://localhost:9090/targets.

Back in the first terminal:

```powershell
python starter/scenario_a.py F --verify --report-id $reportId --prometheus http://localhost:9090 --actor "team-lead" --reason "Reviewed Prometheus recovery window"
python starter/scenario_a.py F --show --report-id $reportId
python starter/scenario_a.py F --close --report-id $reportId --actor "team-lead" --reason "Reviewed live-scraped simulation recovery"
python -m unittest discover -s tests -p 'test_*.py'
```

Expected state after verification is READY_TO_CLOSE, with approximately 0.6x burn.
Rounding of the exporter's integer error counter can slightly change the rate.
The observation mode is live-prometheus. The audit stores the endpoint, PromQL,
returned samples and source timestamps alongside the verification result.
The verification range uses actual UTC time and starts after the execution audit
timestamp. This differs from the file-based simulation timeline.

Create a new report for this workflow. New reports save their exclusion rules.
Existing closed report 4 remains closed. Older reports without saved exclusions
cannot use live verification.

The adapter reads http_requests_total and http_requests_errors_total, with
report_id, service="payments-api", source="gateway-edge", is_canary,
mesh_rejected and attempt_number labels. Both counters must exist for each label
set, including explicit zero error counters. It applies the stored exclusion rules
to numerator and denominator, checks counter resets and requires a full window of
fresh samples. incident_simulated_configuration gauges carry the same scope labels
and a field label for each restored limit. Incompatible metric schemas fail
verification. The advanced fixture backfill and trace/log replay tools alone do
not emit these post-execution, report-scoped metrics.

Missing data, request failures and incomplete windows leave the saved report
unchanged and the command exits with an error. A valid unhealthy window records
failed verification and prevents closure. To demonstrate it, start a separate
report's exporter with --error-rate 0.142 and collect a full window.
Stop the exporter with Ctrl+C. Operator identities remain locally supplied.
Docker stack integration requires a running Docker daemon. The automated tests
exercise the HTTP adapter and CLI through a local Prometheus API test server.

## Run corrected Scenario F

From the repository directory in PowerShell:

```powershell
python -m pip install -r starter/requirements.txt
python starter/scenario_a.py F
python starter/scenario_a.py F --show
python tests/test_scenario_a.py
```

F proposes restoring the connection and pending-request limits, then enters
AWAITING_APPROVAL with executed=false. Its audit_trail records the change
principal, commit, age (22 minutes at the fixture's decision time), evidence IDs,
proposal and both human_recency and emergency_change guards. The report and
audit are saved together in scenario-f.sqlite3. The recorded_at timestamp uses
the actual UTC clock, while decision_time uses the fixture clock for replay.
Each investigation appends a report. --show reads the latest saved report.
### Approve and simulate a rollback

Capture a new report and its ID in PowerShell:

```powershell
$incident = python starter/scenario_a.py F | ConvertFrom-Json
$incident.report_id
python starter/scenario_a.py F --approve --report-id $incident.report_id --actor "team-lead" --reason "Reviewed emergency cap and database risk"
python starter/scenario_a.py F --execute --report-id $incident.report_id --actor "team-lead" --reason "Apply the approved rollback in simulation"
python starter/scenario_a.py F --show --report-id $incident.report_id
```

The state moves from AWAITING_APPROVAL to APPROVED, then to
AWAITING_VERIFICATION. The simulation stores the before values (20 and 10)
and restored configuration (200 and 1024). It verifies those configuration
values and leaves customer recovery unverified. Each report has its own isolated
simulated configuration. This workflow makes no live cluster or Git changes.

Approve binds the operator's decision to the exact saved plan. Execution refuses
an unapproved, rejected or altered plan. Repeating execution of the same report
returns the existing result. SQLite serializes concurrent updates and commits
the simulated changes and audit together. Report IDs prevent a new investigation
from silently replacing the target of a pending operator command.

To reject a separate investigation:

```powershell
$declined = python starter/scenario_a.py F | ConvertFrom-Json
python starter/scenario_a.py F --reject --report-id $declined.report_id --actor "team-lead" --reason "Keep the cap while the database remains saturated"
python starter/scenario_a.py F --show --report-id $declined.report_id
python tests/test_scenario_a.py
```

A rejection ends in REJECTED with executed=false. Approval and execution of that
report are refused. The audit_trail retains the original safety hold and appends
human decisions and simulated execution with actor, rationale, UTC timestamp,
report ID, commit, plan digest and state transition. Existing database reports
can be selected by ID through --show. Each investigation appends a report.
Operator identities are supplied locally through --actor and are unauthenticated.
### Verify recovery and close as an operator

After executing the approved report, prepare the supplied synthetic observation
example for its ID:

```powershell
$observation = Get-Content starter/post-rollback.example.json -Raw | ConvertFrom-Json
$observation.report_id = $incident.report_id
$observation | ConvertTo-Json -Depth 10 | Set-Content -Encoding utf8 post-rollback.local.json
python starter/scenario_a.py F --verify --report-id $incident.report_id --observations post-rollback.local.json --actor "team-lead" --reason "Reviewed simulated post-rollback observations"
python starter/scenario_a.py F --close --report-id $incident.report_id --actor "team-lead" --reason "Reviewed recovery and closing this simulated incident"
python starter/scenario_a.py F --show --report-id $incident.report_id
python tests/test_scenario_a.py
```

You can also select an existing executed report by assigning its numeric ID to
`$incident.report_id`, or replacing that expression in the commands with its ID.
The sample is synthetic simulation data, supplied explicitly by the operator.
It is separate from the shipped Scenario F incident fixture and supplies no live
customer recovery evidence.

The observation identifies the report, scenario, gateway-edge source and
simulation mode. eligible/errors are already filtered customer counts under the
report's stored exclusion policy. The configuration object is the observed pair
of restored pool limits. Verification preserves the complete input in its audit
event and uses the saved report's objective.

The local verification policy requires at least five minutes with positive
traffic, on the simulation timeline at or after the original fixture window
ends (the simulated rollback boundary). Actual operator actions retain UTC wall
clock timestamps. These clocks are distinct. New verification windows must end
later than the previous one.

The example has 18 errors among 30,000 eligible requests, yielding 0.6x burn.
Matching restored limits and burn <= 1 produce READY_TO_CLOSE. Human --close
records the operator and rationale, then enters CLOSED. Verification never
closes the incident automatically.

To demonstrate persistent symptoms, use a separate executed report and set
`$observation.errors = 4260` before saving its observation. Verification records
142x burn and keeps AWAITING_VERIFICATION. Closure is refused. A later healthy
window can make it ready to close. A newer unhealthy window also revokes an
earlier READY_TO_CLOSE result. Missing or malformed observations are refused
without changing the saved report. Closed incidents reject further changes.

## Run corrected Scenario B

Use the same CLI from the repository directory:

```powershell
python -m pip install -r starter/requirements.txt
python starter/scenario_a.py B
python starter/scenario_a.py B --show
python tests/test_scenario_a.py
```

Expected impact is 18 errors among 25,758 eligible requests, with 4,242
canary requests excluded and five-minute burn of approximately 0.698812.
The report includes canary metric, trace, log and route evidence.
Its state is OBSERVED, with eligible traffic inside the configured SLO.
The five-minute fixture leaves the longer paging windows undetermined.
Reports default to scenario-b.sqlite3. Omitting the scenario still runs A.
When sharing a database through --db, --show reads its latest report.

## Run the corrected A investigation

From the repository directory containing `starter`, run in PowerShell:

```powershell
python -m pip install -r starter/requirements.txt
python starter/scenario_a.py
python starter/scenario_a.py --show
python tests/test_scenario_a.py
```

The first run prints a JSON incident report and appends it to local
`scenario-a.sqlite3`. Use `--db PATH` to select a different database.
`--show` reopens the last saved report. The report includes impact, exclusions,
linked proxy evidence, a proposed restoration of both pool limits, and the
human approval hold. Attribution uses deterministic rules. Only the five-minute
observation window is available, and the simulator makes no cluster changes.
Use `--config PATH` with a copy of the SLO template to change the objective.

Everything here is a starting point. None of it solves a requirement.

| File | Purpose |
|---|---|
| `load_fixture.py` | Loads a scenario and expands the compact rows into named-field records (Appendix A.2). |
| `demo.py` | A tiny demo of the final workflow's shape (Observe → Attribute → Decide) on one scenario: `python starter/demo.py A`. Naive rules only; not a solution. |
| `config/agent.example.yaml` | Autonomy levels, tool allowlist, budgets and approval timeouts for the bounded agent (R15, R16). Your code must enforce them. |
| `config/slo.example.yaml` | A configuration template for objectives, exclusions, the burn-rate ladder and safety rules. R1 requires these to live in configuration. |

Your first hour, per Section 4.6 of the statement:

1. `python starter/load_fixture.py A` and read one request, one metric series, one log line and one span.
2. Put the requests in a table (or your database).
3. Compute the indicator with the three exclusions, and the value without each one.
4. Compute the burn rate over a long and a short window, from configuration.

Use any language or framework. Python is used here only because the statement's examples are in Python.
