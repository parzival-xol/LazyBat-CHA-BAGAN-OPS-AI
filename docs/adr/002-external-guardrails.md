# ADR 002: Enforce policy outside model output

Status: accepted for the implemented bounded agent and operator command paths.

Context: a model may hallucinate evidence, emit malformed calls, request a
forbidden write, repeat a plan or attempt to change its own autonomy. Prompts
cannot be the authority for approving remediation.

Decision: `core/agent.py` treats model output as untrusted JSON. Code validates
evidence references, exact output fields, tool allowlist, argument keys and
types. `Tool` metadata and optional guards govern reversibility/idempotency and
writes. Write requests require a dry-run flag and an idempotency key. Autonomy
and exact-plan approval come from operator controls; the model cannot set them.
Controls are read again immediately before dispatch so takeover, kill switch or
changed autonomy can stop pending work.

Step, tool, token, elapsed-time, identical-plan and action-count budgets bound
execution. UTF-8 input/output byte accounting conservatively estimates token
usage without trusting model-provided counts. Trajectory records contain input
digests, raw output, arguments, results, timing and guardrail outcomes. A caller
can persist records and supply prior trajectory and current platform action
counts. `agent_runner.py` persists each step and reloads shared-store controls
through the worker's leased queued investigation path. A human question pauses
the chain and resumed work retains prior trajectory/budget. Shared-store
accounting bounds platform actions; L2/L3 diagnostic refresh has an explicit
scope and undo rather than permission to mutate infrastructure. Its orchestrated tool sequence
uses the reasoning port for the recovery comparison, rather than granting the
model ownership of the lifecycle. Separate HTTP commands enforce local role labels, actor/rationale,
plan approval, lifecycle transitions and shared command idempotency.

Consequences: fault replay and deterministic tests can prove refusal independently
of model cooperation. These controls must wrap each actual write adapter; calling
an adapter directly is not automatically governed by the agent. The application
supplies shared-store action counts; custom callers must retain that accounting
to keep the hourly limit platform-wide.
The model iterator/tool call itself also has transport timeouts and output/token
limits: checking elapsed time between calls alone cannot interrupt a dependency.

Role labels are supplied by the local user rather than authenticated identities.
This supports the permitted role-switch demonstration, not production RBAC. A
rules fallback preserves review behavior but does not prove the required
substantive AI contribution. Evidence: `tests/test_agent.py`, reasoning validation
tests and application tests. Captured real outputs are retained in
[model-run.json](../evidence/model-run.json) and
[agent-real-model.json](../evidence/agent-real-model.json). The former is a
validated comparison; the latter retains a completed model comparison but ends
the agent in `NEEDS_REVIEW` without executing an action. Neither is an accuracy
benchmark or permission to bypass operator review.

## Alternatives considered

A prompt-only policy cannot validate its own evidence or prevent a forbidden tool call. Giving operators sole responsibility for checking generated payloads leaves a race between review and dispatch. Code checks at both boundaries retain operator control at the cost of extra refusal paths.
