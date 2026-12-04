# ADR 005: Preserve missing data and name every SLI scope

Status: accepted for implemented arithmetic and adapter contracts.

Context: retries, source/destination reporters, internal hops, canaries and missing
scrapes can make aggregate errors look healthier or worse than customer impact.
A short fixture does not supply a long burn window, and a missing backend must
not become a successful empty query.

Decision: normalize telemetry at the adapter boundary and retain raw evidence.
Live query failures raise an adapter error; warnings, truncation and failed joins
remain explicit gaps. Correlation uses trace IDs, request IDs and exemplars;
matching service labels alone does not establish a shared request. Orphan CLIENT
spans remain evidence with a gap rather than being dropped.

The pure SLO evaluator computes counter deltas per constituent before aggregation,
handles resets, preserves null gaps and validates failed requests against totals.
Occurrences and timeslices are separate budgeting choices. Page tiers require
both the long and short windows, with low-traffic guards; insufficient coverage
is unknown rather than a clean prior window. Merchant, route and latency views
retain their scope. The advanced aggregate uses destination payments-api counters
and is explicitly a proxy because complete gateway counters are unavailable.
Observed-window budget is labelled as such, not a complete 30-day budget.

The platform's own request SLO is separate: 99.9% over the last 300 seconds,
with no traffic labelled no-data. Platform telemetry buffers, query concurrency,
bytes, retries and call counts are bounded. Export failure labels Collector
degradation. The background dependency watcher probes only selected live ports;
its shared per-URL budget prevents API instances from multiplying readiness load.
Unknown fixture/rules dependency availability remains null or retains its prior
measurement. The watcher preserves page/controller conditions atomically and
does not renew the worker heartbeat. Explicit health observations carry source,
time, evidence and an injected label where applicable.
The three alert states include conditions, windows, recovery conditions and
firing/clearing transitions. A dead-man heartbeat needs an external watcher to
notice a process that can no longer export.

Consequences: missing evidence may block a decision, and an apparent healthy
aggregate can coexist with a failing merchant. Query and telemetry limits protect
the monitored system but can produce explicit incompleteness. Per-adapter budgets
remain local to their adapter lifetime; the dependency probe budget and durable
action/stream-budget ledgers are shared. In-process own-SLO history
is bounded and restarts with the process; durable incident budget/history belongs
to the shared store. A configured Collector pipeline is not evidence of real
ingestion or fault recovery. The [pipeline record](../PIPELINE_EVIDENCE.md) now
retains actual three-backend queries and the four disclosed pipeline fault
demonstrations, including a measured 90-second Collector outage.

Evidence: SLO, adapter, platform health and verification tests. See
[platform telemetry limits](../PLATFORM_HEALTH.md). Calibration uses only supplied
truth labels; unavailable organizer truth remains unmeasured, with no invented
accuracy target. [Resilience evidence](../evidence/resilience.json) distinguishes
actual worker/Collector/model kills from deliberately injected burn and controller
conditions, and records all three alerts firing and clearing. Stored observed
budget coverage remains explicit; no complete 30-day traffic history is claimed.

## Alternatives considered

Zero-filling scrape gaps can hide outages. Combining upstream attempts, canaries and customer requests into one denominator obscures retry amplification and isolates neither canary failures nor load shedding. Separate series require more counters and can legitimately produce unknown results.
