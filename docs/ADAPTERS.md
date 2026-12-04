# Telemetry adapters and correlation

`starter/adapters.py` implements the domain-owned query contracts without adding
transport imports to `starter/core`. Use `build_adapters(config, fixture)` as the
composition boundary. It returns `metrics`, `logs`, `traces`, `changes`, `clock`,
`notification`, and `reasoning`. Changing one port's `adapter` changes only that
port. Application wiring is separate from this module.

```python
from adapters import build_adapters, correlate
ports = build_adapters({"telemetry": {
    "metrics": {"adapter": "live", "endpoint": "http://localhost:9090"},
    "logs": {"adapter": "live", "endpoint": "http://localhost:3100"},
    "traces": {"adapter": "live", "endpoint": "http://localhost:3200"},
    "changes": {"adapter": "fixture"}
}}, fixture)
metrics = ports["metrics"].query('istio_requests_total{reporter="destination"}', start, end)
logs = ports["logs"].query('{service_name="payments-api"}', start, end)
traces = ports["traces"].query('{ resource.service.name = "payments-api" }', start, end)
exemplars = ports["metrics"].exemplars('istio_requests_total', start, end)
correlation = correlate(exemplars["records"], logs["records"], traces["records"])
```

Every query returns `records`, `query_link`, and `gaps`. Links are the actual
backend HTTP query URLs, including the requested time range. Failures raise
`AdapterError`; they never become an empty successful result. Backend warnings,
trace-fetch failures and possible result truncation are explicit gaps. Trace
search follows returned trace IDs to fetch spans, consuming the same budget.
`exemplars()` queries Prometheus separately; a range vector does not imply
exemplar availability.

The live endpoints follow the official [Prometheus HTTP API](https://prometheus.io/docs/prometheus/latest/querying/api/),
[Loki HTTP API](https://grafana.com/docs/loki/latest/reference/loki-http-api/), and
[Tempo HTTP API](https://grafana.com/docs/tempo/latest/api_docs/).
ChangeEvent uses a documented local integration contract:
`GET /changes?start=<ISO8601>&end=<ISO8601>` returns `{"changes": [...]}`.
It preserves records from Git, GitOps, Kubernetes audit and feature flags,
including distinct identity fields. A deployment must supply this aggregation
endpoint; this module does not independently poll Kubernetes or flag vendors.

Each live adapter has its own bulkhead (default 2 simultaneous requests),
cumulative request budget (30 attempts), retry allowance (1 retry/request,
maximum configurable 3), circuit breaker (3 consecutive failures, 30 second
cooldown), timeout (3 seconds) and response limit (2 MB). Configure with
`concurrency`, `max_calls`, `retries`, `breaker_threshold`, `cooldown_seconds`,
`timeout_seconds`, `max_bytes`. Retries consume the call budget. Redirects and
credential-bearing endpoint URLs are rejected. Socket operations have the
configured timeout and response reads check an elapsed deadline; a blocking
read may add one socket timeout. A full analysis cycle should construct its
adapter set once and retain it through all tool calls. Reconstructing adapters
per query resets their budgets and is unsupported. Separate processes have
separate budgets; the caller must enforce a platform-wide budget if needed.

Query windows are capped at 72 hours. Metric steps produce at most about 1001
samples per series. Query results and correlation inputs default to 1000
records; response byte limits also apply. Each backend search/fetch appears in
`adapter.http.calls`, allowing a test or operator to report actual outbound
request counts. No polling loop or unbounded trace fanout is introduced.

Fixture ports accept exact selectors, such as `requests{service="api"}` and
`{service="api"}`. Unsupported PromQL/LogQL/TraceQL expressions fail explicitly.
Fixtures are selected by name, labels and timestamps. Advanced counter series
are sliced using the fixture window's start and sample step, preserving null
scrape gaps. Untimed trace observations with a known fixture window retain that scope and
`timestamp_unknown=true` plus an explicit gap; disjoint queries exclude them.
Other untimed observations are excluded with `missing_timestamp` gaps;
fixture changes raise on an incomplete result because their port returns a list.
OTLP resource attributes, old/new HTTP status names and request/service labels
are normalized once while raw span/log records are retained.

Correlation joins logs to spans by trace ID, falling back to exact request ID;
metrics join via exemplar trace ID. Service labels are normalized context, not
proof of a shared request. Missing identifiers, unmatched trace IDs, missing
exemplars, truncation and CLIENT spans without a SERVER child become explicit
gaps. Orphan CLIENT span evidence remains in the result. Correlation does not
infer that a service with a similar name is the missing callee.

Rules reasoning delegates to the existing recovery comparison. LLM reasoning
uses Ollama `/api/generate`, validates evidence references with the existing
validator, and returns labelled rules fallback on failure while preserving
`last_input`, `last_raw` and `last_error`. `reasoning.adapter: fault` replays the
shipped `fixtures/agentic/llm-faults.json` raw outputs in order (or configured
`responses`); the caller's external guardrails must reject them. Exhausted fault
replay raises `StopIteration`. These are comparison adapters, not autonomous
writers. Recording notifications and a bounded JSON webhook adapter implement
Notification; notification persistence/idempotency belongs to the outbox.

Validation: `python -m unittest discover -s tests -p test_adapters.py` uses controlled
loopback HTTP servers for paths, query parameters, normalization, exemplar and
trace payloads, response limits, bulkhead and call budgets. This environment
requires an approved loopback-enabled run. These tests do not demonstrate a
running Collector/backend stack, production authentication, a real LLM response,
or a successful incident recovery. Those integration gates remain separate.
