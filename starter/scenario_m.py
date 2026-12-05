"""Investigate and replay the supplied M history without manufacturing recovery."""
from datetime import datetime, timedelta, timezone

from load_fixture import load_advanced


def delta(data, series, start, end):
    origin = datetime.fromisoformat(data["window"]["start"])
    step = data["window"]["step_seconds"]
    first = int((start-origin).total_seconds()/step)
    last = int((end-origin).total_seconds()/step)
    if first < 0 or last >= len(series["values"]) or first >= last:
        raise ValueError("Counter window is outside the fixture.")
    points = series["values"][first:last+1]
    if any(v is None or v < 0 for v in points):
        raise ValueError("Counter window contains missing or invalid samples.")
    return sum(b-a if b >= a else b for a,b in zip(points, points[1:]))


def history(data):
    cuts = [e for e in data["change_events"] if e["source"] == "git"
            and e.get("field") == "trafficPolicy.connectionPool.tcp.maxConnections"
            and int(e["current"]) < int(e["previous"])]
    candidates = []
    for cut in cuts:
        for revert in data["change_events"]:
            if (revert["source"] != "git" or revert.get("path") != cut["path"]
                    or revert.get("field") != cut["field"]
                    or revert.get("previous") != cut["current"]
                    or revert.get("current") != cut["previous"] or revert["at"] <= cut["at"]):
                continue
            syncs = [e for e in data["change_events"] if e["source"] == "gitops"
                     and e.get("revision") == revert["sha"] and e.get("result") == "Succeeded"
                     and e["at"] >= revert["at"]]
            if syncs:
                candidates.append((cut, revert, syncs[0]))
    if len(candidates) != 1:
        raise ValueError("Insufficient evidence for a unique cut, revert and successful sync.")
    return candidates[0]


def recorded_revert(data):
    """True when the telemetry already contains a cut, its revert and a successful sync."""
    try:
        history(data)
        return True
    except (ValueError, KeyError, TypeError):
        return False


def build(data, config):
    cut, revert, sync = history(data)
    target = cut["path"].split("/")[-1].removesuffix(".yaml")
    spans = []
    for resource in data["otlp"]["traces"]["resourceSpans"]:
        for scope in resource["scopeSpans"]:
            for span in scope["spans"]:
                attrs = {a["key"]: next(iter(a["value"].values())) for a in span["attributes"]}
                if (span["kind"] == 3 and attrs.get("server.address") == target
                        and attrs.get("response_flags") == "UO"
                        and datetime.fromtimestamp(int(span["startTimeUnixNano"])/1e9,
                                                   datetime.fromisoformat(cut["at"]).tzinfo)
                        < datetime.fromisoformat(revert["at"])
                        and datetime.fromtimestamp(int(span["startTimeUnixNano"])/1e9,
                                                   datetime.fromisoformat(cut["at"]).tzinfo)
                        >= datetime.fromisoformat(cut["at"])):
                    spans.append(span)
    if not spans:
        raise ValueError("No pre-rollback overflow span supports the candidate change.")
    logs = [log for resource in data["otlp"]["logs"]["resourceLogs"]
            for scope in resource["scopeLogs"] for log in scope["logRecords"]
            if log.get("traceId") == spans[0]["traceId"]]
    if not logs:
        raise ValueError("No log links to the pre-rollback trace.")
    cluster = next(a["value"]["stringValue"] for a in spans[0]["attributes"] if a["key"] == "upstream_cluster")
    metrics = [s for s in data["counters"] if s["name"] == "envoy_cluster_upstream_rq_pending_overflow"
               and s["labels"].get("cluster") == cluster]
    before_end = datetime.fromisoformat(revert["at"])-timedelta(minutes=1)
    if len(metrics) != 1 or delta(data, metrics[0], before_end-timedelta(minutes=5), before_end) <= 0:
        raise ValueError("No matching pre-rollback overflow counter.")
    change = dict(id=cut["sha"], object_kind="DestinationRule", object_name=target,
                  field=cut["field"], previous_value=cut["previous"], current_value=cut["current"],
                  committed_at=cut["at"], author=cut["author"], message=cut["message"])
    return dict(scenario=data["scenario"], reading="Part II advanced fixture",
                window=dict(start=cut["at"], end=revert["at"]), exclusions=config["exclusions"],
                impact=dict(objective=config["services"]["payments-api"]["objective"],
                            error_rate=None, burn_5m=None,
                            reason="Complete gateway-edge customer counts are unavailable in this fixture."),
                attribution=dict(commit=cut["sha"], changes=[change],
                                 metrics=[dict(name=metrics[0]["name"], labels=metrics[0]["labels"],
                                               increase=delta(data, metrics[0], before_end-timedelta(minutes=5), before_end))],
                                 span=spans[0], log=logs[0]),
                proposal={cut["field"]: cut["previous"]}, state="AWAITING_APPROVAL",
                approval_required=True, executed=False,
                reason="Approve replay of the pool restoration recorded in fixture history.",
                fixture_history=dict(revert=revert, sync=sync),
                audit_trail=[dict(event="rollback_replay_proposed", actor="rules-investigator",
                                 recorded_at=datetime.now(timezone.utc).isoformat(),
                                 commit=cut["sha"], state="AWAITING_APPROVAL")])


def verify(report):
    data = load_advanced(report["scenario"])
    cut, revert, sync = history(data)
    if cut["sha"] != report["attribution"]["commit"] or report["proposal"] != {cut["field"]: cut["previous"]}:
        raise ValueError("Saved plan differs from the fixture rollback.")
    # The final timestamp is one step before the exclusive fixture end.
    end = datetime.fromisoformat(data["window"]["start"])+timedelta(
        seconds=(data["window"]["points"]-1)*data["window"]["step_seconds"])
    start = end-timedelta(minutes=5)
    if start < datetime.fromisoformat(sync["at"]):
        raise ValueError("No complete post-sync verification window.")
    target = report["attribution"]["changes"][0]["object_name"]
    evidence = []
    downstream = {}
    overflow = []
    for index, series in enumerate(data["counters"]):
        labels = series["labels"]
        if (series["name"] == "istio_requests_total" and labels.get("destination_service") == target
                and labels.get("response_code") == "503" and labels.get("response_flags") == "-"):
            value = delta(data, series, start, end)
            downstream[labels["reporter"]] = value
        elif (series["name"] == "envoy_cluster_upstream_rq_pending_overflow"
              and target+"." in labels.get("cluster", "")):
            value = delta(data, series, start, end)
            overflow.append(value)
        else:
            continue
        evidence.append(dict(series_index=index, name=series["name"], labels=labels, increase=value))
    if not overflow or set(downstream) != {"source", "destination"}:
        raise ValueError("Missing post-rollback counter evidence.")
    config_ok = report["simulation"]["configuration"] == report["proposal"] and all(v == 0 for v in overflow)
    persists = any(v > 0 for v in downstream.values())
    if not persists:
        raise ValueError("This evidence cannot establish complete customer recovery.")
    return dict(configuration_verified=config_ok, customer_recovered=False, passed=False,
                burn_rate=None, reason="Cause removed, symptom persists." if config_ok else "Restoration unverified.",
                observation=dict(mode="fixture-replay", scenario=report["scenario"], report_id=report["report_id"],
                                 window=dict(start=start.isoformat(), end=end.isoformat()),
                                 revert=revert, sync=sync, counters=evidence),
                retry_hypothesis="Possible retry-sustained overload; direct retry counters are absent.",
                follow_up=dict(action="load_shedding", state="AWAITING_APPROVAL", executed=False,
                               reason="Persistent ledger 503s after successful pool restoration.",
                               scope=target, required_decisions=["traffic scope", "shedding limit", "duration", "undo plan"]))
