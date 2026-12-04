# Section 17 verification

The baseline investigation CLI loads the corrected A–H fixtures. All counts below come from their five-minute observation windows. The original files remain available for comparison. The acceptance manifest retains both readings. [Loader](../starter/load_fixture.py) · [Acceptance manifest](../tests/acceptance/cases-part1.json) · [Section 17](../statement/requirements-extracted.txt)

| Check | Observed result | Evidence |
|---|---|---|
| D, failed attempts | **3,600 / 32,400 = 11.11%**. The original and corrected files both contain 1,200 failures at each of attempt numbers 1, 2 and 3. The older 12% figure divided failed attempts by original requests. | Request rows, MET-D1, MET-D2 |
| D, failed requests | **1,200 / 30,000 = 4%** of gateway requests failed. Two retries failed for each of these 1,200 requests. One failed request therefore accounts for **three failed attempts**. Across all traffic there is one failed request per 27 attempts. | MET-D4, MET-D5, MET-D6, zero retry successes in MET-D3, LOG-D1 and SPN-D1 |
| D, load amplification | **32,400 / (32,400 − 2,400) = 1.08×**. Retries added 8% to the upstream work. With the default 99.9% objective, the eligible gateway failure rate consumes budget at 40×. | MET-D1, MET-D2 and gateway counts |
| A and F, field-level attribution | The investigation returns both `maxConnections` (200 → 20) and `http1MaxPendingRequests` (1,024 → 10) with the linked commit. The proposed restoration includes both previous values. In A, 4,688 connection overflows indicate pressure while 4,260 pending overflows match the 4,260 failures. The totals alone cannot establish which signal fired first. | A commit `a41f9c2`, CFG-014/014b, MET-A3/A4, LOG-A1 and its CLIENT span on `tr-a01`. F commit `f3e8d21`, CFG-021/021b, MET-F3, LOG-F1, SPN-F1 |
| A and F, negative controls | Removing the TCP revision still permits attribution to a supported HTTP queue reduction. Removing the pending-overflow counter blocks that attribution. Keeping only the TCP cut in A also blocks it. The old A/F/G files omit the pending-request revision entirely. | `test_http1_queue_change_has_independent_mechanism_evidence` |
| B, canary health | **0 successful / 4,242 canary requests = 0% success**. The default SLI counts 18 stable errors in 25,758 eligible requests (0.0699%, 0.699× burn). Across both cohorts 4,260 / 30,000 failed (14.2%). Original B instead contains 4,080 canary errors and 181 stable errors. Corrected B sheds 0 / 30,000. | First-attempt rows, `impact.canary_health`, `impact.shed_rate`, `impact.without_each_exclusion` |
| C, request shedding | **9,000 / 30,000 = 30% shed**. Another 105 / 21,000 eligible requests failed (0.5%, 5× burn). Across both groups 9,105 / 30,000 failed. Canary health is unavailable because C has zero canary requests. | First-attempt rows, `impact.shed_requests`, `impact.observed_requests`, `impact.shed_rate` |
| G, ownership and evidence | Both fields are present in the revision evidence. Six successful self-heals and active controller ownership trigger escalation. G supplies no pending-overflow counter or linked source UO access log. The report withholds definitive pool attribution. The corrected narrative describes ~0.7% ↔ 14% flapping and growing backoff. The single aggregate cannot establish the time series of rates. | CFG-014/014b, MET-G3/G4, LOG-G1/G2, `context.controllers`, refusal guard |

## Window and population assumptions

A contains 4,260 errors in 30,000 eligible requests from 02:00 to 02:05 UTC+06 on December 3, 2026. The measured burn is 142×. If the preceding 55 minutes had **zero errors and the same 100 requests/s**, an hour would contain 360,000 requests, and its burn would be 11.83×. That estimate falls below the 14.4× one-hour threshold. Different prior traffic or failures would change the result. The application reports paging as undetermined. A production page requires measured short **and** long windows. A records commit, merge and sync separately at 01:55:00, 01:55:30 and 01:56:00 local time.

Canary health uses the success fraction among first-attempt canary request observations. Shed rate uses the mesh-rejected fraction among all first-attempt request observations. Both include requests excluded from the stable SLI. A zero denominator yields an unavailable rate. The live gateway path accepts labelled counters for the same populations. A missing canary error series leaves canary health unknown while a complete request population still supports shed rate. The fixture's first-attempt convention relies on its data model. For retries that later succeed, production customer outcomes must come from completed gateway requests.

## Reproduction and coverage

From the repository root, run the following with the starter requirements installed.

```powershell
python -m unittest discover -s tests -p test_missing_scenarios.py -v
python -m unittest discover -s tests -p test_scenario_a.py -v
python -m unittest discover -s tests -p test_live_investigation.py -v
```

Verification result on December 4, 2026: **29 tests passed** across the three commands (11, 17 and 1 respectively). The baseline tests exercise persisted CLI output, independent cohort denominators, missing telemetry, configuration rollback fields, linked evidence, retry counter arithmetic and the five-minute window. The live integration test queries a temporary loopback HTTP metrics server. These runs exercise local fixtures and controlled counter responses. Production traffic, deployed exporter label completeness and historical paging behavior require separate measurements. [Backend cohort calculations](../starter/core/impact.py) · [Attribution](../starter/core/incidents.py) · [Live counters](../starter/observations.py) · [Regression tests](../tests/test_missing_scenarios.py)
