# Requirement-to-evidence checklist

Updated 2026-12-04. **Implemented/tested** describes local code and executable contracts; **measured** identifies captured real-process/network results; **simulated** identifies fixture effects and local stand-ins. A row is not production certification or organizer acceptance. See the [running guide](RUNNING.md) and [architecture](ARCHITECTURE.md) for reproduction and limits.

| Requirement | Implemented behavior and evidence | Scope / remaining limits |
| --- | --- | --- |
| R1 Honest SLI | Configured exclusions/counterfactuals, objective recomputation and durable stream budgets. [SLI tests](../tests/test_scenario_a.py), [budget tests](../tests/test_budgets.py), [SLO tests](../tests/test_slo.py). | Coverage is explicit; no complete 30-day history. Destination counters are labelled proxy SLIs when gateway counters are absent. |
| R2 Attribution | Object/field/old/new/change, linked metric/log/span evidence and abstention. [Baseline](../tests/test_missing_scenarios.py), [advanced](../tests/test_advanced_scenarios.py), [live collection](../tests/test_live_investigation.py), [scenario results](evidence/scenarios.json). | Supplied J has no observed overflow peak and only successful traces, so it abstains. Controlled tests exercise the overflow mechanism. |
| R3 Impact | Service/route/replica scope, retry amplification, internal versus customer impact and severity. [Impact scenarios](../tests/test_missing_scenarios.py), [advanced scope](../tests/test_advanced_scenarios.py). | Fixture measurements; missing membership or incomplete live evidence stays an explicit gap. |
| R4 Safe plan | Every incident carries an ordered recovery-ladder plan (`core/ladder.py`) with idempotency class, reversibility and blast radius per step. It never proposes a restart. Non-rollback steps are executable through the same approval, outbox, verification and closure path. Today that means quarantine (E), fall back (B) and circuit break (D), each with precondition checks, an undo, and separate cause and symptom checks. Safety classes, ordered guards and human approval apply. [Ladder/severity tests](../tests/test_lifecycle.py). [Saga/guards](../tests/test_saga.py), [agent](../tests/test_agent.py), [application](../tests/test_application.py). | Local roles and approved simulated restoration; no model-authorized production writes. |
| R5 Execution | Exact-plan approval, command/effect deduplication, audit replay, queued restoration/follow-up and local undo. [Application](../tests/test_application.py), [load shedding](../tests/test_load_shedding.py), measured [deployment](evidence/deployment.json). | SQLite atomicity covers simulated effects. Local Git uses durable intents; external sinks need their own idempotency contract. |
| R6 Closure | Separate configuration/cause and symptom verification, fresh hold, budget and human closure. A failed verification returns the incident to PLANNING. Closure without a recorded verification is refused and recorded as `closure_refused`. Reopening a resolved incident keeps its closure record, and recurrences are linked. [Lifecycle tests](../tests/test_lifecycle.py). [Verification](../tests/test_live_verification.py), [M](../tests/test_scenario_m.py), [application](../tests/test_application.py). | Synthetic recovery does not establish causal production recovery. Supplied observations retain source/mode. |
| R7 Collector | Version-pinned three-signal pipeline and four disclosed fault demonstrations. Measured [pipeline evidence](PIPELINE_EVIDENCE.md), [checker tests](../tests/test_pipeline.py), [Collector config](../stack/otel-collector.yaml). | Real backends with synthetic telemetry. Propagation tests its split-trace consequence; measured 90-second outage proves checker spool/replay, not every lost-ack outcome. |
| R8 72h SLO | Four paired tiers, resets/gaps, latency/merchant/route SLIs, low traffic, occurrences/timeslices and export. [SLO tests](../tests/test_slo.py), [advanced tests](../tests/test_advanced_scenarios.py), [rules](evidence/slo-rules.yaml). | Missing long windows stay unknown. Short fixtures do not establish a complete paging/budget period. |
| R9 Correlation | Bounded queries, backend links, ID/exemplar joins, orphan CLIENT evidence and failed joins. [Adapters](../tests/test_adapters.py), [live investigation](../tests/test_live_investigation.py), measured [three-backend queries](PIPELINE_EVIDENCE.md). | Fixture query syntax is restricted; `/changes` is a local aggregation contract, not four vendor integrations. |
| R10 Mechanisms | Flags/reporters, ranked candidates, four change-source records, controller/authorship variants and emergency identity. [Advanced](../tests/test_advanced_scenarios.py), [saga](../tests/test_saga.py), [implementation](../starter/core/advanced.py). | J inconsistency is reported instead of inventing attribution; no organizer accuracy claim. |
| R11 Git saga | Real hosted [PR #3](https://github.com/parzival-xol/LazyBat-CHA-BAGAN-OPS-AI/pull/3), exact-head successful Actions, authenticated exact-plan approval status, actual merge SHA, real Argo sync/live resource and measured recovery; CLOSED/VERIFIED. [Live evidence](REAL_INTEGRATIONS.md), [provider contracts](../tests/test_hosted_integrations.py), [publication contracts](../tests/test_hosted_provider_publication.py). | Isolated real Kubernetes workload; approval is an application status, not a native review. Merge was performed externally and reconciled. Post-sync compensation needs a separately approved Git change. |
| R12 Verification | Cause and symptom separate; [real five-minute hold](evidence/real-provider-run.json): 301 samples, 13,258 requests, zero errors, live restored capacity20. [Recovery contracts](../tests/test_hosted_integrations.py), [M](../tests/test_scenario_m.py). | Real deliberate HTTP workload, not a production customer-recovery claim. Frozen/old samples are refused. |
| R13 Platform health | Own OTLP spans/logs/metrics/SLO, worker dead-man, latest observations, background dependency probes and transition-only alerts. [Health](../tests/test_platform_health.py), [runtime](../tests/test_health_integration.py), [real loopback probes](../tests/test_dependency_health.py), measured [resilience](evidence/resilience.json). | Worker/Collector/Ollama kills are real; page/controller conditions are explicitly injected. Unknown fixture dependencies are not reported healthy. |
| R14 Learning | Explicit-label precision/abstention/evidence validity, recorded-event PIR and earlier correction changes a later decision. [Learning](../tests/test_learning.py), [correction reuse](../tests/test_application.py), [contract](PLATFORM_HEALTH.md). | Organizer truth is unavailable; no labels means **unmeasured**. Free-text correction cannot authorize remediation. |
| R15 Bounded agent | Typed tools, persisted trajectory, leases, pause/resume with retained budgets, autonomy, takeover/kill and scoped refresh. [Agent](../tests/test_agent.py), [application](../tests/test_application.py), [real-model trajectory](evidence/agent-real-model.json). | Orchestrated tools with a substantive model comparison; recorded agent ends `NEEDS_REVIEW` after seven steps, with no action executed. |
| R16 Guardrails | External schema/evidence/tool/policy/budget checks, Q/R replay refusal, pre-dispatch controls and exact-plan checks. [Agent](../tests/test_agent.py), [reasoning](../tests/test_reasoning.py), [application](../tests/test_application.py), [validated model call](evidence/model-run.json). | Valid output cannot bypass approval. One local model call is not an accuracy benchmark. |
| R17 Availability | Two APIs/nginx, separate worker, shared store/idempotency/outbox, readiness and replay after interruption. Measured [deployment](evidence/deployment.json), [resilience](evidence/resilience.json), [server contracts](../tests/test_server.py). | Single-host SQLite and passive nginx failure detection. Current host endpoint is `127.0.0.1:8088`; consult artifact time/endpoint. |
| Architecture | Pure core/ports, typed pipeline, configurable strategies, contracts, journal/CQRS, outbox and saga. The Section 9 lifecycle is a State pattern enforced when the store saves. Typed domain events are published through an observer bus to the audit projection and the notifier. The lifecycle can be rebuilt from events. [Boundary test](../tests/test_architecture.py), [lifecycle tests](../tests/test_lifecycle.py), [pipeline tests](../tests/test_pipeline_domain.py), [C4](ARCHITECTURE.md#incident-lifecycle-domain-events-and-the-read-side), [ADRs](adr/003-core-and-ports.md). | Only the lifecycle status is rebuilt from events; the rest of the report is a snapshot. Authenticated remote systems remain outside local scope. |
| Documentation/UI | Running guide, C4, five ADRs, backend operator UI/API and evidence labels. [Guide](RUNNING.md), [architecture](ARCHITECTURE.md), [operator UI](../starter/web/operator.html), [API tests](../tests/test_server.py). | Connected same-origin frontend, cached read-only outage mode, digest-bound commands and browser lifecycle checks: [frontend evidence](evidence/frontend.json), [guide](FRONTEND.md). Demo roles remain unauthenticated. |

The [judging audit](JUDGING_VERIFICATION.md) records the original and augmented scenario results, corrected Section 17 denominators, live frontend and CLI reasoning, intervention and learning workflows, and five architectural decisions.

## Verification and reproduction

The final local pass ran **196 backend tests**, **seven frontend tests** and the
production frontend build successfully. The real provider lifecycle is recorded in
[final end-to-end evidence](evidence/real-provider-e2e.json). A Linux deployment-image pass ran 160
tests before the final digest-export addition; the subsequent complete Windows
pass and targeted lifecycle checks include it. Fixture checks, deterministic
regeneration of 39 supplied and five opt-in scenario files and promtool validation of four rules passed.
[Recorded verification](evidence/verification.json) retains commands and scope.

From the repository root:

```powershell
python -m unittest discover -s tests -p 'test_*.py'
python tools/check_fixtures.py
python tests/check_cases.py
python tools/check_pipeline.py --fault baseline
```

The first three commands check code/fixtures; HTTP tests require localhost socket access. The pipeline command sends synthetic telemetry to the real running Collector and queries real backends. The historical baseline of 40 tests and socket-denied failures predates these changes; it is not the current suite result. Use the latest execution output rather than that baseline or a stale fixed test count.

The [running guide](RUNNING.md) also documents deployment/resilience checks that deliberately kill local components and restore them. Raw JSON retains timestamps, observations and limitations. [Pipeline evidence](PIPELINE_EVIDENCE.md) records environment, workload, fault steps, observed outcomes and gap/duplicate checks. Model evidence retains input, output, identity, tokens and duration. Do not reinterpret local stand-ins, injected conditions or one model call as production behavior, a percentile benchmark or organizer accuracy evidence.

## Remaining integration boundaries

- Frontend browser checks cover the local fixture replay; advanced operations retain explicit JSON payloads.
- Complete 30-day workload coverage and organizer calibration labels are unavailable.
- Supplied J's healthy trace/no-peak seed cannot honestly prove overflow attribution.
- Hosted PR/CI and real isolated Argo sync/recovery are now measured; production cluster HA and post-sync compensation deployment remain outside this run.
- Compensation after real sync stays held for a separately approved Git rollback.
- Caller-supplied demo roles are not production identity management; SQLite is single-host storage.

Missing telemetry must not become zero errors, a successful action must not become verified recovery, and stale approval/plan/evidence must not authorize a queued write.

## Frozen submission verification

A fresh independent clone passed 196 backend tests, seven frontend tests, a lockfile install and production build. Forty-four generated fixture files reproduced. Two fresh APIs, nginx and a separate worker started with an empty SQLite volume. Browser and API checks approved F, executed one simulated effect, verified an explicitly supplied recovery sample, and closed the incident. Mobile widths 320, 390 and 430 px and desktop 1366 px retained the SVG background, rounded fields and original primary green buttons. [Clean-checkout evidence](evidence/submission-verification.json)
