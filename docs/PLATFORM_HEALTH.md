# Platform health and learning

`starter/platform_health.py` is the R13 transport adapter; `starter/core/learning.py`
is pure domain code. Neither requires a telemetry SDK or another dependency.

Wrap the eight pipeline stages with `health.span(stage_name, 'stage')`, wrap
evidence calls with `health.span(tool_name, 'tool')` and reasoning calls with
`health.span(method_name, 'llm')`. Nesting preserves trace and parent span IDs.
Each completed or failed call emits a span and a correlated log. Logs contain
call names and success/failure, rather than prompts or incident/customer data.

Configure `PlatformHealth(collector_endpoint='http://collector:4318')` with the
Collector OTLP/HTTP base URL. Call `flush()` periodically outside API handlers.
It POSTs OTLP JSON to `/v1/traces`, `/v1/logs` and `/v1/metrics`; every HTTP call
has a 0.5 second socket timeout. Each local span/log buffer holds at most 1,000
records; overwrites and export loss are counted. Failed exports are dropped
instead of accumulating unbounded memory. An unconfigured exporter is explicitly
reported as `disabled`; configured failed exports label Collector degradation.
The timeout bounds socket operations, not an operating-system DNS lookup.

`record_request(duration_seconds, success)` records API request observations.
The own SLO is 99.9% successful API requests over the rolling last 300 seconds;
no requests means `no_data`, not healthy. `snapshot()` exposes request rate,
errors, burn and remaining observed-request budget. Its mean latency is a local
instrumentation measurement, not a benchmark or a percentile claim. The bounded
10,000-request history is appropriate for the local demo; above that volume in
five minutes the rolling view samples only the retained requests. Cumulative
Prometheus counters remain independent of that retention.

The worker should call `heartbeat()` independently of requests. A heartbeat older
than 30 seconds (including a missing heartbeat) fires the dead-man state. A
watcher outside the process must scrape `platform_deadman_firing` or detect an
absent metrics endpoint: a dead process cannot send its own death notification.
Pass shared-store worker timestamps, queue counts/age and action counts to
`snapshot`; timestamps use Unix seconds. `prometheus(snapshot)` renders the
platform counters, queue, worker, action and alert gauges as text.

The pure `evaluate_alerts(signals, previous, now)` evaluator records condition,
window, evidence, observation time, recovery and transition for all three 14B
alerts:

| Alert | Fire | Clear |
| --- | --- | --- |
| Page burn | R8 evaluator reports a paired long AND short page tier | R8 evaluator reports no page tier |
| Worker/queue | Worker heartbeat older than 30s, absent heartbeat, or queue age above 60s | Fresh worker heartbeat and queue age at most 60s |
| Controller reversion | Latest reconciliation reports a controller reverted an action | A later reconciliation confirms no reverted action |

Callers must use real R8 observations and controller observations; clearing must
not be inferred merely from elapsed time. Store each changed alert transition in
the audit journal to retain firing and clearing across restarts. An unavailable
telemetry backend or LLM labels the snapshot `degraded` with the failed dependency.
This module reports degradation; the application still enforces manual review
and refuses unsafe remediation.

R14 `calibration(predictions, truth)` accepts prediction records with `id`,
`attribution`, optional `abstained` and `evidence_paths`. The explicit truth mapping
provides `attribution`, `should_abstain` and `valid_evidence_paths` by ID. Precision
uses labeled non-abstentions; correct abstention rate uses labeled abstentions;
evidence validity uses references with supplied validity labels. Unknown labels
are excluded and each denominator is returned. No labels means `unmeasured`
and null rates. Provided fixtures are not an organizer accuracy benchmark.

`post_incident_review(report, history)` drafts a timeline from recorded events,
retains attribution, actions and operator corrections, and reports recovery only
from an explicit verification result. Missing verification stays visible.
`apply_corrections(report, corrections)` reuses earlier operator feedback by
changing a later pre-execution decision to `NEEDS_REVIEW`, invalidating old
approval, and recording the previous and next decision. It preserves observed
attribution/configuration instead of treating free-text feedback as executable
instructions. The application selects corrections by mechanism and persists the
new decision and its source corrections.

Evidence: the unit tests exercise all three alerts firing and clearing, nested
span IDs, capture of all three OTLP request payloads, exporter failure,
dead-man staleness, explicit-label calibration, missing recovery and a subsequent
decision changed by a correction. These are **implemented and locally tested**;
mocked Collector transport is **simulated**, not evidence of a real Collector or
model run. No live Docker, Collector outage or real-model result is claimed here.

## Background dependency observations

`DependencyWatcher(config, store)` in `starter/dependency_health.py` is a
readiness producer. Construct it once and call `observe()` from the background
export/supervisor loop, rather than from status reads or HTTP request handlers.
It makes GET requests only for explicitly selected live ports: Prometheus
`/-/ready`, Loki `/ready`, Tempo `/ready`, change aggregation `/healthz`, and
Ollama `/api/tags` only when the LLM reasoning adapter is selected. A 2xx status,
including empty or text 204 responses, is accepted without a JSON requirement.
These probes establish endpoint readiness, not successful incident analysis or
model inference.

Clients are reused by readiness URL. They use no retries, a 0.5-second socket
timeout, one concurrent call per client and a circuit that opens after three
failures for 30 seconds. A rolling request budget in the shared store caps all
API watcher instances together at 12 actual attempts per minute per readiness
URL. Duplicate URLs are probed once per observation. Socket timeout does not
bound operating-system DNS resolution. At most five unique configured URLs are
checked sequentially; keep this work outside UI handlers.

`observe()` persists an observation through `record_health_signals`, recording
source, time, endpoint/status or failure type, skipped budget/circuit checks and
prior observation provenance. It preserves the latest page-burn and controller
conditions atomically, so a concurrent dependency probe cannot clear a newer
incident observation. It never writes the worker heartbeat. Fixture/rules ports
generate no external probes; their availability retains the last observation or
is null when unknown. Null availability is exposed in `unknown_dependencies`
with `mode: unknown` if no dependency is known down, rather than reported healthy.
Initial absent burn/controller evidence is explicitly labelled unevaluated.

`tests/test_dependency_health.py` uses real local HTTP endpoints to exercise
healthy/degraded/recovered mode, non-JSON 204 success, endpoint selection,
zero fixture traffic, a circuit opening, shared rate limiting and preservation
of incident conditions. These are **measured local HTTP contract tests**. They
do not claim an actual Prometheus/Loki/Tempo/LLM outage; deployment evidence is
recorded separately. Windows sandbox execution requires loopback access.
