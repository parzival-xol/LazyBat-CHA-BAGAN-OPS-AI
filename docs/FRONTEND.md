# Connected frontend

Open [Cha-Bagan](http://127.0.0.1:5173) after starting the Compose stack in
[RUNNING.md](RUNNING.md). The frontend container serves the production Vite build;
`/api/` proxies to the two-instance load balancer. Reloading an incident URL is
supported. The original Python operator interface remains on port 8088.

For frontend development, use Node 24 and run from `FrontEnd`:

```powershell
npm ci
npm test
npm run dev
```

Vite's development and preview proxies use backend port 8088. An optional
`VITE_API_BASE_URL` changes the API prefix; a remote origin must supply its own
appropriate CORS policy. The supplied deployment uses the same origin.

The running application reads `/incidents`, `/scenarios`, `/platform` and the
selected incident's report, controls and durable history. It supports all A–R
and the ten supplied variants. It refreshes five seconds after each completed read and after
commands. Cached snapshots use a separate versioned key; failed reads disable
commands and identify the last successful read. The old presentation fixtures
and example views remain in the source tree but are not used by the live app.

Choose an incident, enter a name and rationale, and select the demonstration
role. Owner commands are checked again by the backend. Approval sends the exact
displayed plan digest; execution is a separate queued request. Kill switch,
takeover, autonomy, rejection and closure persist through backend commands.
Ambiguous command retries retain their idempotency key and never show local
success before a backend acknowledgement. Local role selection is not login.

Observe, Attribute, Decide and Verify expose recorded backend evidence. Unknown
customer totals remain unknown; destination counters do not become customer
SLIs. Coverage is shown with the rolling budget, and unverified incidents cannot
be closed. Detailed evidence uses scrollable JSON rather than
invented charts or a fictitious recovery series.

The command selector supports fresh verification observations, evidenced plan
edits, objective recomputation, attribution correction, Git checkpoints and M
follow-up actions. For an agent diagnostic refresh, select `run-agent` and send
`{"safe_action":"refresh"}`; normal autonomy/approval/budget guards still apply.
Payload contracts are in [RUNNING.md](RUNNING.md),
[GIT_REMEDIATION.md](GIT_REMEDIATION.md) and the existing Python operator form.

Build/type-check and transport tests run in CI. Browser evidence and scope are
recorded in [frontend evidence](evidence/frontend.json). Production identity,
hosted Git providers and an actual Kubernetes/GitOps controller remain outside
this local demonstration.

## Hosted Git checkpoints

Select `observe-git` to bind the displayed Git plan digest and ask the backend
to read the next real provider checkpoint. Hosted plans refuse simulated approve,
execute or verification shortcuts. The connected GitHub/Argo configuration and
measured end-to-end results are documented in [REAL_INTEGRATIONS.md](REAL_INTEGRATIONS.md).

## Scenario F on the judging screen

Open the incident and choose **Decide**. The decision summary appears above the operator form. It puts the recommendation, current approval state and execution record together. The investigation column uses the saved field changes, overflow counter and linked client trace/log. The approval column shows the policy reasons and the change author's stated database risk. The timeline uses recorded request and decision timestamps. Expand the reasoning disclosure to read the model's exact words. It shows the selected option, its recorded rationale, the two approval holds at analysis time, the current incident state, other options and cited evidence. A failed model call is labelled **Rules fallback**. Reading the comparison is independent of approving or executing the plan.

To create another example in the running Compose demonstration, run these PowerShell commands from the repository root. Both APIs use the named volume mounted at `/data`. A CLI run in a host temporary database creates a separate investigation.

```powershell
$stack = @('compose','-p','stack','-f','stack/docker-compose.yml','-f','stack/docker-compose.platform.yml')
$r = docker @stack exec -T api-a python starter/scenario_a.py F --db /data/platform.sqlite3 | ConvertFrom-Json
docker @stack exec -T api-a sed 's/timeout_seconds: 30/timeout_seconds: 60/' starter/config/agent.example.yaml |
    docker @stack exec -T api-a tee /tmp/judges-ollama.yaml | Out-Null
$result = docker @stack exec -T api-a python starter/scenario_a.py F --db /data/platform.sqlite3 --report-id $r.report_id --analyze --agent-config /tmp/judges-ollama.yaml --model qwen2.5:0.5b --ollama-url http://ollama:11434 --actor demo-lead --reason 'Compare options for the emergency change' | ConvertFrom-Json
$result.reasoning | Select-Object model,status,failure
"http://127.0.0.1:5173/incidents/$($r.report_id)?tab=decide"
```

The optional browser check uses Python Playwright and an installed Edge browser. Run `python tools/check_reasoning_view.py <report-id>` to compare the rendered rationale, historical holds, current state and a cited evidence object with the API response.
