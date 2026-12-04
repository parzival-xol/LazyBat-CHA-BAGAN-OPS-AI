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
