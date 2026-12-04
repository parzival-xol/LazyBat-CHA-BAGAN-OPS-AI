# ADR 003: Keep the domain core independent of transports

Status: accepted for the implemented local code boundary.

Context: SLO arithmetic, attribution, lifecycle and guardrails must behave the
same with fixture, live and fault-injection inputs. Framework and telemetry
dependencies inside the arithmetic would make those alternatives difficult to
test and swap.

Decision: keep domain code in `starter/core/` and define structural contracts in
`core/ports.py`. Adapters depend inward. `adapters.py` owns HTTP, normalized
backend records and query links. `git_remediation.py` owns local Git subprocesses.
`application.py`, HTTP and the worker compose incident operations. Existing
top-level compatibility modules preserve prior imports.

The ports are MetricsQuery, LogQuery, TraceQuery, ChangeEvent, Remediation,
Reasoning, Notification, AuditStore, Clock and IncidentCommand. Fixture/live query
adapters share result contracts; reasoning has rules, LLM and fault strategies.
`build_adapters` changes individual port strategies from configuration without
changing domain arithmetic.

Consequences: pure tests and the AST import-boundary test can enforce useful
separation without a framework or dependency container. Python protocols are
structural, so a declared port is not proof that all callers use it. Fixture query
syntax is deliberately narrower than backend languages. Initial incident creation
collects configured fixture/live ports before analysis; the worker's queued `run-agent` path constructs adapters
from stored configuration, invokes typed tools and persists each trajectory step.
Demonstrating a live port swap through the same application incident remains
distinct from factory/adapter contract tests.

The core also exposes `Pipeline`/`StageResult` for typed stages and explicit stop
reasons. Evidence: `tests/test_architecture.py`, `tests/test_adapters.py`,
`tests/test_live_investigation.py`, pipeline tests and the pure-core modules.
See [adapter limits](../ADAPTERS.md). No production deployment or
authenticated vendor integration is implied.

## Alternatives considered

Embedding Prometheus, SQL and Ollama clients in the domain would simplify an initial prototype but require running those dependencies to test the decision logic. A framework dependency container would add machinery without improving the import boundary.
