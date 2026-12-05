"""Bounded, operator-approved admission policy in report-local simulation."""
import hashlib
import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from . import lifecycle as lc
from .events import record as record_event


def digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


def record(report, event, actor, reason, now):
    follow = report["follow_up"]
    report["audit_trail"].append(dict(
        event=event, actor=actor, rationale=reason, recorded_at=now.isoformat(),
        report_id=report["report_id"], plan=deepcopy(follow["plan"]),
        admission_policy=deepcopy(report["simulation"].get("admission_policy")),
        plan_digest=digest(follow["plan"]), follow_up_state=follow["state"],
        incident_state=report["state"], executed=follow["executed"]))


def expire(report, now=None):
    now = now or datetime.now(timezone.utc)
    follow = report.get("follow_up", {})
    if follow.get("state") == "EXECUTED" and now >= datetime.fromisoformat(follow["expires_at"]):
        report["simulation"]["admission_policy"] = follow["before"]
        follow["state"] = "EXPIRED"
        follow["policy_changed_at"] = now.isoformat()
        follow["fixture_effective_at"] = report["verification"]["observation"]["window"]["end"]
        report["recovery_verified"] = False
        lc.move(report, lc.VERIFYING, "simulation-clock", "Load shedding expired; previous admission policy restored.")
        record(report, "load_shedding_expired", "simulation-clock",
               "Duration elapsed; restored previous admission policy.", now)
        return True
    return False


def transition(report, action, actor, reason, plan=None, now=None):
    now = now or datetime.now(timezone.utc)
    if not actor or not actor.strip() or not reason or not reason.strip():
        raise ValueError("Supply a non-empty --actor and --reason.")
    follow = report.get("follow_up")
    if not follow or not report.get("executed"):
        raise ValueError("Verify persistent symptoms after an executed rollback before planning load shedding.")
    state = lc.current(report)
    permitted = {"plan": (lc.PLANNING, lc.AWAITING_APPROVAL, lc.EXECUTING), "approve": (lc.AWAITING_APPROVAL,),
                 "reject": (lc.AWAITING_APPROVAL,), "execute": (lc.EXECUTING, lc.VERIFYING), "undo": (lc.VERIFYING,)}
    if action in permitted and state not in permitted[action]:
        raise ValueError(f"Load shedding {action} is not available while the incident is {state}.")
    if action == "plan":
        if follow["state"] not in ("AWAITING_APPROVAL", "APPROVED"):
            raise ValueError("This follow-up can no longer be edited.")
        if (not isinstance(plan, dict) or not isinstance(plan.get("route"), str)
                or not plan["route"].startswith("/") or any(c.isspace() for c in plan["route"])
                or type(plan.get("admit_percent")) is not int or not 1 <= plan["admit_percent"] <= 99
                or type(plan.get("duration_seconds")) is not int or not 1 <= plan["duration_seconds"] <= 86400):
            raise ValueError("Supply --route /path, --admit-percent 1..99 and --duration-seconds 1..86400.")
        plan = dict(plan, target=follow["scope"], action="load_shedding",
                    undo="restore_previous_admission_policy")
        follow["plan"] = plan
        follow.pop("approval", None)
        follow["state"] = "AWAITING_APPROVAL"
    else:
        if "plan" not in follow:
            raise ValueError("Define the follow-up plan before approval or execution.")
        if action in ("approve", "reject"):
            if follow["state"] != "AWAITING_APPROVAL":
                raise ValueError("Follow-up is not awaiting approval.")
            follow["state"] = "APPROVED" if action == "approve" else "REJECTED"
            if action == "approve":
                follow["approval"] = dict(actor=actor, plan_digest=digest(follow["plan"]))
        elif action == "execute":
            if follow["state"] not in ("APPROVED", "EXECUTED"):
                raise ValueError("Load shedding requires its own approval.")
            if follow["approval"]["plan_digest"] != digest(follow["plan"]):
                raise ValueError("Follow-up plan changed after approval.")
            policy = dict(enabled=True, target=follow["plan"]["target"],
                          route=follow["plan"]["route"], admit_percent=follow["plan"]["admit_percent"])
            if follow["state"] == "EXECUTED":
                if report["simulation"]["admission_policy"] != policy:
                    raise ValueError("Simulated policy drifted after execution.")
                return report
            follow["before"] = report["simulation"].get("admission_policy", {"enabled": False})
            report["simulation"]["admission_policy"] = policy
            follow["executed"] = True
            follow["state"] = "EXECUTED"
            follow["executed_at"] = follow["policy_changed_at"] = now.isoformat()
            follow["expires_at"] = (now+timedelta(seconds=follow["plan"]["duration_seconds"])).isoformat()
            follow["fixture_effective_at"] = report["verification"]["observation"]["window"]["end"]
        elif action == "undo":
            if follow["state"] != "EXECUTED":
                raise ValueError("Undo requires active simulated load shedding.")
            report["simulation"]["admission_policy"] = follow["before"]
            follow["state"] = "UNDONE"
            follow["policy_changed_at"] = now.isoformat()
            follow["fixture_effective_at"] = report["verification"]["observation"]["window"]["end"]
        else:
            raise ValueError("Unknown follow-up action.")
    report["simulation"]["customer_recovery"] = "unverified"
    report["recovery_verified"] = False
    actor, reason = actor.strip(), reason.strip()
    if action == "plan":
        if state == lc.EXECUTING:
            lc.move(report, lc.PLANNING, actor, "Follow-up plan edited; its approval is revoked.")
        if lc.current(report) == lc.PLANNING:
            lc.move(report, lc.AWAITING_APPROVAL, actor, reason, plan=deepcopy(follow["plan"]))
        record_event(report, "plan_proposed", actor, reason, ladder_level="circuit_break_single_route",
                     plan=deepcopy(follow["plan"]), plan_digest=digest(follow["plan"]))
    elif action == "approve":
        lc.move(report, lc.EXECUTING, actor, reason, plan_digest=digest(follow["plan"]))
    elif action == "reject":
        record_event(report, "approval_rejected", actor, reason, plan_digest=digest(follow["plan"]))
        lc.move(report, lc.PLANNING, actor, "Follow-up plan rejected; the executed rollback is kept.")
    elif action == "execute":
        record_event(report, "action_executed", actor, reason, before=follow["before"],
                     after=report["simulation"]["admission_policy"], action="load_shedding",
                     ladder_level="circuit_break_single_route", target=follow["plan"]["target"])
        lc.move(report, lc.VERIFYING, actor, "Load shedding applied in simulation; waiting for recovery.")
    elif action == "undo":
        record_event(report, "action_executed", actor, reason, action="undo_load_shedding",
                     before=dict(admission_policy="active"), after=report["simulation"]["admission_policy"])
    record(report, "load_shedding_"+action, actor, reason, now)
    return report
