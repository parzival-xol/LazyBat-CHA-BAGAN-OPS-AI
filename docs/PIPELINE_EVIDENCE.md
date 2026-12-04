# Collector pipeline evidence

These observations were obtained on 2026-12-04 against the running local Docker
stack: Collector contrib 0.111.0, Prometheus 2.54.1, Loki 3.2.0 and Tempo 2.6.0.
They are integration probes, not claims about customer incident recovery.

`stack/otel-collector.yaml` now includes both required receivers: OTLP and a
Prometheus receiver scraping Collector internal metrics at `127.0.0.1:8888`.
All three pipelines retain memory_limiter/resource/batch. Traces also use
transform and tail_sampling; ERROR traces are kept. The Prometheus exporter
serves OpenMetrics so exemplar loss can be distinguished from absent emission.
The complete configuration passed the image's native validation command:

```powershell
docker compose -f stack/docker-compose.yml run --rm --no-deps otel-collector validate --config=/etc/otelcol/config.yaml
```

A coordinated brief restart loaded the settings. The primary exporter subsequently
reported `otelcol_process_uptime_total` with `job="collector-internal"` and
`otelcol_receiver_accepted_metric_points_total{receiver="prometheus",...}`.

`tools/check_pipeline.py` sends a unique synthetic ERROR trace (CLIENT + SERVER),
a correlated log, and a cumulative metric with an exemplar through OTLP/HTTP.
It then queries each real backend and the exporter's OpenMetrics exposition.
Every run reports actual outbound HTTP call counts and query links. Its requests
have a 3 second timeout and 2 MB response limit; polling defaults to 35 seconds,
configurable up to 90 seconds. Backend indexing is asynchronous; initial 404s
are retried within this bounded read window. No container control occurs in the
checker. Faults require explicit `--fault` selection.

| Probe | Actual run ID / trace ID | Observed evidence |
|---|---|---|
| Three signals, before reload | `baseline-before-restart` / `277b7b4cf4567a390e7e25dad10f617d` | metric 1, log 1, spans 2; HTTP status normalized; 24 outbound calls; no duplicate effects observed; exemplar missing |
| Broken propagation | `broken-propagation-proof` / `e83bb114539be39361be8626f5415d94` | metric 1, log 1, span 1; `trace_incomplete` and `orphan_client_span`; 24 outbound calls |
| Dropped exemplars, after reload | `exporter-exemplar-proof` / `06cce9fb8e492c359f37b37b895d2561` | metric 1, log 1, spans 2; exporter exemplar present, Prometheus exemplar query empty; 24 outbound calls |
| Healthy baseline, after enabling exemplar storage | `healthy-exemplar-proof` / `103ba2c3000f7a1752c9c91b48537a88` | metric 1, log 1, spans 2; stored exemplar; HEALTHY with no gaps; 24 outbound calls |
| 90-second outage recovery | `collector-90s-outage-proof` / `e973c20e777e0fdcb819c26576d170ec` | unavailable for all three signals during outage; resumed HEALTHY, counts 1/1/2, stored exemplar; 24 calls to recover, 5 read-only calls on same-state replay; no duplicate effects observed |
| Split tail sampler | `split-sampler-proof` / `58b6ba1fc73534f10a3368af9407fd4d` | metric 1, log 1, span 1; `trace_incomplete`; exporter exemplar present; 29 outbound calls |

Trace links: [baseline](http://localhost:3200/api/traces/277b7b4cf4567a390e7e25dad10f617d),
[broken propagation](http://localhost:3200/api/traces/e83bb114539be39361be8626f5415d94),
[dropped exemplars](http://localhost:3200/api/traces/06cce9fb8e492c359f37b37b895d2561),
[split sampler](http://localhost:3200/api/traces/58b6ba1fc73534f10a3368af9407fd4d).
These local links require the stack and retained data.

The broken-propagation probe injects the observable consequence of a broken
traceparent: its server starts a new trace, while the client and log retain the
original ID. It does not test an application's W3C header parser. Split sampling
sends the OK client and ERROR server halves to different Collector replicas.
The original 10% random sampler can occasionally retain the OK half; in that
case the checker reports `fault_observed=false` and fails that demonstration.
The recorded run actually lost the client half. The temporary second Collector
was stopped after this test; primary services and existing volumes were retained.

The original shipped Prometheus command lacked `--enable-feature=exemplar-storage`.
That configuration produced the recorded DEGRADED `exemplar_missing` result.
The parent implementation then enabled the flag and recreated Prometheus with
its existing persistent volume. The subsequent healthy baseline and outage
recovery both stored exemplars and reported zero gaps. The historical drop
proof compares actual exporter emission to actual backend absence rather than
assuming the flag alone proves data loss. Reproducing the drop now requires
explicitly disabling exemplar storage and restarting Prometheus first.

Reproduction (each invocation generates a fresh run unless `--state` is used):

```powershell
python tools/check_pipeline.py --fault baseline
python tools/check_pipeline.py --fault broken-traceparent
python tools/check_pipeline.py --fault dropped-exemplars
docker compose -f stack/docker-compose.yml -f stack/faults/docker-compose.faults.yml up -d --no-deps otel-collector-b
python tools/check_pipeline.py --fault split-tail-sampler --endpoint-b http://localhost:14318
docker compose -f stack/docker-compose.yml -f stack/faults/docker-compose.faults.yml stop otel-collector-b
```

For an explicitly coordinated 90-second outage, stop only the primary Collector,
record the actual stop time, run the outage probe with a persistent `--state`
file, then start the Collector at least 90 seconds after the stop. Resume the
same state file with `--fault baseline`. The persisted signal acknowledgements
avoid resending successfully acknowledged signals. Stable metric timestamp,
trace/span IDs and log identity allow the checker to detect duplicated effects.
This checker-local resume proof does not replace the application outbox or
prove behavior when an acknowledgement is lost after backend acceptance.

```powershell
$pipelineState = Join-Path $env:TEMP 'metro-pipeline-outage.json'
docker compose -f stack/docker-compose.yml stop otel-collector
python tools/check_pipeline.py --fault outage --state $pipelineState
# Keep the Collector stopped for at least 90 seconds, then:
docker compose -f stack/docker-compose.yml start otel-collector
python tools/check_pipeline.py --fault baseline --state $pipelineState
python tools/check_pipeline.py --fault baseline --state $pipelineState
```

The primary Collector was stopped at 2026-12-04 13:43:21 UTC and restarted
at or after 13:44:52 UTC, a coordinated outage of at least 91 seconds. During
that interval the outage probe made exactly three failed sends, acknowledged
none, and reported DEGRADED / collector_unavailable. After restart, resuming the
same persisted probe sent its original identifiers/timestamps and reached
HEALTHY: one metric series with counter value 1, one log, two unique spans, and
a stored exemplar. A second same-state invocation made five read-only requests
and no OTLP sends, with identical counts and no observed duplicate effects.
[Recovered trace](http://localhost:3200/api/traces/e973c20e777e0fdcb819c26576d170ec);
[healthy baseline trace](http://localhost:3200/api/traces/103ba2c3000f7a1752c9c91b48537a88).
This demonstrates checker-local spool/replay under an actual Collector outage;
it does not establish application-worker/outbox failover.

Five unit checks cover three-signal generation, missing-data refusal, exemplar
gap detection, partial OTLP rejection and acknowledged-signal resume.
The adapter contracts also include a real Tempo-format regression: Tempo2.6
returns protobuf identifiers as base64; live IDs are canonicalized to hex before
joining to OTLP logs and exemplars.

References: [Collector internal telemetry](https://opentelemetry.io/docs/collector/internal-telemetry/),
[tail-sampling processor](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/main/processor/tailsamplingprocessor/README.md).
The version-pinned native config validation above is authoritative for this image;
current documentation may describe later Collector versions.

Untimed baseline fixture spans retain their documented fixture window as
`window_start` / `window_end`, carry `timestamp_unknown=true`, and yield an
explicit uncertainty gap. Querying an overlapping window includes them without
inventing an exact timestamp; disjoint windows exclude them. A regression also
keeps span IDs distinct from observation IDs when recognizing SERVER children.
