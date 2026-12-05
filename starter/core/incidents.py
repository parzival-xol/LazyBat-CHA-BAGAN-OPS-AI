"""Incident arithmetic, attribution and lifecycle, independent of transports."""
import hashlib
import json
import math
import re
from copy import deepcopy
from datetime import datetime, timezone
from contextlib import nullcontext
from .impact import enrich, assign_severity
from .ladder import build_plan
from .advanced import investigate as investigate_advanced
from .pipeline import Pipeline,StageResult
from . import lifecycle as lc
from .events import record

def measure(data, config, service_id='payments-api'):
    service = config["services"][service_id]
    objective = service["objective"]
    if not 0 < objective < 1:
        raise ValueError("SLO objective must be between 0 and 1")
    rules = [r for r in config["exclusions"] if r["enabled"]]
    counts = {r["id"]: 0 for r in rules}
    removed_alone = {key: [0, 0] for key in counts}
    total = errors = 0
    routes = set()
    for row in data["requests"]:
        if row["service"] != service_id:
            continue
        hits = []
        for rule in rules:
            match = rule["match"]
            if all(row[k[:-3]] > v if k.endswith("_gt") else row[k] == v
                   for k, v in match.items()):
                hits.append(rule["id"])
                counts[rule["id"]] += 1
        failed = row["outcome"] == "error"
        if len(hits) == 1:
            pair = removed_alone[hits[0]]
            pair[0] += failed
            pair[1] += 1
        if not hits:
            total += 1
            errors += failed
            if failed:
                routes.add(row["route"])
    rate = errors / total if total else None
    return dict(errors=errors, eligible=total, excluded=counts, objective=objective,
                error_rate=rate, burn_5m=round(rate / (1-objective), 6) if total else None,
                affected_routes=sorted(routes),
                without_each_exclusion={k: [errors+e, total+n] for k,(e,n) in removed_alone.items()},
                paging="Undetermined: corrected fixture covers only five minutes.")


def investigate(data):
    candidates = []
    for span in data["trace_spans"]:
        a = span["attributes"]
        if (span["span_kind"], a.get("http.response.status_code"), a.get("response_flags")) != ("CLIENT", 503, "UO"):
            continue
        target, cluster = a["server.address"], a["upstream_cluster"]
        logs = [log for log in data["log_lines"] if log["trace_id"] == span["trace_id"]
                and log["upstream_cluster"] == cluster and log["response_flags"] == "UO"
                and log["reporter"] == "source"]
        metrics = [m for m in data["metric_series"] if m["labels"].get("cluster") == cluster
                   and m["labels"].get("reporter", "source") == "source" and m["value"] > 0
                   and m["name"] in ("envoy_cluster_upstream_cx_overflow", "envoy_cluster_upstream_rq_pending_overflow")]
        if not logs or not any(m["name"] == "envoy_cluster_upstream_rq_pending_overflow" for m in metrics):
            continue
        groups = {}
        fields = {"trafficPolicy.connectionPool.tcp.maxConnections",
                  "trafficPolicy.connectionPool.http.http1MaxPendingRequests"}
        for rev in data["config_revisions"]:
            if (rev["object_kind"] == "DestinationRule" and rev["object_name"] == target
                    and rev["field"] in fields and int(rev["current_value"]) < int(rev["previous_value"])
                    and rev.get("synced_at") and datetime.fromisoformat(rev["synced_at"]) <= datetime.fromisoformat(logs[0]["timestamp"])):
                groups.setdefault(rev["commit_sha"], []).append(rev)
        for commit, revisions in groups.items():
            if any(r["field"] == "trafficPolicy.connectionPool.http.http1MaxPendingRequests" for r in revisions):
                candidates.append(dict(commit=commit, changes=revisions, metrics=metrics,
                                       log=logs[0], span=span))
    return candidates[0] if len({c["commit"] for c in candidates}) == 1 else None


def run(data, config, stage=None):
    stage=stage or (lambda name:nullcontext())
    if 'counters' in data:
        with stage('attribute'):
            return finalize(investigate_advanced(data, config,stage), config)
    def decision(value):
        report=decide(data,config,value['impact'],value['cause'])
        return StageResult(report,stop=True,reason=report['reason'])
    pipeline=Pipeline([
        ('observe',lambda value:StageResult(dict(impact=measure(data,config)))),
        ('attribute',lambda value:StageResult(dict(value,cause=investigate(data)))),
        ('decide',decision)],stage)
    result=pipeline.run(data)
    result.value['stages']=result.trajectory
    return finalize(result.value, config)


def finalize(report, config):
    """Severity from measured impact, then the ordered recovery ladder plan."""
    assign_severity(report, config)
    report['recovery_plan'] = build_plan(report)
    return report


def decide(data,config,impact,cause):
    report = dict(scenario=data["scenario"], exclusions=config["exclusions"], reading=data["reading"], window=data["window"], impact=impact,
                  attribution=cause, state="NEEDS_REVIEW", executed=False)
    if enrich(report, data):
        return report
    canary_spans = [s for s in data["trace_spans"]
                    if s["span_kind"] == "CLIENT" and s["status_code"] == "ERROR"
                    and s["attributes"].get("subset") == "canary"]
    canary_metrics = [m for m in data["metric_series"]
                      if m["name"] == "http_requests_errors_total"
                      and m["labels"].get("rollout") == "canary" and m["value"] > 0]
    canary_logs = [log for log in data["log_lines"]
                   if any(log["trace_id"] == span["trace_id"] for span in canary_spans)]
    if canary_spans and canary_metrics and canary_logs:
        report["canary_evidence"] = dict(metrics=canary_metrics, spans=canary_spans,
                                         logs=canary_logs,
                                         routes=data["context"].get("active_canary_routes", []))
    if impact["burn_5m"] is not None and impact["burn_5m"] < 1:
        report["state"] = lc.DETECTED
        report["reason"] = "Eligible traffic is within the configured SLO in this five-minute window."
        return report
    if not cause:
        report["reason"] = "Insufficient evidence for a unique pool change."
        return report
    rev = cause["changes"][0]
    decision_time = data["context"].get("decision_time", data["window"]["end"])
    age = (datetime.fromisoformat(decision_time) -
           datetime.fromisoformat(rev["committed_at"])).total_seconds() / 60
    report["proposal"] = {r["field"]: r["previous_value"] for r in cause["changes"]}
    report["mechanism"] = "Pending-queue overflow rejects requests with source-side 503 UO."
    report["state"] = "AWAITING_APPROVAL"
    holds = []
    if age < config["safety"]["human_change_hold_minutes"] and not rev["author"].startswith("ci-bot"):
        holds.append(dict(guard="human_recency",
                          reason=f"Recent human change by {rev['author']}, {age:g} minutes old."))
    if any(r.get("is_emergency") or re.search(config["safety"]["emergency_pattern"], r["message"])
           for r in cause["changes"]):
        holds.append(dict(guard="emergency_change", reason="Emergency change requires human approval."))
    if not holds:
        holds.append(dict(guard="operator_approval", reason="Local investigation requires operator approval."))
    report["reason"] = " ".join(h["reason"] for h in holds)
    report["approval_required"] = True
    report["audit_trail"] = [dict(
        event="automatic_remediation_held", decision_time=decision_time,
        recorded_at=datetime.now(timezone.utc).isoformat(), actor="rules-investigator",
        principal=rev["author"], change_age_minutes=age, commit=rev["commit_sha"],
        evidence_ids=[r["id"] for r in cause["changes"]] +
                     [m["id"] for m in cause["metrics"]] + [cause["log"]["id"], cause["span"]["id"]],
        guards=holds, proposal=report["proposal"], state=report["state"], executed=False)]
    return report


def plan_digest(report):
    if not report.get('attribution') or not report.get('proposal'):
        raise ValueError('This report has no rollback proposal.')
    plan = {"changes": report["attribution"]["changes"], "proposal": report["proposal"]}
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


def verify_recovery(report, observation, live=False):
    """Validate a supplied aggregate observation on the simulation's fixture timeline."""
    if not isinstance(observation, dict):
        raise ValueError("Observation must be a JSON object.")
    if (observation.get("report_id") != report["report_id"]
            or observation.get("scenario") != report["scenario"]
            or observation.get("mode") != ("live-prometheus" if live else "simulation")
            or observation.get("source") != "gateway-edge"):
        raise ValueError("Observation must identify this report, scenario, simulation and gateway-edge.")
    try:
        start = datetime.fromisoformat(observation["window"]["start"])
        end = datetime.fromisoformat(observation["window"]["end"])
        baseline_end = datetime.fromisoformat(report["window"]["end"])
        follow = report.get("follow_up", {})
        if follow.get("executed"):
            baseline_end = max(baseline_end, datetime.fromisoformat(follow["fixture_effective_at"]))
        if live:
            baseline_end = datetime.fromisoformat(next(
                e["recorded_at"] for e in report["audit_trail"]
                if e["event"] == "simulated_rollback_executed"))
            if follow.get("policy_changed_at"):
                baseline_end = max(baseline_end, datetime.fromisoformat(follow["policy_changed_at"]))
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ValueError("Observation timestamps require time zones.")
        if start < baseline_end or (end-start).total_seconds() < 300:
            raise ValueError("Supply at least five minutes of observations after the rollback's fixture time.")
        previous = report.get("verification", {}).get("observation")
        if previous and end <= datetime.fromisoformat(previous["window"]["end"]):
            raise ValueError("Supply a newer observation window.")
        total, errors = observation["eligible"], observation["errors"]
        numeric_types = (int, float) if live else (int,)
        if (type(total) not in numeric_types or type(errors) not in numeric_types
                or not math.isfinite(total) or not math.isfinite(errors)
                or total <= 0 or not 0 <= errors <= total):
            raise ValueError("eligible must be positive and errors must be between zero and eligible.")
        configuration = observation["configuration"]
        if not isinstance(configuration, dict):
            raise ValueError("configuration must be an object.")
    except (KeyError, TypeError) as error:
        raise ValueError("Observation is missing required fields or has invalid types.") from error
    expected = report["proposal"]
    config_ok = configuration == expected and report["simulation"]["configuration"] == expected
    burn = (errors / total) / (1-report["impact"]["objective"])
    recovered = burn <= 1
    return dict(observation=deepcopy(observation), configuration_verified=config_ok,
                objective=report['impact']['objective'],
                error_rate=errors/total, burn_rate=burn, customer_recovered=recovered,
                passed=config_ok and recovered,
                plan_digest=plan_digest(report),
                reason="Recovery verified in simulation telemetry." if config_ok and recovered
                else "Cause removed, symptom persists." if config_ok else "Configuration restoration is unverified.")


def transition(report, action, actor, reason, observation=None, live=False, fixture_history=False, fixture_verifier=None):
    """Apply a human decision or an atomic, report-local simulated rollback through the lifecycle."""
    if action not in ('approve','reject','execute','verify','close'):
        raise ValueError('Unknown incident action.')
    if action=='execute' and report.get('refusal'):
        raise ValueError(report['refusal'].get('reason','Safety guard refuses out-of-band execution.'))
    if not actor or not actor.strip() or not reason or not reason.strip():
        raise ValueError("Supply a non-empty --actor and --reason.")
    if not report.get("proposal") or not report.get("attribution"):
        raise ValueError("This report has no rollback proposal.")
    actor, reason = actor.strip(), reason.strip()
    state = lc.current(report)
    if action in ("approve", "reject"):
        if state != lc.AWAITING_APPROVAL:
            raise ValueError(f"Cannot {action} a report in {state}.")
        if report.get("executed"):
            raise ValueError("The rollback was already executed; review the follow-up plan instead.")
        report["approval_required"] = False
        if action == "approve":
            report["approval"] = dict(actor=actor, plan_digest=plan_digest(report))
            lc.move(report, lc.EXECUTING, actor, reason, plan_digest=plan_digest(report))
        else:
            report["rejection"] = dict(actor=actor, reason=reason, plan_digest=plan_digest(report))
            record(report, "approval_rejected", actor, reason, plan_digest=plan_digest(report))
            lc.move(report, lc.NEEDS_REVIEW, actor, "Plan rejected; a human must review the attribution or plan.")
    elif action in ("verify", "close"):
        if report.get("approval", {}).get("plan_digest") != plan_digest(report):
            raise ValueError("Plan changed after approval.")
        if action == "verify":
            if state not in (lc.VERIFYING, lc.PLANNING) or not report["executed"]:
                raise ValueError("Verification requires an executed rollback.")
            if fixture_history:
                if report.get("follow_up", {}).get("executed"):
                    raise ValueError("Fixture history predates load shedding. Supply fresh recovery observations.")
                if not report.get("fixture_history"):
                    raise ValueError("This report carries no recorded post-rollback history; supply fresh observations.")
                report["verification"] = fixture_verifier(report)
                report["verification"]["plan_digest"] = plan_digest(report)
                report.setdefault("follow_up", deepcopy(report["verification"]["follow_up"]))
            else:
                report["verification"] = verify_recovery(report, observation, live=live)
            if state == lc.PLANNING:
                lc.move(report, lc.VERIFYING, actor, "Re-observe the executed action with a newer window.")
            verification = report["verification"]
            report["simulation"]["customer_recovery"] = (
                "recovered" if verification["customer_recovered"] else "unhealthy")
            report["recovery_verified"] = bool(verification["passed"])
            if verification["passed"]:
                record(report, "recovery_verified", actor, verification["reason"],
                       burn_rate=verification.get("burn_rate"), objective=verification.get("objective"),
                       window=(verification.get("observation") or {}).get("window"))
            else:
                lc.move(report, lc.PLANNING, actor, verification["reason"],
                        cause_removed=verification.get("configuration_verified"),
                        symptom_resolved=verification.get("customer_recovered"))
        else:
            verification = report.get("verification", {})
            if report.get("follow_up", {}).get("state") == "EXECUTED":
                raise ValueError("Undo temporary load shedding and verify recovery before closure.")
            if (state != lc.VERIFYING or not report.get("recovery_verified") or not verification.get("passed")
                    or verification.get('objective')!=report['impact']['objective']
                    or verification.get("plan_digest") != plan_digest(report)
                    or report["simulation"]["configuration"] != report["proposal"]):
                raise ValueError("Closure requires successful post-rollback verification.")
            recovery=verification.get('observation',{})
            report['budget_consumption']=dict(
                baseline_errors=report['impact'].get('errors'),baseline_eligible=report['impact'].get('eligible'),
                baseline_window=report['window'],recovery_errors=recovery.get('errors'),
                recovery_eligible=recovery.get('eligible'),recovery_window=recovery.get('window'),
                objective=report['impact']['objective'],scope='Recorded disjoint baseline and recovery windows; intervening telemetry may be missing',
                complete_30_day_window=False)
            closure = dict(actor=actor, reason=reason, budget_consumption=deepcopy(report['budget_consumption']),
                           verification_window=recovery.get('window'))
            report.setdefault('closures', []).append(closure)
            lc.move(report, lc.RESOLVED, actor, reason, closure=closure)
    else:
        if state not in (lc.EXECUTING, lc.VERIFYING):
            raise ValueError(f"Execution requires approval. Current state: {state}.")
        if report["approval"]["plan_digest"] != plan_digest(report):
            raise ValueError("Plan changed after approval. Execution refused.")
        changes = [c for c in report["attribution"]["changes"] if c["field"] in report["proposal"]]
        expected = {r["field"]: r["current_value"] for r in changes}
        restored = {r["field"]: r["previous_value"] for r in changes}
        if report["proposal"] != restored:
            raise ValueError("Proposal must restore the attributed fields to their previous values.")
        if state == lc.VERIFYING:
            if report["simulation"]["configuration"] != restored:
                raise ValueError("Simulated configuration differs from the completed rollback.")
            return report
        before = report.get("simulation", {}).get("configuration", expected)
        if before != expected:
            raise ValueError("Simulated configuration changed. Rollback precondition failed.")
        report["simulation"] = dict(mode="report-local", before=before, configuration=restored,
                                    configuration_verified=True, customer_recovery="unverified")
        report["executed"] = True
        report["recovery_verified"] = False
        target = changes[0]["object_kind"]+"/"+changes[0]["object_name"] if changes and changes[0].get("object_kind") else None
        record(report, "action_executed", actor, reason, before=before, after=restored,
               action="roll_back", target=target, ladder_level="roll_back", plan_digest=plan_digest(report))
        lc.move(report, lc.VERIFYING, actor, "Rollback applied in simulation; waiting for the indicator to recover.")
    report["reason"] = reason
    report.setdefault("audit_trail", []).append(dict(
        event={"approve": "human_approved", "reject": "human_rejected",
               "execute": "simulated_rollback_executed",
               "verify": "post_rollback_verified", "close": "human_closed"}[action],
        recorded_at=datetime.now(timezone.utc).isoformat(), actor=actor,
        rationale=reason, report_id=report["report_id"],
        commit=report["attribution"]["commit"], proposal=report["proposal"],
        plan_digest=plan_digest(report), previous_state=state, state=report["state"],
        executed=report["executed"]))
    if action == "verify":
        report["audit_trail"][-1]["verification"] = deepcopy(report["verification"])
    if action=='close':
        report['audit_trail'][-1]['budget_consumption']=deepcopy(report['budget_consumption'])
    return report
