# Persisted rolling error budgets

`starter/core/budget.py` is pure arithmetic. `starter/budgets.py` is the SQLite
adapter. It creates its tables lazily on the passed connection; it neither
opens another database nor commits the caller's transaction.

```python
from budgets import BudgetLedger
with store.transaction() as db:
    BudgetLedger.ingest(db, report_id, data, config)
    report['rolling_budget'] = BudgetLedger.evaluate(db, report_id, config)
    # Save the report/event using the same transaction.
```

`evaluate(db, report_id, config, asof=None)` returns `stream_id`, `asof`, a
`services` mapping, `unknown_services` and explicit `gaps`. The default as-of is
the source window end bound to that report. An explicit as-of supports trailing
and historical views. Every configured service receives a result; an absent
service has no data and missing coverage rather than an invented healthy rate.
Observed services or edge-path catalog services without configuration are
listed as unknown. Service names and observation identities are never inferred
from scenario letters or trace IDs.

Each service result includes observed eligible requests/errors, permitted,
consumed and remaining budget, objective, window_days, budgeting method,
coverage seconds, complete_window, and missing intervals. Occurrence budgets
use requests; timeslice budgets use qualifying full, nonempty minute intervals.
`observed_eligible` and `observed_errors` always remain request counts, even
when the budget's permitted/consumed/remaining units are timeslices.

A complete window means actual source coverage spans the requested rolling
period. Five minutes of fixture data yields five minutes of coverage and the
remaining 30-day history is explicitly missing. Permitted and remaining then
refer only to the observed portion; a numerical remaining amount does not
claim that unobserved requests succeeded. The calculator does not project
traffic into missing intervals or prorate aggregate counts across unknown
boundaries. Raw request timestamps let the adapter trim partial boundaries
exactly. Counter gaps stay unknown, including both intervals adjoining a null
sample; resets are calculated per constituent series before aggregation.

Budget identity is `(stream_id, service, UTC minute)`, independent of incident
identity. `data.stream_id` is the caller-provided key for a real source. Fixtures
without that key use `fixture:<scenario>` as their source namespace. Repeating
an incident for the same source replaces the minute snapshot and never adds a
second charge; overlapping source windows replace their shared minutes and
preserve earlier nonoverlapping history. Different source streams remain
separate. The most recently ingested snapshot wins for an overlapping minute;
this is a snapshot ingestion contract, not an append-events API. Partial-minute
snapshots replace the covered minute and mark only their actual covered interval.

The ledger stores raw request rows in each minute. Objective, window_days,
budgeting method and exclusions are reapplied when evaluating, including after
restart, without re-ingestion. Supported exclusions match the existing exact
field and `_gt` rules. Missing exclusion fields cause a refusal. Matching rules
are counted independently, while eligible totals exclude their union.
A declared source window establishes quiet-minute coverage only for services
actually represented by requests in that snapshot; the absence of a configured
service does not prove zero traffic for it.

Advanced counters require an explicit per-service selector:

```yaml
services:
  payments-api:
    objective: 0.999
    window_days: 30
    budgeting_method: occurrences
    budget_counter_selector:
      name: istio_requests_total
      labels: {reporter: destination, destination_service: payments-api}
      exclude_labels: [pod, route]
```

The selector identifies constituent series; callers must exclude overlapping
aggregate and breakdown dimensions to avoid double counting. Counter-only
results are labelled `counter_proxy`, `complete_edge=false`, and cannot claim
verified gateway-edge coverage. Request-specific exclusions cannot be recovered
from aggregate counters and produce an explicit gap. Without a selector,
ingestion skips that service with a reason. Selector changes require re-ingest
from the full raw observation stored by Application; the ledger preserves only
the explicitly selected constituent intervals. Objective/window changes do not.

The pure API is:
`calculate(minutes, objective=..., window_days=..., asof=..., method='occurrences')`.
Each minute supplies `timestamp`, `eligible`, `errors`, and optionally
`coverage_start` / `coverage_seconds` (default 60). Timezone-aware timestamps
are required. Invalid counts, duplicate minutes, overlapping intervals, invalid
objectives and invalid windows are rejected.

Verification: `python -m unittest discover -s tests -p test_budgets.py` covers
complete trailing windows, independently computed budget changes, partial
history, restart, overlap replacement, source/service isolation, exclusion
recomputation, window expiry, timeslice units, counter scope refusal and rollback
inside the caller's transaction. These synthetic tests establish machinery;
the supplied fixtures do not establish 30 days of real production coverage.
