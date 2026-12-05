# Run the local platform

Run commands from the repository root (`pset_final`). Use Python 3.12 or later,
Git and Docker Compose. The application uses the pinned Python packages in
`starter/requirements.txt`; the container stack pins its image versions. Local
role switching is supported for demonstrations: actor and role are supplied by
the caller, not authenticated by a production identity provider.

## Start the containers

```powershell
python -m pip install -r starter/requirements.txt
docker compose -p stack -f stack/docker-compose.yml -f stack/docker-compose.platform.yml --profile ai up -d --build
docker compose -p stack -f stack/docker-compose.yml -f stack/docker-compose.platform.yml --profile ai exec ollama ollama pull qwen2.5:0.5b
```

Open the [connected frontend](http://127.0.0.1:5173) or the
[Python operator interface](http://127.0.0.1:8088),
[platform health](http://127.0.0.1:8088/platform),
[readiness](http://127.0.0.1:8088/readyz) and
[Prometheus text](http://127.0.0.1:8088/metrics). The local model listens on
[127.0.0.1:11434](http://127.0.0.1:11434), Prometheus on port 9090, Loki 3100,
Tempo 3200 and Grafana 3000. Grafana's anonymous admin configuration is intended
for this local stack. The current host mapping is 8088; port 8080 was blocked
by this Windows environment, while nginx still listens on 8080 inside Docker.

### Use the local model in the app

The containers use the deterministic `rules` reasoning by default. To make the
API and worker compare recovery options with Qwen, start the stack with
`OPS_CONFIG` pointing at `starter/config/platform-ai.yaml`:

```powershell
$env:OPS_CONFIG = 'starter/config/platform-ai.yaml'
docker compose -p stack -f stack/docker-compose.yml -f stack/docker-compose.platform.yml --profile ai up -d --build
```

Warm the model once before the demo, because a cold load can exceed the 60-second
adapter limit (Ollama then keeps it loaded for 24 hours):

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:11434/api/generate -ContentType 'application/json' -Body '{"model":"qwen2.5:0.5b","prompt":"OK","stream":false}' | Out-Null
```

Incidents keep the config they were created with, so only incidents created after
the switch use the model. Run the bounded agent on one; the report's `reasoning`
block shows `adapter: llm`, the model, token counts and `COMPLETE`. If the model is
slow or unavailable it shows `NEEDS_REVIEW` with the failure, and the agent falls
back to the rules comparison. A model never approves or executes anything.
Remove the variable (`Remove-Item Env:OPS_CONFIG`) and run the same `up` command
to return to rules.

The stack runs two API containers, a separate worker and a shared SQLite volume.
If an API rebuild changes its container IP and nginx retains the old upstream,
restart only the load balancer:

```powershell
docker compose -p stack -f stack/docker-compose.yml -f stack/docker-compose.platform.yml restart load-balancer
docker compose -p stack -f stack/docker-compose.yml -f stack/docker-compose.platform.yml ps
```

Keep the volumes to preserve incidents, command replay, budget observations,
corrections and queued work. Stopping containers does not require removing data.

## Operate an incident

Create an incident from A–R in the UI. Inspect the indicator/exclusions, burn
windows and data coverage, attribution evidence, ruled-out alternatives, blast
radius, safety refusal and proposed restoration. A refusal or `NEEDS_REVIEW`
state is a valid outcome when the evidence cannot support a safe action.

The API offers the same command path. This PowerShell example creates F,
approves its exact reviewed plan and queues a local simulated restoration:

```powershell
$endpoint = 'http://127.0.0.1:8088'
$incident = Invoke-RestMethod -Method Post -Uri "$endpoint/incidents" -ContentType 'application/json' -Body '{"scenario":"F"}'
$operator = @{ actor='demo-lead'; role='team-lead'; reason='Reviewed the evidence and exact restoration fields' }
function Send-Decision {
    param([int]$IncidentId, [string]$Action, [hashtable]$Body, [string]$Key)
    Invoke-RestMethod -Method Post -Uri "$endpoint/incidents/$IncidentId/$Action" -ContentType 'application/json' -Headers @{'Idempotency-Key'=$Key} -Body ($Body | ConvertTo-Json -Depth 20)
}
$approval = @{} + $operator
$approval.expected_plan_digest = $incident.plan_digest
$commandPrefix = [guid]::NewGuid().ToString()
Send-Decision $incident.report_id 'approve' $approval "$commandPrefix-approve"
Send-Decision $incident.report_id 'execute' $operator "$commandPrefix-execute"
Invoke-RestMethod "$endpoint/incidents/$($incident.report_id)"
Invoke-RestMethod "$endpoint/incidents/$($incident.report_id)/history"
Invoke-RestMethod "$endpoint/incidents/$($incident.report_id)/effects"
```

Replaying the same execute key and arguments returns its original result and
records replay; reusing that key for different arguments is refused. The worker
executes queued work. Successful dispatch does not prove customer recovery:
verification needs a fresh observation window and the expected configuration,
and closure is a separate human command after successful verification.

`run-agent` queues typed evidence tools, reasoning comparison and an operator
checkpoint. A question pauses work; resume through a later `run-agent` command
after review/approval, retaining earlier trajectory and budget. Controls expose
L0–L3, takeover and kill switch. L2/L3 diagnostic refresh updates scoped
diagnostic context and can be undone; it is not a cluster remediation. A small
model response can be valid while the overall incident still needs review.

API operations also include `correct-attribution`, `confirm-attribution`,
`recompute`, `edit-plan`, and M's `plan-follow-up`, `approve-follow-up`,
`execute-follow-up` and `undo-follow-up`. Follow-up approval binds the current
follow-up digest. For Git use `plan-git`, `open-pr`, then lead-confirmed
`git-event` checkpoints. The API is the complete interface when an advanced
operation is not exposed by a UI button. Read
[Git remediation](GIT_REMEDIATION.md) for payload contracts and limits. A synced
cluster rollback remains `HELD` until separately approved; it is not reported
as a completed compensation.

## Run directly with Python

Run these in separate terminals against the same database; port 8001/8002 are
native alternatives to the Docker APIs:

```powershell
python starter/worker.py --db platform.sqlite3
python starter/server.py --host 127.0.0.1 --port 8001 --db platform.sqlite3
python starter/server.py --host 127.0.0.1 --port 8002 --db platform.sqlite3
```

The compatibility CLI also persists decisions in the shared store. It dispatches
its local execute through the worker/effect path immediately, so a separate
worker is optional for that CLI-only flow:

```powershell
python starter/scenario_a.py F --db demo.sqlite3
python starter/scenario_a.py F --db demo.sqlite3 --show
python starter/scenario_a.py F --db demo.sqlite3 --report-id 1 --analyze --actor demo-lead --reason 'Compare evidence-supported recovery options' --model qwen2.5:0.5b --ollama-url http://127.0.0.1:11434
```

Use the actual returned report ID instead of assuming 1 in an existing database.
`--approve`, `--execute`, `--verify --observations <file>` and `--close` require
that report ID and a named actor/rationale. Never label supplied simulation
observations as live recovery measurements.

## Switch ports and inspect health

Pass a YAML config with `server.py --config <file>` or `OPS_CONFIG`. Defaults
come from `starter/config/slo.example.yaml` and `agent.example.yaml`. Change
`telemetry.metrics/logs/traces/changes.adapter` independently between `fixture`
and `live`, supplying that port's endpoint. Reasoning selects `rules`, `llm` or
`fault`. Use `reasoning.llm.model: qwen2.5:0.5b` and the correct endpoint: native
Python uses `http://127.0.0.1:11434`, containers use `http://ollama:11434`.
Container telemetry endpoints use Compose service names, not host localhost.

Selected live ports feed the initial collection and bounded investigation.
Set a real observation window for current backend data; a historical fixture
window with no matching live records produces gaps/abstention. Read
[adapter contracts](ADAPTERS.md) for supported queries, response budgets and the
local `/changes` aggregation contract. A model outage preserves evidence and
routes reasoning to labelled manual review; deterministic fallback is not a
replacement for demonstrating AI output.

Background readiness probes use only configured live endpoints, retain prior
or unknown fixture/rules availability and never refresh the worker heartbeat.
Platform health shows own SLO, dead-man, queue, actions, dependencies and three
alerts. `/platform/observations` accepts a named lead's complete observation
with identity, timestamp, source, evidence and explicit conditions. Deliberate
burn/controller proof injections must set `injected: true`; they demonstrate
alert transitions, not a real burn or actual GitOps reversal. Status reads do
not append repeated unchanged alert events.

## Validate and reproduce evidence

Run the suite and fixture checks without Docker disruption:

```powershell
python -m unittest discover -s tests -p 'test_*.py'
python tools/check_fixtures.py
python tools/check_pipeline.py --fault baseline
```

HTTP contract tests require localhost socket access; a Windows sandbox denial
such as WinError 10013 requires a loopback-enabled run. The baseline pipeline
check sends synthetic telemetry to the real Collector and queries the real
backends. See [pipeline evidence](PIPELINE_EVIDENCE.md) for broken propagation,
split sampler, dropped exemplar and 90-second outage reproduction. A configured
fault is not automatically proof that its observable consequence occurred.

The following commands deliberately stop/kill local containers and then restore
them. Run against this disposable local stack, with the `stack` Compose project
name and model already downloaded:

```powershell
python tools/check_deployment.py --endpoint http://127.0.0.1:8088 --chaos --output docs/evidence/deployment.json
python tools/check_resilience.py
```

Deployment kills an API and worker, checks continued reads, resumes queued work
and asserts a single effect. Resilience kills worker, Collector and Ollama,
verifies preserved reasoning inputs/manual review and replay, and injects
explicitly labelled page/controller conditions while testing all alerts firing
and clearing. Its raw result is `docs/evidence/resilience.json`. The scripts
restore interrupted components in their cleanup paths; inspect Compose status
after an interrupted checker before continuing.

Evidence files retain measured timestamps and limitations. The recorded model
comparison completed in 18.537 seconds with 1,528 input and 232 output tokens.
The separate real-model agent record used 1,934 input and 193 output tokens,
ended `NEEDS_REVIEW` after seven steps, and executed no remediation. These are
individual runs, not latency percentiles or an accuracy benchmark. The supplied
J seed lacks the claimed overflow peak and has successful traces, so the system
abstains there; controlled tests exercise the mechanism. Organizer truth is
unavailable and calibration remains unmeasured without supplied labels. Budget
records show observed coverage rather than claiming a full 30-day history.

## Connected frontend

See [FRONTEND.md](FRONTEND.md) for development commands, API routing, operator
commands and cached read-only behavior. Compose builds and serves it on port 5173.

## Real GitHub and GitOps path

Use [github-argocd.example.yaml](../starter/config/github-argocd.example.yaml)
with credentials in the named process environment variables. The measured
[real integration](REAL_INTEGRATIONS.md) reached CLOSED/VERIFIED, independently
of the default fixture demo. Read its approval-source and production-scope limits
before interpreting local role switching as production authentication.
