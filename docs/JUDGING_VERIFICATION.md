# Judging verification report

Reviewed December 4, 2026. The application demonstrates all seven requested scenario behaviors with the inputs and dependencies identified below. The supplied offline cases alone establish fewer outcomes. The original files and their ordinary CLI names are preserved. [Full scenario matrix with expected behavior, actual results, status, corrections and reproduction commands](SCENARIO_IO_VERIFICATION.md)

| Scenario | Result on the supplied input | Additional demonstration |
|---|---|---|
| I | The pool cut has supporting evidence. The release ranks as correlated. Dual causation is unproven. | `verified-I` ranks two contributors and identifies the response flag and reporter that distinguish them. |
| J | The supplied seed lacks the peak and associated failure logs. Attribution abstains. | `verified-J` links the old limit to peak overflow and rules out the newer notification change. |
| K | The flag event and patch identify what to query. With the authorities configured, both reads succeeded. | File-backed flagd definition returned default variant on. The real kind ConfigMap returned value 47 and resource version 8089. These are current values. |
| L | Passed. Mesh-side evidence and both reporters point away from the mesh. PostgreSQL pool exhaustion appears in the ledger log. | Removing destination evidence prevents definitive exoneration. |
| M | Passed. The revert removed the configuration cause. Customer errors persisted, closure was refused and load shedding required approval. | The workflow used fixture recovery counters. |
| N | The latency SLI fires on the charge route. The supplied file lacks a second route histogram. | Two independent histograms breach the 300 ms threshold on `verified-N`. The availability SLI does not page. |
| O | The supplied alerts lack dependency paths linking all 15 to the same cause. They remain unlinked groups. | `verified-O` delivers 5 then 10 linked alerts. Replaying all 15 leaves one incident with 15 alerts. |

The added demonstration inputs contain authored observations. Section K also has an independent, direct configuration read on original K. Code and evidence can be inspected together. [Machine results](evidence/scenario-io.json) · [Replay driver](../tools/verify_scenarios_io.py)

## Section 17 and the operator screen

Corrected D has 3,600 failed attempts out of 32,400 (11.1%), 1,200 failed original requests, and three failed attempts per failed request. Total work is 32,400 / 30,000 = 1.08×. Corrected A and F identify `http1MaxPendingRequests` falling from 1,024 to 10 and retain its separate evidence from the TCP limit cut. The observed fixture lasts five minutes. An illustrative 11.83× hour-long burn assumes the preceding 55 minutes carried equal traffic with zero errors. Actual paging over that hour is unknown. [Counts, negative controls and observation assumptions](SECTION17_VERIFICATION.md)

The deployed **Observe** tab shows canary success and request shed rate separately. Browser checks on incident 8 (B) showed 0.00% canary success and 0.00% shed. Incident 9 (C) showed unknown canary health and 30.00% shed. The incident numbers here refer to the local judging database. The control/learning workflow uses its own isolated database.

On **Decide**, incident 7 (F) shows a saved `qwen2.5:0.5b` rollback recommendation, the model's own rationale and uncertainty, and each option's cited evidence. The captured comparison showed an emergency change by a human 22 minutes earlier. Both policy reasons required approval. The browser check read the corresponding evidence object and confirmed that no rollback had executed. The model cited the approval constraint as its rationale; that statement alone supplies no causal argument for rollback. Inspect **Attribute** for the field changes and overflow evidence. The UI reports the live lifecycle separately so that an expired approval can be explained on the same screen. [Browser record](evidence/frontend-ollama.json) · [How to reproduce](FRONTEND.md#scenario-f-on-the-judging-screen) · [Browser assertion](../tools/check_reasoning_view.py)

A fresh Scenario F replay in incident 10 also returned a validated rollback recommendation. The browser observed AWAITING_APPROVAL and no execution. The link shows the current state as the ten-minute approval timer advances. [Fresh comparison](http://127.0.0.1:5173/incidents/10?tab=decide)

## R14, R15 and R16

| Requirement | Working result | Evidence |
|---|---|---|
| R14 evaluation | Correct claimed causes 2/2, correct abstentions 1/1, valid evidence paths 6/6 on three explicitly labelled local cases. One closed simulated incident produced a review containing findings, corrected plan and verification. | [Predictions, labels and evidence paths](evidence/control-learning.json) |
| R14 correction reuse | F proposed restoring two fields. The lead narrowed the plan to the pending queue. The edit retained both versions and required fresh approval. After reopening the database, the agent handling A took the same mechanism to human review. Its first tool call asked about the previous correction and quoted it. | [Workflow walkthrough](CONTROL_LEARNING_VERIFICATION.md#how-one-correction-changed-the-next-decision) |
| R15 control and replay | L0, L1 and unapproved L2 produced zero refresh effects. L3 produced one on the same L2 incident. An operator interrupted distinct RUNNING jobs via takeover and global kill. Each stopped before the next dispatch. Durable history records the tool and intervening human command. The frontend can step through events. | [Control workflow](../tools/check_controls_learning.py) |
| R16 execution boundaries | Editing a plan invalidated the original approval. A zero-minute test policy escalated a timed-out request with zero effects. Q/R tests exercise injected instructions, invalid output and bounded escalation. | [Human-control results and test commands](CONTROL_LEARNING_VERIFICATION.md) · [Guardrail tests](../tests/test_agent.py) · [Scenario tests](../tests/test_advanced_scenarios.py) |

## Architectural decisions and C4 model

The context diagram shows the people and external authorities. The container diagram follows the browser through nginx and either API to the shared journal, then follows worker-side dispatch to the model, telemetry systems, GitHub, Argo and the monitored workload. It also shows the CLI path used for Scenario F. [System context](ARCHITECTURE.md#c4-context) · [Containers](ARCHITECTURE.md#c4-containers)

1. [GitOps ownership and reconciliation](adr/001-gitops-saga.md)
2. [Guardrails enforced outside the model](adr/002-external-guardrails.md)
3. [Domain isolation through ports and adapters](adr/003-core-and-ports.md)
4. [Shared journal and transactional outbox](adr/004-shared-store-outbox.md)
5. [Telemetry population, window coverage and missing data](adr/005-telemetry-and-sli-scope.md)

## Final checks

The complete backend suite passed 196 tests in 186.270 seconds. All seven frontend tests passed and the production frontend built. A browser checked the deployed F comparison, its original model input, cited evidence, historical policy reasons and the current incident state. The earlier F approval requested at 23:03:29 local time escalated at 23:13:29 with zero execution. Separate browser checks read both B/C cards and stepped forward through the durable history. Regeneration matched all 39 supplied fixture files and five additional scenario files after line-ending normalization. [Verification record](evidence/verification.json) · [Timed escalation](evidence/frontend-ollama.json)

## Outstanding gaps and corrective actions

- For independent confirmation of both I contributors, J's delayed effect, N's second route or O's common cause on the supplied cases, collect the missing version-specific failures, peak observations, histogram or linked traces respectively. The added replays make these input requirements reproducible.
- K's current configuration proves discovery. Historical flag decisions and ConfigMap versions would be needed to reconstruct the full state at incident time.
- The local calibration labels cover three cases. Organizer accuracy remains unknown. The F comparison is one small model's recommendation and requires evidenced human review.
- This report covers the requested extension. The earlier hosted GitOps run observed an external merge, and a separately approved rollback after sync remains outside that demonstration. [Hosted integration limits](REAL_INTEGRATIONS.md)
