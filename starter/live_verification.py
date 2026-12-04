"""Prometheus adapter for report-scoped, gateway-edge simulation telemetry."""
import json
import math
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen


def collect(report, endpoint, now=None):
    if urlparse(endpoint).scheme not in ("http", "https"):
        raise ValueError("Prometheus URL must use HTTP or HTTPS.")
    execution = next(e for e in report["audit_trail"] if e["event"] == "simulated_rollback_executed")
    boundary = datetime.fromisoformat(execution["recorded_at"]).timestamp()
    end = (now or datetime.now(timezone.utc)).timestamp()
    start = end - 300
    if start < boundary:
        raise ValueError("Wait for five minutes of post-execution Prometheus samples.")
    if "exclusions" not in report:
        raise ValueError("Create a new investigation to save its exclusion policy for live queries.")
    evidence = []
    def query(expression):
        params = urlencode(dict(query=expression, start=start, end=end, step=15))
        with urlopen(endpoint.rstrip("/") + "/api/v1/query_range?" + params, timeout=10) as response:
            payload = json.load(response)
        evidence.append(dict(query=expression, response=payload))
        if (not isinstance(payload, dict) or payload.get("status") != "success" or payload.get("warnings")
                or payload.get("data", {}).get("resultType") != "matrix"):
            raise ValueError("Prometheus returned an error, warning or invalid range result.")
        result = payload["data"].get("result")
        if not isinstance(result, list):
            raise ValueError("Prometheus returned invalid series.")
        return result

    series = {}
    for name in ("http_requests_total", "http_requests_errors_total", "incident_simulated_configuration"):
        selector = name + '{report_id="' + str(report["report_id"]) + '",service="payments-api",source="gateway-edge"}'
        values, timestamps = query(selector), query("timestamp(" + selector + ")")
        if not values or len(values) != len(timestamps):
            raise ValueError("Missing Prometheus telemetry or scrape timestamps.")
        for item in values:
            labels = {k:v for k,v in item["metric"].items() if k != "__name__"}
            matching = [t for t in timestamps if {k:v for k,v in t["metric"].items()
                                                  if k != "__name__"} == labels]
            if len(matching) != 1:
                raise ValueError("Ambiguous telemetry timestamps.")
            points, stamps = item["values"], matching[0]["values"]
            if len(points) != 21 or len(stamps) != 21:
                raise ValueError("Incomplete five-minute telemetry window.")
            samples = []
            for index, ((at, value), (stamp_at, raw_stamp)) in enumerate(zip(points, stamps)):
                value, stamp = float(value), float(raw_stamp)
                if (not all(math.isfinite(x) for x in (at, value, stamp, stamp_at))
                        or abs(at-(start+index*15)) > 0.1 or at != stamp_at
                        or not 0 <= at-stamp <= 30 or stamp < boundary):
                    raise ValueError("Stale, non-finite or pre-rollback telemetry.")
                if samples and not 0 < stamp-samples[-1][0] <= 30:
                    raise ValueError("Repeated samples or a scrape gap in telemetry.")
                samples.append((stamp, value))
            if samples[-1][0]-samples[0][0] < 299:
                raise ValueError("Less than five minutes of observed samples.")
            key = tuple(sorted(labels.items()))
            if (name, key) in series:
                raise ValueError("Duplicate telemetry series.")
            series[name, key] = samples

    total = errors = 0.0
    configuration = {}
    for (name, key), samples in series.items():
        labels = dict(key)
        if name == "incident_simulated_configuration":
            field = labels.get("field")
            if field not in report["proposal"] or field in configuration:
                raise ValueError("Unexpected or duplicate configuration gauge.")
            if any(v != samples[-1][1] for _,v in samples):
                raise ValueError("Configuration changed during verification.")
            if not samples[-1][1].is_integer():
                raise ValueError("Configuration limits must be integers.")
            configuration[field] = str(int(samples[-1][1]))
            continue
        if name != "http_requests_total":
            continue
        try:
            row = dict(is_canary={"true": True, "false": False}[labels["is_canary"]],
                       mesh_rejected={"true": True, "false": False}[labels["mesh_rejected"]],
                       attempt_number=int(labels["attempt_number"]))
        except (KeyError, ValueError) as error:
            raise ValueError("Request metrics need exclusion labels.") from error
        if row["attempt_number"] < 1:
            raise ValueError("Attempt number must be positive.")
        excluded = any(rule["enabled"] and all(
            row[k[:-3]] > v if k.endswith("_gt") else row[k] == v
            for k,v in rule["match"].items()) for rule in report["exclusions"])
        failure_samples = series.get(("http_requests_errors_total", key))
        if failure_samples is None:
            raise ValueError("An explicit error counter is required for each request counter.")
        def increase(points):
            if any(v < 0 for _,v in points):
                raise ValueError("Negative request counter.")
            return sum(b-a if b >= a else b for (_,a),(_,b) in zip(points, points[1:]))
        requests, failures = increase(samples), increase(failure_samples)
        if failures > requests:
            raise ValueError("Errors exceed observed traffic.")
        if not excluded:
            total += requests
            errors += failures
    request_keys = {key for name,key in series if name == "http_requests_total"}
    if request_keys != {key for name,key in series if name == "http_requests_errors_total"}:
        raise ValueError("Request and error counter label sets differ.")
    if set(configuration) != set(report["proposal"]):
        raise ValueError("Missing configuration telemetry.")
    return dict(mode="live-prometheus", source="gateway-edge", scenario=report["scenario"],
                report_id=report["report_id"], eligible=total, errors=errors,
                window=dict(start=datetime.fromtimestamp(start, timezone.utc).isoformat(),
                            end=datetime.fromtimestamp(end, timezone.utc).isoformat()),
                configuration=configuration, telemetry=dict(endpoint=endpoint, evidence=evidence))
