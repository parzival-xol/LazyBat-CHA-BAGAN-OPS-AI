"""Ordered recovery ladder (R4): every incident gets a plan, least to most invasive.

Each action carries an idempotency class, a reversibility assessment and a blast
radius. Only idempotent, reversible actions that do not target a recent human or
emergency change, and that no self-healing controller owns, may run without
approval. "Restart the service that looks broken" is never a step.
"""
import hashlib
import json
from copy import deepcopy
from datetime import datetime

from . import lifecycle as lc
from .events import record

LEVELS = ('retry_with_backoff', 'refresh', 'circuit_break', 'fall_back', 'roll_back', 'quarantine', 'escalate')

CLASSES = {
    'retry_with_backoff': ('idempotent', 'reversible'),
    'refresh': ('idempotent', 'reversible'),
    'circuit_break': ('idempotent', 'reversible'),
    'fall_back': ('idempotent', 'reversible'),
    'roll_back': ('idempotent', 'reversible'),
    'quarantine': ('idempotent', 'reversible'),
    'escalate': ('idempotent', 'not applicable'),
}


def _holds(report):
    """Reasons recorded by the safety checks that require a human."""
    holds = []
    for event in report.get('audit_trail', []):
        holds += [g.get('reason') for g in event.get('guards', []) if g.get('guard') != 'operator_approval']
    if report.get('refusal'):
        holds.append(report['refusal'].get('reason') or report['refusal'].get('guard'))
    return [h for h in holds if h]


def _action(level, action, target, blast_radius, reason, holds=(), approval=None):
    idempotency, reversibility = CLASSES[level]
    auto = level == 'escalate' or (idempotency == 'idempotent' and reversibility == 'reversible'
                                   and not holds and approval is None)
    return dict(ladder_level=level, rank=LEVELS.index(level), action=action, target=target,
                idempotency_class=idempotency, reversibility=reversibility, blast_radius=blast_radius,
                requires_approval=not auto,
                approval_reason=None if auto else (approval or '; '.join(holds)),
                autonomy_required='L3' if auto else 'L2', reason=reason,
                executable=level == 'roll_back' or action in EXECUTORS)


def build_plan(report):
    """Assemble the ladder plan from what the investigation established."""
    impact = report.get('impact') or {}
    blast = report.get('blast_radius') or {}
    cause = report.get('attribution') or {}
    holds = _holds(report)
    steps = []
    pods = blast.get('pods') or []
    if report.get('replica_evidence') and pods:
        steps.append(_action('quarantine', 'remove_pod_from_endpoints', 'Pod/' + pods[0], dict(pods=pods),
                             'One replica is failing while its peers serve normally; take it out of rotation.',
                             approval='Quarantine changes live endpoints; a service owner confirms the pod.'))
    if report.get('retry_counters') or impact.get('retry_counters'):
        routes = blast.get('routes') or []
        retry_change = next((c for c in cause.get('changes') or [] if 'retries' in str(c.get('field'))), None)
        retry_target = (f"{retry_change.get('object_kind')}/{retry_change.get('object_name')}" if retry_change
                        else 'VirtualService/payments-to-ledger')
        steps.append(_action('circuit_break', 'reduce_retry_budget', retry_target,
                             dict(routes=routes), 'Retries amplify upstream load; cap retries on the affected routes.',
                             approval='Retry policy is mesh configuration owned by the platform team.'))
    canary = (impact.get('canary_health') or {})
    if report.get('canary_evidence') or canary.get('success_rate') == 0:
        canary_routes = (report.get('canary_evidence') or {}).get('routes') or []
        canary_target = canary_routes[0]['route'] if len(canary_routes) == 1 else 'Rollout/payments-api'
        steps.append(_action('fall_back', 'shift_canary_weight_to_stable', canary_target,
                             dict(subset='canary'), 'The canary subset fails while stable traffic is healthy.',
                             approval='Changing rollout weights is owned by the service team.'))
    if cause.get('changes') and report.get('proposal'):
        change = cause['changes'][0]
        target = f"{change.get('object_kind', 'DestinationRule')}/{change.get('object_name')}"
        channel = 'git_pull_request' if report.get('refusal') else 'restore_fields'
        steps.append(_action('roll_back', channel, target, dict(objects=[target], fields=sorted(report['proposal'])),
                             f"Restore {', '.join(sorted(report['proposal']))} to the values before commit {cause.get('commit')}.",
                             holds=holds, approval=None if holds else 'Configuration restoration requires operator approval.'))
    if report.get('shedding_evidence'):
        steps.append(_action('escalate', 'review_rate_limit_policy', 'mesh local rate limiter', dict(scope='edge'),
                             'Shed requests are protective; do not reverse limits on the evidence of excluded traffic.'))
    if not any(s['ladder_level'] == 'escalate' for s in steps):
        reason = ('Automatic handling stopped; a human owns the outcome.' if report.get('state') == 'ESCALATED'
                  else 'Hand the incident to a human if the steps above do not restore the indicator.')
        steps.append(_action('escalate', 'page_owner', 'on-call engineer', dict(), reason))
    steps.sort(key=lambda s: s['rank'])
    for index, step in enumerate(steps, 1):
        step['order'] = index
    return dict(order='least to most invasive', levels=list(LEVELS), actions=steps,
                restart_proposed=False,
                note='Restarting or scaling the service that reports errors is never proposed as a first step.')


# Executing a ladder step --------------------------------------------------------------------------------
#
# A rollback runs through the attributed-change proposal (core/incidents.py). Every other ladder step
# runs through the functions below: select -> approve or reject -> execute -> verify -> close, with undo
# for reversible steps. All are pure; the application persists the result and dispatches execution
# through the outbox. A step's effect is report-local simulation, like the rollback's.

MAX_BLAST_PODS = 1
ACTIVE = ('AWAITING_APPROVAL', 'APPROVED', 'EXECUTED')


def _serving(context):
    return ((context.get('mesh') or {}).get('pods') or {}).get(context.get('service'), [])


def _quarantine_check(report, step, context):
    pods = step['blast_radius'].get('pods') or []
    if len(pods) != MAX_BLAST_PODS:
        return 'Quarantine must target exactly one evidenced pod.'
    if not report.get('replica_evidence'):
        return 'Quarantine requires replica-level failure evidence.'
    serving = _serving(context)
    if pods[0] not in serving:
        return f'{pods[0]} is not among the serving replicas recorded for this incident.'
    if len(serving) - 1 < 1:
        return 'Quarantine would remove the last serving replica.'
    return None


def _quarantine_snapshot(step, context):
    return dict(endpoints=sorted(_serving(context)))


def _quarantine_apply(step, before):
    pod = step['blast_radius']['pods'][0]
    if pod not in before['endpoints']:
        raise ValueError(f'{pod} is no longer in the endpoints; quarantine precondition failed.')
    after = dict(endpoints=[p for p in before['endpoints'] if p != pod])
    return after, dict(excluded_pods=[pod])


def _quarantine_undo(step, before, after):
    return dict(endpoints=sorted(before['endpoints']))


def _canary_route(step, context):
    routes = [r for r in (context.get('mesh') or {}).get('active_canary_routes') or [] if r.get('route') == step['target']]
    return routes[0] if len(routes) == 1 else None


def _fall_back_check(report, step, context):
    if not report.get('canary_evidence'):
        return 'Falling back requires evidence that the canary subset fails while stable traffic is healthy.'
    route = _canary_route(step, context)
    if route is None:
        return f"No single active canary route matches {step['target']}."
    if not route.get('weight_percent'):
        return 'The canary already receives no traffic.'
    return None


def _fall_back_snapshot(step, context):
    route = _canary_route(step, context)
    return dict(route=route['route'], subset=route.get('subset', 'canary'), canary_weight_percent=route['weight_percent'])


def _fall_back_apply(step, before):
    if not before['canary_weight_percent']:
        raise ValueError('The canary weight is already zero; fall-back precondition failed.')
    after = dict(before, canary_weight_percent=0)
    return after, dict(route=before['route'], canary_weight_percent=0)


def _retry_check(report, step, context):
    counters = report.get('retry_counters') or (report.get('impact') or {}).get('retry_counters')
    if not counters or not counters.get('retries'):
        return 'A circuit break requires measured retry amplification.'
    policy = (context.get('mesh') or {}).get('retry_policy') or {}
    if type(policy.get('attempts')) is not int or policy['attempts'] <= 0:
        return 'No active retry budget is recorded for the target route.'
    return None


def _retry_snapshot(step, context):
    policy = context['mesh']['retry_policy']
    return dict(route=step['target'], retry_attempts=policy['attempts'], retry_on=policy.get('retry_on'))


def _retry_apply(step, before):
    if not before['retry_attempts']:
        raise ValueError('Retries are already disabled; circuit-break precondition failed.')
    after = dict(before, retry_attempts=0)
    return after, dict(route=before['route'], retry_attempts=0)


def _restore(step, before, after):
    return deepcopy(before)


# Steps the simulation can execute. Each has a precondition check, an effect and a compensation.
EXECUTORS = {
    'remove_pod_from_endpoints': dict(check=_quarantine_check, snapshot=_quarantine_snapshot, apply=_quarantine_apply,
                                      undo=_quarantine_undo, undo_action='restore_pod_to_endpoints',
                                      target_field='quarantined_pod_requests'),
    'shift_canary_weight_to_stable': dict(check=_fall_back_check, snapshot=_fall_back_snapshot, apply=_fall_back_apply,
                                          undo=_restore, undo_action='restore_canary_weight',
                                          target_field='canary_requests'),
    'reduce_retry_budget': dict(check=_retry_check, snapshot=_retry_snapshot, apply=_retry_apply,
                                undo=_restore, undo_action='restore_retry_budget',
                                target_field='retried_requests'),
}


def active(report):
    execution = report.get('ladder_execution') or {}
    return execution if execution.get('status') in ACTIVE else None


def step_digest(execution):
    plan = dict(step=execution['step'], attempt=execution['attempt'], before=execution['before'])
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


def select_step(report, order, actor, reason, context):
    """Propose one ladder step for approval.

    `context` carries the recorded mesh context (`mesh`: pods, canary routes, retry policy), the affected
    `service` and the current `autonomy` level.
    """
    if report.get('git_saga'):
        raise ValueError('A Git remediation is in progress; finish or escalate it first.')
    if report.get('executed'):
        raise ValueError('An action is already executed; undo or verify it before planning another step.')
    status = lc.current(report)
    if status in (lc.EXECUTING, lc.VERIFYING, lc.RESOLVED, lc.ESCALATED):
        raise ValueError(f'A ladder step cannot be planned while the incident is {status}.')
    steps = (report.get('recovery_plan') or {}).get('actions') or []
    step = next((s for s in steps if s.get('order') == order), None)
    if step is None:
        raise ValueError('Select a step by its order in the recovery ladder plan.')
    if step['ladder_level'] == 'roll_back':
        raise ValueError('A rollback runs through the attributed-change approval; approve the reviewed plan instead.')
    executor = EXECUTORS.get(step['action'])
    if executor is None:
        raise ValueError(f"{step['action']} is not executable in this simulation; it stays a recommendation.")
    refusal = executor['check'](report, step, context)
    if refusal:
        raise ValueError(refusal)
    previous = report.get('ladder_execution')
    if previous:
        report.setdefault('ladder_history', []).append(previous)
    execution = dict(step=deepcopy(step), status='AWAITING_APPROVAL', attempt=len(report.get('ladder_history', [])) + 1,
                     before=executor['snapshot'](step, context), planned_by=actor, reason=reason)
    execution['digest'] = step_digest(execution)
    report['ladder_execution'] = execution
    for stale in ('approval', 'rejection', 'verification', 'approval_requested_at'):
        report.pop(stale, None)
    report.update(approval_required=True, recovery_verified=False)
    if status in (lc.NEEDS_REVIEW, lc.DETECTED):
        lc.move(report, lc.ATTRIBUTING, actor, 'Operator selected a ladder step from the recorded evidence.')
    if lc.current(report) == lc.ATTRIBUTING:
        lc.move(report, lc.ATTRIBUTED, actor, f"Operator accepted the evidence for {step['ladder_level']}: {step['reason']}")
    if lc.current(report) == lc.AWAITING_APPROVAL:
        lc.move(report, lc.PLANNING, actor, 'A different ladder step replaces the pending plan.')
    proposed = dict(ladder_level=step['ladder_level'], action=step['action'], step_target=step['target'],
                    plan_digest=execution['digest'])
    if lc.current(report) == lc.PLANNING:
        record(report, 'plan_proposed', actor, reason, **proposed)
    else:
        lc.advance(report, lc.PLANNING, actor, reason, **proposed)
    if not step['requires_approval'] and context.get('autonomy') == 'L3':
        execution.update(status='APPROVED', approved_by='policy')
        report['approval'] = dict(actor='policy', plan_digest=execution['digest'], autonomy='L3')
        report['approval_required'] = False
        return lc.move(report, lc.EXECUTING, 'policy', 'Auto-eligible step at autonomy L3.', plan_digest=execution['digest'])
    return lc.move(report, lc.AWAITING_APPROVAL, actor, step.get('approval_reason') or 'Step requires approval.',
                   plan_digest=execution['digest'])


def decide_step(report, decision, actor, reason, expected_digest=None):
    execution = active(report)
    if not execution or execution['status'] != 'AWAITING_APPROVAL' or lc.current(report) != lc.AWAITING_APPROVAL:
        raise ValueError('No ladder step is awaiting approval.')
    if decision == 'approve':
        if expected_digest != execution['digest']:
            raise ValueError('The reviewed plan changed or its digest was not supplied. Reload before approval.')
        execution.update(status='APPROVED', approved_by=actor)
        report['approval'] = dict(actor=actor, plan_digest=execution['digest'])
        report['approval_required'] = False
        return lc.move(report, lc.EXECUTING, actor, reason, plan_digest=execution['digest'])
    execution.update(status='REJECTED', rejected_by=actor)
    report['rejection'] = dict(actor=actor, reason=reason, plan_digest=execution['digest'])
    report['approval_required'] = False
    record(report, 'approval_rejected', actor, reason, plan_digest=execution['digest'])
    return lc.move(report, lc.NEEDS_REVIEW, actor, 'Ladder step rejected; a human must review the plan.')


def execute_step(report, actor, reason):
    execution = active(report)
    status = lc.current(report)
    if not execution:
        raise ValueError('No ladder step is planned.')
    if status == lc.VERIFYING and execution['status'] == 'EXECUTED':
        return report  # Idempotent replay: the effect is already applied.
    if status != lc.EXECUTING or execution['status'] != 'APPROVED':
        raise ValueError(f'Execution requires an approved step. Current state: {status}.')
    if report.get('approval', {}).get('plan_digest') != step_digest(execution):
        raise ValueError('Plan changed after approval. Execution refused.')
    step = execution['step']
    before = deepcopy(execution['before'])
    after, configuration = EXECUTORS[step['action']]['apply'](step, before)
    report['simulation'] = dict(mode='report-local', action=step['action'], before=before, after=after,
                                configuration=configuration, configuration_verified=True,
                                customer_recovery='unverified')
    execution.update(status='EXECUTED', executed_by=actor, after=after)
    report.update(executed=True, recovery_verified=False)
    record(report, 'action_executed', actor, reason, before=before, after=after, action=step['action'],
           target=step['target'], ladder_level=step['ladder_level'], plan_digest=execution['digest'])
    return lc.move(report, lc.VERIFYING, actor, f"{step['ladder_level']} applied in simulation; waiting for the indicator.")


def verify_step(report, observation, actor, reason):
    """Cause removed (the step's effect observed) and symptom resolved (burn at or under 1) are checked separately."""
    execution = active(report)
    status = lc.current(report)
    if not execution or execution['status'] != 'EXECUTED' or status not in (lc.VERIFYING, lc.PLANNING):
        raise ValueError('Verification requires an executed ladder step.')
    if not isinstance(observation, dict):
        raise ValueError('Observation must be a JSON object.')
    executor = EXECUTORS[execution['step']['action']]
    if (observation.get('report_id') != report['report_id'] or observation.get('scenario') != report['scenario']
            or observation.get('mode') != 'simulation' or observation.get('source') != 'gateway-edge'):
        raise ValueError('Observation must identify this report, scenario, simulation and gateway-edge.')
    try:
        start = datetime.fromisoformat(observation['window']['start'])
        end = datetime.fromisoformat(observation['window']['end'])
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ValueError('Observation timestamps require time zones.')
        if start < datetime.fromisoformat(report['window']['end']) or (end - start).total_seconds() < 300:
            raise ValueError("Supply at least five minutes of observations after the step's fixture time.")
        previous = (report.get('verification') or {}).get('observation')
        if previous and end <= datetime.fromisoformat(previous['window']['end']):
            raise ValueError('Supply a newer observation window.')
        total, errors = observation['eligible'], observation['errors']
        target = observation[executor['target_field']]
        configuration = observation['configuration']
    except (KeyError, TypeError) as error:
        raise ValueError(f"Observation needs window, eligible, errors, configuration and {executor['target_field']}.") from error
    if (type(total) is not int or type(errors) is not int or type(target) is not int
            or total <= 0 or not 0 <= errors <= total or target < 0):
        raise ValueError('eligible must be positive, errors between zero and eligible, and the target count non-negative.')
    cause_removed = configuration == report['simulation']['configuration'] and target == 0
    burn = (errors / total) / (1 - report['impact']['objective'])
    recovered = burn <= 1
    passed = cause_removed and recovered
    report['verification'] = dict(
        observation=deepcopy(observation), configuration_verified=cause_removed, customer_recovered=recovered,
        objective=report['impact']['objective'], error_rate=errors / total, burn_rate=burn, passed=passed,
        plan_digest=execution['digest'], ladder_level=execution['step']['ladder_level'],
        reason=('Recovery verified in simulation telemetry.' if passed
                else 'Cause removed, symptom persists.' if cause_removed
                else f"The step's effect is not observed ({executor['target_field']}={target})."))
    report['simulation']['customer_recovery'] = 'recovered' if recovered else 'unhealthy'
    if status == lc.PLANNING:
        lc.move(report, lc.VERIFYING, actor, 'Re-observe the executed step with a newer window.')
    report['recovery_verified'] = passed
    if passed:
        record(report, 'recovery_verified', actor, report['verification']['reason'], burn_rate=burn,
               objective=report['impact']['objective'], window=observation['window'])
        return report
    return lc.move(report, lc.PLANNING, actor, report['verification']['reason'],
                   cause_removed=cause_removed, symptom_resolved=recovered)


def close_step(report, actor, reason):
    execution = active(report)
    verification = report.get('verification') or {}
    if (not execution or lc.current(report) != lc.VERIFYING or not report.get('recovery_verified')
            or not verification.get('passed') or verification.get('plan_digest') != execution['digest']
            or verification.get('objective') != report['impact']['objective']):
        raise ValueError('Closure requires successful verification of the executed step under the current objective.')
    recovery = verification['observation']
    report['budget_consumption'] = dict(
        baseline_errors=report['impact'].get('errors'), baseline_eligible=report['impact'].get('eligible'),
        baseline_window=report['window'], recovery_errors=recovery.get('errors'),
        recovery_eligible=recovery.get('eligible'), recovery_window=recovery.get('window'),
        objective=report['impact']['objective'], complete_30_day_window=False,
        scope='Recorded disjoint baseline and recovery windows; intervening telemetry may be missing')
    closure = dict(actor=actor, reason=reason, budget_consumption=deepcopy(report['budget_consumption']),
                   verification_window=recovery.get('window'), ladder_level=execution['step']['ladder_level'])
    report.setdefault('closures', []).append(closure)
    return lc.move(report, lc.RESOLVED, actor, reason, closure=closure)


def undo_step(report, actor, reason):
    """Apply the step's compensation. The incident returns to planning with no active mitigation."""
    execution = active(report)
    if not execution or execution['status'] != 'EXECUTED' or lc.current(report) not in (lc.VERIFYING, lc.PLANNING):
        raise ValueError('Only an executed, unresolved ladder step can be undone.')
    executor = EXECUTORS[execution['step']['action']]
    current = report['simulation']['after']
    restored = executor['undo'](execution['step'], execution['before'], current)
    report['simulation'].update(after=restored, configuration=dict(), undone_by=actor, customer_recovery='unverified')
    execution.update(status='UNDONE', undone_by=actor, undo_reason=reason)
    report.update(executed=False, recovery_verified=False)
    report.pop('approval', None)
    record(report, 'action_executed', actor, reason, before=current, after=restored, action=executor['undo_action'],
           target=execution['step']['target'], compensation_of=execution['step']['action'], plan_digest=execution['digest'])
    if lc.current(report) == lc.VERIFYING:
        lc.move(report, lc.PLANNING, actor, reason, event='plan_reopened')
    return report
