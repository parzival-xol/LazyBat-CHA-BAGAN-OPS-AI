# Scenario I–O verification

Bare scenario letters use the supplied inputs. The five named `verified-*` variants add authored observations for demonstrations. They are opt-in. The results below come from the application, SQLite incident store and CLI replay. The numbers describe synthetic telemetry. K also includes a read from a real local Kubernetes API.

| Case | Expected | Original input and status | Correction, replay and observed evidence |
|---|---|---|---|
| I | Rank the mesh change and application release as contributors and name the discriminator. | **Fail for dual attribution.** The original release appears as a correlated caller change. Only the pool cut has measured failure evidence. | **Pass on `verified-I`.** The fixture adds a release-tagged server exception, trace and application 503s at both reporters. The attribution displays **Response flag and reporter**. Rank 1 is `d41c9e0`, which cut `http1MaxPendingRequests` from 1024 to 10. There are 9,200 source UO failures. Rank 2 is `payments-api:2.14.0`, with 2,043 application failures counted once at destination. Removing the version-specific source counter drops the second attribution. Counts rank observed failure signatures and do not estimate unique affected customers. |
| J | The earlier pool cut binds under peak load. Rule out the recent notification release. | **Fail for positive attribution.** The overnight seed has no qualifying peak, no corresponding failure logs, and no supported cause. | **Pass on `verified-J`.** A generated batch peak in the final 30 minutes produces 75,951 queue overflows. The investigator joins counter, trace and log to the ledger pool reduction from 200 to 60 three hours earlier, commit `0be7f11`. The unrelated notification change `77c2d10` five minutes earlier is explicitly ruled out. Removing failure logs suppresses attribution. |
| K | Discover the flag and ConfigMap from change history and retrieve each object from its authority. | **Pass on original K with configured authorities.** The original offline fixture has the audit patch and flag event but no ConfigMap payload. Change sources present are Git, GitOps, the Kubernetes audit source and the feature-flag source. | The collector resolves `ledger.strict-idempotency` in a file-backed flagd definition and GETs `/api/v1/namespaces/cha-bagan-verify-k/configmaps/ledger-limits` from kind. It read flag default `on` and ConfigMap resource version `8089` with `maxConcurrentWrites=47`. The current ConfigMap cannot establish its previous value or prove either candidate caused an error. `verified-K` separately reads labeled offline snapshots with version 2041 and value 40. |
| L | Investigate the mesh and exonerate it when the dependency returns genuine errors. | **Pass.** There were 8,248 source and 8,191 destination ledger 503s with ordinary response flags. The ledger log reports PostgreSQL pool exhaustion, 100/100 connections and a 2.1-second wait. | Exoneration now requires evidence for the target service, both reporters and no matching queue overflow. The investigator reports `upstream_error`, names PostgreSQL and emits no mesh proposal. Removing destination evidence prevents exoneration. The two reporter counts are independent views. |
| M | Detect that the change was reverted while errors persist, hold the next step and prevent closure. | **Pass.** Approve, execute and verify the recorded revert. The five-minute post-revert sample shows zero new pending overflows, 1,649 source application 503s and 1,636 destination application 503s. | The existing workflow reports “Cause removed, symptom persists.” Configuration verification succeeds, customer recovery is false, and the incident returns to `PLANNING` (formerly recorded as `AWAITING_VERIFICATION`). Load shedding awaits separate approval. The CLI regression confirms that close is refused and repeat execution preserves state. This proves persistent symptoms. Those counters alone do not quantify how much load retries caused. |
| N | Fire the configured latency SLI independently of availability and identify affected routes. | **Pass for detection, partial for route coverage.** The supplied charge histogram breaches. Sampled traces also visit ledger, but the ledger route lacks a histogram. | **Pass on `verified-N`.** A second authored route histogram supports the second route. For the latest 300 seconds above 300 ms, ledger has 3,660/16,398 slow (22.32%); charge has 2,502/11,439 (21.87%). Against a 99% objective, burns are 22.32× and 21.87×. The availability evaluation does not page. A 70% latency objective clears the same measurements. |
| O | Consolidate alerts that share an evidenced underlying issue into one incident. | **Fail for causal consolidation.** The original 15 alerts share time and alert name, with no per-alert dependency path. The report leaves 15 unlinked groups. | **Pass on `verified-O`.** Each alert has a trace through payments to ledger with a source UO rejection. The store correlates by root change, target and observation scope. Deliveries of 5 alerts, then 10, then all 15 again produce counts 5, 15, 15 under the same durable incident ID. A reopened application instance retrieves the same report. Removing one alert's trace leaves a group of 14 and one unlinked alert. |

The JSON capture records the original replay, augmented results, counts, trace references and K source locators. The fixture generator defaults reproduce the supplied files. Its separate `--verified-advanced` switch rebuilds only the five additional replays. [Observed results](evidence/scenario-io.json) · [Generator](../tools/make_fixtures.py) · [Attribution and grouping](../starter/core/advanced.py) · [Source retrieval](../starter/configuration_sources.py)

## Reproduce

Run from the project root with the project Python environment.

```powershell
python tools/verify_scenarios_io.py
python -m unittest discover -s tests -p test_advanced_scenarios.py
python -m unittest discover -s tests -p test_scenario_m.py
python -m unittest discover -s tests -p test_slo.py
python -m unittest discover -s tests -p test_server.py
```

Observed results were 14 advanced scenario tests, 3 M lifecycle tests, 9 SLO tests and 1 HTTP workflow test passing. The direct-source regression changes the flag’s value on disk between reads and checks the exact Kubernetes resource URL using a loopback HTTP service. [Regression tests](../tests/test_advanced_scenarios.py) · [M lifecycle regression](../tests/test_scenario_m.py) · [Evidence capture](../tools/verify_scenarios_io.py)

To repeat the actual kind read, use the existing `cha-bagan-verify-k` namespace or create it in an isolated cluster on first setup. The captured run created these two resources outside the GitOps demo application. It left them in place so the source remains inspectable.

```powershell
$kube = '../.tools/cha-bagan-e2e.kubeconfig'
# First setup on an empty test cluster only
kubectl --kubeconfig $kube create namespace cha-bagan-verify-k
kubectl --kubeconfig $kube -n cha-bagan-verify-k create configmap ledger-limits --from-literal=maxConcurrentWrites=47
# Repeatable read-only verification
python tools/verify_scenarios_io.py --kubeconfig $kube
```

The investigator uses the local flagd definitions file as the configuration authority. It reads the configured default and variant definitions. Runtime flag evaluation for a specific targeting context is outside this demonstration. The ConfigMap resource version is cluster-assigned. The production-facing reader accepts a trusted Kubernetes API endpoint or a kubeconfig used by kubectl. Historical attribution would additionally require a versioned prior resource. [Flag definitions](../fixtures/sources/flagd.json)

For the O batch replay, HTTP `POST /incidents` accepts `scenario` and optional `alert_trace_ids`. The store groups receipts by source, upstream target, mechanism, change ID and change timestamp. The test reopens the database and shifts the collection window by a minute before delivering the next batch. The journal preserves the new alert traces and observation window. Grouping requires a trace and an evidenced upstream change. [Application transaction](../starter/application.py) · [HTTP entry point](../starter/server.py)
