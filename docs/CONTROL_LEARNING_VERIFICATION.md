# Human control, replay and learning

The captured run uses the rules agent, fixture telemetry, two application connections, the normal worker and a fresh SQLite database. The operator sends application commands through the same service used by HTTP. Restoration and verification use report-local simulation. Run from the repository root to regenerate the event IDs, digests, decisions and counts. [Recorded JSON](evidence/control-learning.json) · [Executable workflow](../tools/check_controls_learning.py)

```powershell
python tools/check_controls_learning.py --output docs/evidence/control-learning.json
python -m unittest discover -s tests -p test_learning.py
python -m unittest discover -s tests -p test_application.py
python -m unittest discover -s tests -p test_agent.py
```

## R15 and R16

| Check | Observed behavior | Result |
|---|---|---|
| Change autonomy | Lead selected L0, L1, L2 and L3. The allowlisted reversible diagnostic refresh produced zero effects at L0, L1 and unapproved L2. On the same incident and target, raising L2 to L3 produced one effect. The original seven-step L1 investigation proposed a plan. | Pass |
| Kill a running agent | A second connection observed RUNNING after the metrics query. The lead enabled the global switch while the next action was pending. The worker stopped with one recorded step, zero effects and a different incident reporting effective L0. | Pass |
| Take over a running agent | On another L3 incident the lead asserted takeover at the same committed checkpoint. The durable trajectory ends with the metrics query, the human intervention and STOPPED. Zero refresh effects were recorded. | Pass |
| Edit and execute | The lead edited an already approved rollback. The edit retained both plan versions and the original digest, invalidated approval and required approval against the revised digest. Only the selected field was restored by the worker. The underlying attribution still contains both changes. | Pass |
| Timeout escalation | A separate incident used an explicit zero-minute test policy and the normal worker sweep. The journal recorded the request time, scope and policy. State became ESCALATED with zero effects. The default rollback deadline is ten minutes. Approval commands also check expiration while holding the database transaction. | Pass |
| Trajectory replay | The replay projection includes chronologically ordered events, each committed tool step, arguments, returned evidence, input digest, reasoning summary, guard decision, elapsed time and token accounting. Human events retain actor, role, time and rationale. The workflow checks ordering and the recorded transition from RUNNING to STOPPED. | Pass |

The synchronization barrier pauses the test worker after its first tool result has committed. The stop command and the subsequent guard check use independent database connections. A stop takes effect before the next dispatch. A request already accepted by an external provider requires reconciliation. Inspect a retained incident using `GET /incidents/{id}/replay` or `GET /incidents/{id}/review`. [Worker integration](../starter/agent_runner.py) · [Event journal](../starter/store.py) · [HTTP endpoints](../starter/server.py)

To inspect every captured tool argument and result, retain a fresh journal and serve it locally.

```powershell
python tools/check_controls_learning.py --database controls-demo.sqlite3 --output controls-demo.json
python starter/server.py --db controls-demo.sqlite3 --host 127.0.0.1 --port 8001
# In another terminal
Invoke-RestMethod http://127.0.0.1:8001/incidents/6/replay
```

## R14 evaluation

| Measure | Numerator / denominator | Result |
|---|---:|---:|
| Attribution precision | Correct claimed causes / claimed causes across labeled cases | 2/2 |
| Correct abstention | Abstained / all cases labeled as requiring abstention | 1/1 |
| Evidence-path validity | Paths resolving to source records with matching trace, cluster, status, upstream and revision / cited paths | 6/6 |
| Post-incident review | Completed F investigation with findings, correction, executed edit, verified simulation recovery and closure / completed example | 1/1 |

The local evaluation labels A with commit `a41f9c2` and F with `f3e8d21`. Removing all log records from A breaks the required evidence chain, and the investigator abstains. The evaluator reads each named metric, log, span and config revision from the corresponding source dataset. The JSON enumerates all six paths. One path is `MET-F3/LOG-F1/SPN-F1/CFG-021b`. An attributed case with a wrong extra cause counts that cause against precision. A false attribution on a case requiring abstention counts against both measures. No labels yields an unmeasured result. These three deterministic cases establish implementation behavior. Organizer calibration labels remain withheld. [Scoring implementation](../starter/core/learning.py) · [Negative scoring cases](../tests/test_learning.py)

## How one correction changed the next decision

1. F incident 6 queried metrics, logs, traces and changes. Its bounded agent called `propose_attribution` and `propose_plan`, then asked for approval. The two-field proposal restored TCP connections to 200 and the pending HTTP queue to 1024.
2. The lead reviewed the proposal and narrowed it to `trafficPolicy.connectionPool.http.http1MaxPendingRequests = "1024"`. The persisted rationale was “Restore only the pending queue after checking ownership”. The correction identifies its source incident, actor, role, time, old and new plans and original digest.
3. The revised digest received a new approval. The worker restored the single field. An explicitly supplied five-minute simulation observation contained 3,000 eligible requests and zero errors. The lead closed the incident, and its review contains the cause, correction and verification.
4. The demonstration reopened the database in a new application instance and created A incident 7. It has a different commit and the same pending-queue overflow mechanism. The initial pipeline produced AWAITING_APPROVAL, but the stored correction changed the decision to NEEDS_REVIEW.
5. The next worker run made exactly one tool call, `ask_operator`. Its recorded question quoted the prior correction and asked whether the current evidence addressed it. A named human must resolve the review before the restoration can proceed. The JSON links this question to source incident 6 and contains both plan digests. [Baseline and subsequent decision](evidence/control-learning.json)

Correction reuse is a durable, mechanism-matched review policy. The demonstration measures an observable tool decision. Production model accuracy, production recovery and the performance of the withheld calibration suite remain unmeasured.
