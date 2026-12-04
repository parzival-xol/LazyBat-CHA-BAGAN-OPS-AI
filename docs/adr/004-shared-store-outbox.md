# ADR 004: Share one local SQLite journal and transactional action outbox

Status: accepted for a single-host demonstration.

Context: two API instances must share incidents, operator controls, command
idempotency and queued work. Restarting the worker must not lose a queued local
action or repeat its simulated side effect.

Decision: use one SQLite file on the local shared volume. `Store.transaction`
uses `BEGIN IMMEDIATE` and a busy timeout. Incident projections and event
snapshots commit with command results and outbox insertions. The worker runs
separately, checks current controls, applies a simulated transition, records its
effect key and marks delivery within one database transaction.

Agent outbox leases fence expired workers before persisted steps and writes.
Queued restoration and follow-up actions retain exact plan digests and are held
when reviewed plan/evidence changes. Shared stream-budget observations avoid
charging repeated ingestion as new requests. Local notification receipts persist
with outbox delivery; optional HTTP delivery preserves the event identity.

The command table maps a caller idempotency key to an argument digest and result;
reusing it for different arguments is refused. The effect key includes incident,
action and exact plan digest, providing another boundary against replay through
a different command key. History retains snapshots, and replay reconstructs the
latest snapshot in event order. This is a snapshot journal with projections,
rather than a complete event reducer over fine-grained domain events.

Consequences: independently started local API processes can share state without
another dependency. SQLite serializes writers, and even read helpers currently
use the transaction helper. This limits throughput and requires a local filesystem
with correct SQLite locking. It is not replicated storage or host failover.
Atomic simulated effects do not prove exactly-once external network side effects.

The platform Compose file provides two APIs, one worker and nginx. nginx uses
passive failure detection; its routing is not directly driven by Docker health
status. Readiness reflects the database and worker heartbeat while incident reads
can remain available when only the worker stops. Database loss also prevents
database-backed reads and writes.

Evidence: `tests/test_application.py` exercises shared instances, worker delivery,
leases and replay; budget and health-integration tests cover stream accounting
and notification receipts. `tests/test_server.py` exercises the HTTP contract.
[Recorded deployment](../evidence/deployment.json) demonstrates local two-API
failover and one effect after worker restart; [resilience](../evidence/resilience.json)
records worker/Collector/model interruption. These are local single-host results.

## Alternatives considered

An in-memory queue loses acknowledged work after a restart. A separate message broker adds a second durability boundary and a dual-write problem. A replicated database would improve host availability but adds deployment and recovery work beyond a single-host demo.
