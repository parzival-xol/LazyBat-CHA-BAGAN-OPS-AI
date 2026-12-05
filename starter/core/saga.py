"""Git remediation policy and state transitions; no side-effecting dependencies."""
import hashlib
import json
import math
import re
from copy import deepcopy
from datetime import datetime


DEFAULT_POLICY = {"human_recency_seconds": 1800, "emergency_pattern": r"EMERGENCY-",
                  "max_blast_radius": 1, "min_autonomy": "L2"}


def plan_digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def human_recency(context, policy):
    change = context.get("change", {})
    author = change.get("author", change.get("user", ""))
    if not author or "unknown" in author.lower():
        return "human_recency", "Authorship is unknown; manual review required."
    if "[bot]" in author or author.startswith("system:serviceaccount:"):
        return None
    try:
        age = (datetime.fromisoformat(context["now"]) - datetime.fromisoformat(
            change.get("at", change.get("committed_at", "")))).total_seconds()
    except (ValueError, KeyError, TypeError):
        return "human_recency", "Human change age is unknown; manual review required."
    if age < policy["human_recency_seconds"]:
        return "human_recency", f"Human author {author}; change age {age:g}s; held for review."


def emergency(context, policy):
    change = context.get("change", {})
    if change.get("is_emergency") or re.search(policy["emergency_pattern"], change.get("message", "")):
        return "emergency", "Emergency target held: " + str(change.get("change_record", "missing change-record ID"))


def self_heal_ownership(context, policy):
    if context.get("mode") != "git_pr":
        for controller in context.get("controllers", []):
            suspended=any(w.get('controller')==controller.get('name') and w.get('kind')=='deny'
                and w.get('active',w.get('active_at_end',False)) and w.get('manual_sync') is False
                and (not w.get('applications') or controller.get('app',context.get('app')) in w['applications'] or '*' in w['applications'])
                for w in context.get('sync_windows',[]))
            if (controller.get("self_heal") or controller.get("interval")) and not suspended:
                return "self_heal_ownership", f"{controller['name']} owns this object; direct writes would be reverted."


def sync_window(context, policy):
    if context.get('mode')!='git_pr':return None
    for window in context.get("sync_windows", []):
        applications = window.get("applications", [])
        if applications and context.get("app") and context["app"] not in applications and "*" not in applications:
            continue
        if window.get("kind") == "deny" and window.get("active", window.get("active_at_end", False)):
            return "sync_window", f"{window.get('controller', 'GitOps')} deny sync window active; wait for an allowed window."


def idempotency(context, policy):
    if not context.get("key"):
        return "idempotency", "A nonempty idempotency key is required."
    if context.get("idempotency_class") != "idempotent" or context.get("reversible") is not True:
        return "idempotency", "Execution must be idempotent and have a recorded compensation."


def blast_radius(context, policy):
    radius = context.get("blast_radius")
    if not isinstance(radius, (int, float)) or isinstance(radius, bool) or not math.isfinite(radius) or radius < 0 or radius > policy["max_blast_radius"]:
        return "blast_radius", "Blast radius exceeds policy or is unknown."


def autonomy_level(context, policy):
    if (context.get("kill_switch") or context.get("autonomy") not in ("L0", "L1", "L2", "L3")
            or context.get("autonomy", "L0") < policy["min_autonomy"]):
        return "autonomy_level", "Autonomy or kill switch holds execution for a human."


def approval(context, policy):
    if context.get("approved") is not True:
        return "approval", "A named human must approve the exact Git plan; no automatic approval."
    if context.get("plan_digest") and context.get("approved_digest") != context["plan_digest"]:
        return "approval", "Approval does not match the exact plan."


GUARDS = (human_recency, emergency, self_heal_ownership, sync_window,
          idempotency, blast_radius, autonomy_level, approval)


def safety_chain(context, policy=None, guards=None):
    policy = dict(DEFAULT_POLICY, **(policy or {}))
    checks = []
    for guard in GUARDS if guards is None else guards:
        refusal = guard(context, policy)
        checks.append({"guard": refusal[0] if refusal else guard.__name__, "allowed": not bool(refusal)})
        if refusal:
            return dict(allowed=False, guard=refusal[0], reason=refusal[1], checks=checks)
    return dict(allowed=True, guard=None, reason="All safety guards passed.", checks=checks)


def plan_git_remediation(data, change, now=None):
    """Restore one field, retaining every later change and its change-record ID."""
    context = data.get("context", {})
    later = [deepcopy(c) for c in data.get("change_events", [])
             if c.get("source") == "git" and c.get("path") == change.get("path")
             and c.get("sha") != change.get("sha")
             and c.get("at", "") > change.get("at", "")]
    conflicts = [c for c in later if c.get("field") == change.get("field")]
    controllers = [c for c in context.get("controllers", [])
                   if not c.get("path") or c["path"] == change.get("repo")]
    risks = []
    for controller in controllers:
        interval = re.fullmatch(r"(\d+)([smh])", controller.get("interval", ""))
        if interval:
            seconds = int(interval[1]) * {"s": 1, "m": 60, "h": 3600}[interval[2]]
            risks.append(dict(controller=controller["name"], within_seconds=seconds,
                              reason="An out-of-band cluster fix can silently regress on reconciliation; restore Git desired state."))
    plan = dict(method="field_restore", mode="git_pr", change=deepcopy(change),
                patch=dict(path=change.get("path"), field=change.get("field"),
                           expected=change.get("current"), value=change.get("previous")),
                preserved_changes=later, silent_regression=risks,
                idempotency_class="idempotent", reversible=True, blast_radius=1,
                ladder_level="roll_back", requires_approval=True,
                stages=["safety_chain", "revert_pr", "human_approval", "ci", "sync_confirmed", "verify"])
    safety_context = dict(plan, now=now or data["window"]["end"], controllers=controllers,
                          sync_windows=context.get("sync_windows", []), key="proposal",
                          autonomy="L2", approved=False,
                          app=controllers[0].get("app") if controllers else None)
    plan["safety"] = safety_chain(safety_context, context.get("safety_policy"))
    if conflicts:
        plan["safety"] = dict(allowed=False, guard="precondition",
                              reason="A later change modifies the target field; review instead of reverting it.", checks=[])
    if change.get("source") != "git" and plan["safety"]["guard"] == "approval":
        plan["safety"] = dict(allowed=False, guard="git_provenance",
                              reason="No Git change for this field; reconcile the Kubernetes audit change with its owner.", checks=[])
    return plan


def new_saga(plan, key):
    if not key:
        raise ValueError("idempotency key required")
    return dict(key=key, plan=deepcopy(plan), plan_digest=plan_digest(plan), status="PLANNED",
                revision=None, completed=[], events=[], compensations=[])


def advance_saga(state, event, payload=None):
    """Return a new state; the caller atomically persists it and dispatches its commands."""
    result = deepcopy(state)
    payload = deepcopy(payload or {})
    if state["status"] in ("ESCALATED", "VERIFIED"):
        raise ValueError("Saga is terminal; a human must create a new plan")
    if event in ("fail", "timeout"):
        result["status"] = "ESCALATED"
    elif event == "open_pr" and state["status"] == "PLANNED":
        safety = state["plan"].get("safety", {})
        # A recent human change may be proposed for review; approval still gates execution.
        if safety.get("guard") not in (None, "approval", "human_recency"):
            raise ValueError("Safety guard holds plan: " + safety["guard"])
        if not payload.get("revision") or not payload.get("pr"):
            raise ValueError("PR and immutable revision required")
        result.update(status="AWAITING_APPROVAL", revision=payload["revision"], pr=payload["pr"])
        result["completed"].append({"action": "close_pr", "revision": payload["revision"], "pr": payload["pr"]})
    elif event == "approve" and state["status"] == "AWAITING_APPROVAL":
        if payload.get("plan_digest") != state["plan_digest"] or not all(payload.get(k) for k in ("actor", "role", "at", "rationale")):
            raise ValueError("Named human, role, time, rationale and exact plan digest required")
        result["status"] = "AWAITING_CI"
        result["completed"].append({"action": "revoke_approval", "actor": payload["actor"]})
    elif event == "ci_pass" and state["status"] == "AWAITING_CI":
        if payload.get("revision") != state["revision"]:
            raise ValueError("CI revision differs from approved PR")
        result["status"] = "AWAITING_SYNC"
        result["completed"].append({"action": "invalidate_ci", "revision": state["revision"]})
    elif event == "sync_confirmed" and state["status"] == "AWAITING_SYNC":
        if payload.get("revision") != state["revision"]:
            raise ValueError("Sync revision differs from approved and CI-checked PR")
        if payload.get("deny_window"):
            raise ValueError("sync_window: deny window is active")
        result["status"] = "VERIFYING"
        result["completed"].append({"action": "undo_sync", "revision": state["revision"]})
    elif event == "verify" and state["status"] == "VERIFYING":
        verified = (all(payload.get(k) is True for k in ("cause_removed", "symptom_resolved", "hold_satisfied"))
                    and isinstance(payload.get("evidence"), list) and bool(payload["evidence"]))
        result["status"] = "VERIFIED" if verified else "ESCALATED"
    else:
        raise ValueError(f"Invalid saga transition: {state['status']} -> {event}")
    if result["status"] == "ESCALATED":
        result["compensations"] = list(reversed(result["completed"]))
    result["events"].append(dict(event=event, payload=payload, status=result["status"]))
    return result


def compensate_saga(state, handlers):
    """Run the emitted reverse-order compensation commands and retain every outcome.

    Handlers are idempotent driven-port calls; the caller persists each returned state.
    """
    if state["status"] != "ESCALATED":
        raise ValueError("Only an escalated saga may compensate")
    result = deepcopy(state)
    records = result.setdefault("compensation_results", [])
    for index, command in enumerate(state["compensations"]):
        if any(r["index"] == index and r["status"] == "completed" for r in records):
            continue
        try:
            outcome = handlers[command["action"]](deepcopy(command))
            held=isinstance(outcome,dict) and str(outcome.get('status','')).lower() in ('held','refused')
            record = dict(index=index, command=deepcopy(command), status="held" if held else "completed", result=outcome)
        except Exception as error:
            record = dict(index=index, command=deepcopy(command), status="failed", error=str(error))
        records.append(record)
        result["events"].append(dict(event="compensation", payload=deepcopy(record), status="ESCALATED"))
    return result


# Incident status that corresponds to each Git saga status.
SAGA_TO_INCIDENT = {"PLANNED": "PLANNING", "AWAITING_APPROVAL": "AWAITING_APPROVAL", "AWAITING_CI": "EXECUTING",
                    "AWAITING_SYNC": "EXECUTING", "VERIFYING": "VERIFYING", "VERIFIED": "VERIFYING",
                    "ESCALATED": "ESCALATED"}


def align_incident(report, actor, reason):
    """Move the incident lifecycle along with its Git saga, one legal step at a time."""
    from . import lifecycle as lc
    from .events import record
    saga = report.get("git_saga") or {}
    target = SAGA_TO_INCIDENT.get(saga.get("status"))
    if not target:
        return report
    status = lc.current(report)
    if status == lc.RESOLVED:
        return report
    if target == lc.ESCALATED:
        return lc.move(report, lc.ESCALATED, actor, reason or "Git remediation failed; compensations queued.")
    if status == lc.ESCALATED:
        lc.move(report, lc.PLANNING, actor, "A human resumed the incident with a Git-native plan.")
    elif status == lc.NEEDS_REVIEW:
        lc.move(report, lc.ATTRIBUTING, actor, "Operator supplied a Git restoration for review.")
    if lc.current(report) == lc.ATTRIBUTING:
        lc.move(report, lc.ATTRIBUTED, actor, "Operator selected an evidence-supported restoration field.")
    if lc.current(report) == lc.EXECUTING and target in (lc.PLANNING, lc.AWAITING_APPROVAL):
        return report
    if target == lc.PLANNING and lc.current(report) in (lc.AWAITING_APPROVAL, lc.PLANNING):
        return report
    lc.advance(report, target, actor, reason)
    if saga.get("status") == "VERIFIED" and not report.get("recovery_verified"):
        report["recovery_verified"] = True
        record(report, "recovery_verified", actor, "Git remediation verified: cause removed, symptom resolved, hold satisfied.")
    return report
