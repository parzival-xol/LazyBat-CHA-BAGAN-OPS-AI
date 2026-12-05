"""Section 9 incident lifecycle as a State pattern.

`move` is the only legal way to change an incident's status. Each status is a
state object that names the statuses it may hand over to; a transition that is
not listed raises `IllegalTransition`, and the store refuses to persist a status
that did not come through `move`. Every transition records domain events.

Transitions beyond the Section 9 table are listed in `EXTENSIONS`, each with
the reason it exists.
"""
from copy import deepcopy

from .events import record

DETECTED = 'DETECTED'
ATTRIBUTING = 'ATTRIBUTING'
ATTRIBUTED = 'ATTRIBUTED'
NEEDS_REVIEW = 'NEEDS_REVIEW'
PLANNING = 'PLANNING'
AWAITING_APPROVAL = 'AWAITING_APPROVAL'
EXECUTING = 'EXECUTING'
VERIFYING = 'VERIFYING'
RESOLVED = 'RESOLVED'
ESCALATED = 'ESCALATED'

STATUSES = (DETECTED, ATTRIBUTING, ATTRIBUTED, NEEDS_REVIEW, PLANNING, AWAITING_APPROVAL,
            EXECUTING, VERIFYING, RESOLVED, ESCALATED)

# Older stored snapshots used workflow-specific names. They are read as their Section 9 equivalent.
LEGACY = {'APPROVED': EXECUTING, 'AWAITING_VERIFICATION': VERIFYING, 'READY_TO_CLOSE': VERIFYING,
          'CLOSED': RESOLVED, 'REJECTED': NEEDS_REVIEW, 'OBSERVED': DETECTED}

# Transitions added to the Section 9 table, and why.
EXTENSIONS = {
    (PLANNING, VERIFYING): 'Re-observe an action that has already been executed, after a failed verification.',
    (AWAITING_APPROVAL, PLANNING): 'A rejected or edited follow-up plan returns to planning; the executed action is kept.',
    (EXECUTING, PLANNING): 'Editing or correcting an approved plan before dispatch revokes the approval.',
    (DETECTED, ESCALATED): 'Automatic handling can stop at any step (R15 budget, timeout or kill).',
    (ATTRIBUTING, ESCALATED): 'Automatic handling can stop at any step (R15 budget, timeout or kill).',
    (ATTRIBUTED, ESCALATED): 'Automatic handling can stop at any step (R15 budget, timeout or kill).',
    (NEEDS_REVIEW, ESCALATED): 'Automatic handling can stop at any step (R15 budget, timeout or kill).',
    (AWAITING_APPROVAL, ESCALATED): 'An approval request that times out escalates; it never auto-approves (R15).',
    (ATTRIBUTED, NEEDS_REVIEW): 'An earlier operator correction or an operator question requires review.',
    (PLANNING, NEEDS_REVIEW): 'The operator corrects the attribution while a plan is being prepared.',
}


class IllegalTransition(ValueError):
    """Raised when a status change is not allowed from the current status."""


class IncidentState:
    """One lifecycle status: what it may hand over to, and how entering it is described."""
    name = None
    next = frozenset()
    meaning = ''

    def entered_event(self, previous):
        return None

    def guard(self, report, target, details):
        """Return a refusal reason, or None when the transition may proceed."""
        return None


class Detected(IncidentState):
    name, next = DETECTED, frozenset({ATTRIBUTING, ESCALATED})
    meaning = 'The platform found an anomaly. The cause is not yet claimed.'

    def entered_event(self, previous):
        return 'incident_detected'


class Attributing(IncidentState):
    name, next = ATTRIBUTING, frozenset({ATTRIBUTED, NEEDS_REVIEW, ESCALATED})
    meaning = 'Evidence is being correlated.'

    def entered_event(self, previous):
        return {RESOLVED: 'incident_reopened', NEEDS_REVIEW: 'review_input_received'}.get(previous, 'attribution_started')


class Attributed(IncidentState):
    name, next = ATTRIBUTED, frozenset({PLANNING, NEEDS_REVIEW, ESCALATED})
    meaning = 'A specific cause is claimed with evidence and at least one ruled-out alternative.'

    def entered_event(self, previous):
        return 'cause_attributed'


class NeedsReview(IncidentState):
    name, next = NEEDS_REVIEW, frozenset({ATTRIBUTING, ESCALATED})
    meaning = 'The platform could not attribute, or is asking a human to choose.'

    def entered_event(self, previous):
        return 'cause_declined' if previous == ATTRIBUTING else 'review_requested'


class Planning(IncidentState):
    name, next = PLANNING, frozenset({AWAITING_APPROVAL, EXECUTING, NEEDS_REVIEW, ESCALATED, VERIFYING})
    meaning = 'A remediation ladder plan is being assembled.'

    def entered_event(self, previous):
        return {VERIFYING: 'verification_failed', ESCALATED: 'incident_resumed',
                EXECUTING: 'plan_reopened', AWAITING_APPROVAL: 'plan_reopened'}.get(previous, 'plan_proposed')

    def guard(self, report, target, details):
        if target == VERIFYING and not report.get('executed'):
            return 'Only an executed action can be re-verified from planning.'
        return None


class AwaitingApproval(IncidentState):
    name, next = AWAITING_APPROVAL, frozenset({EXECUTING, NEEDS_REVIEW, PLANNING, ESCALATED})
    meaning = 'The plan contains an action that requires human approval.'

    def entered_event(self, previous):
        return 'approval_requested'


class Executing(IncidentState):
    name, next = EXECUTING, frozenset({VERIFYING, PLANNING, ESCALATED})
    meaning = 'An approved action is being applied.'

    def entered_event(self, previous):
        return 'approval_granted' if previous == AWAITING_APPROVAL else 'execution_started'


class Verifying(IncidentState):
    name, next = VERIFYING, frozenset({RESOLVED, PLANNING, ESCALATED})
    meaning = 'The platform is waiting to observe the indicator recover.'

    def entered_event(self, previous):
        return 'verification_started'

    def guard(self, report, target, details):
        if target == RESOLVED:
            if not report.get('recovery_verified'):
                return 'Closure requires a recorded verification that the indicator recovered.'
            if not details.get('closure'):
                return 'Closure requires a closure record.'
        return None


class Resolved(IncidentState):
    name, next = RESOLVED, frozenset({ATTRIBUTING})
    meaning = 'The indicator recovered, the recovery was recorded, and a human closed the incident.'

    def entered_event(self, previous):
        return 'incident_resolved'


class Escalated(IncidentState):
    name, next = ESCALATED, frozenset({PLANNING})
    meaning = 'Automatic handling stopped and a human owns the outcome.'

    def entered_event(self, previous):
        return 'incident_escalated'


STATES = {state.name: state for state in (Detected(), Attributing(), Attributed(), NeedsReview(), Planning(),
                                          AwaitingApproval(), Executing(), Verifying(), Resolved(), Escalated())}

# The forward path used when an incident advances several steps at once.
FORWARD = (DETECTED, ATTRIBUTING, ATTRIBUTED, PLANNING, AWAITING_APPROVAL, EXECUTING, VERIFYING, RESOLVED)


def normalize(status):
    status = LEGACY.get(status, status)
    if status not in STATES:
        raise IllegalTransition(f'Unknown incident status: {status}')
    return status


def ensure(report):
    """Attach lifecycle bookkeeping to a report, reading older status names as Section 9 ones."""
    life = report.get('lifecycle')
    if not isinstance(life, dict) or life.get('status') not in STATES:
        status = normalize(report.get('state') or DETECTED)
        life = report['lifecycle'] = dict(status=status, transitions=(life or {}).get('transitions', [])
                                          if isinstance(life, dict) else [])
    if report.get('state') in LEGACY and LEGACY[report['state']] == life['status']:
        report['state'] = life['status']
    return life


def current(report):
    return ensure(report)['status']


def allowed(report):
    return sorted(STATES[current(report)].next)


def can_move(report, target, **details):
    status = current(report)
    if target == status:
        return True
    state = STATES[status]
    return target in state.next and state.guard(report, target, details) is None


def move(report, target, actor='platform', reason='', event=None, **details):
    """Change status through the State objects, recording the transition and its domain events.

    `event` names the semantic event when the default for the entered state would mislead
    (for example, an operator withdrawing an action is not a failed verification).
    """
    life = ensure(report)
    target = normalize(target)
    previous = life['status']
    if target == previous:
        report['state'] = target
        return report
    state = STATES[previous]
    if target not in state.next:
        raise IllegalTransition(f'Cannot move an incident from {previous} to {target}. '
                                f'Allowed from {previous}: {", ".join(sorted(state.next))}.')
    refusal = state.guard(report, target, details)
    if refusal:
        raise IllegalTransition(refusal)
    life['status'] = report['state'] = target
    life['transitions'].append(dict(from_status=previous, to_status=target, actor=actor or 'platform',
                                    reason=reason or '', extension=EXTENSIONS.get((previous, target))))
    record(report, 'status_changed', actor, reason, before=dict(status=previous), after=dict(status=target))
    semantic = event or STATES[target].entered_event(previous)
    if semantic:
        record(report, semantic, actor, reason, before=dict(status=previous), after=dict(status=target), **details)
    return report


def advance(report, target, actor='platform', reason='', **details):
    """Walk forward along the Section 9 path one legal step at a time until `target` is reached."""
    target = normalize(target)
    status = current(report)
    if target == status:
        return report
    if target in STATES[status].next:
        return move(report, target, actor, reason, **details)
    if status in FORWARD and target in FORWARD and FORWARD.index(target) > FORWARD.index(status):
        for step in FORWARD[FORWARD.index(status)+1:FORWARD.index(target)+1]:
            move(report, step, actor, reason, **(details if step == target else {}))
        return report
    raise IllegalTransition(f'Cannot advance an incident from {status} to {target}.')


def open_incident(report, actor='platform'):
    """Replay the synchronous investigation as lifecycle transitions.

    The analysis stages decide where the chain stops (`report['state']`). This walks
    DETECTED onwards to that decision so every stage leaves its Section 9 event.
    """
    decided = normalize(report.get('state') or DETECTED)
    report['lifecycle'] = dict(status=DETECTED, transitions=[])
    report['state'] = DETECTED
    impact = report.get('impact') or {}
    record(report, 'incident_detected', actor, report.get('reason') or 'Anomaly observed in telemetry.',
           scenario=report.get('scenario'), window=report.get('window'))
    record(report, 'indicator_computed', actor, impact.get('paging') or impact.get('reason') or '',
           after={k: impact.get(k) for k in ('errors', 'eligible', 'error_rate', 'burn_5m', 'objective', 'excluded')})
    if report.get('severity'):
        record(report, 'severity_changed', actor, report.get('severity_reason') or '',
               before=dict(severity=None), after=dict(severity=report['severity']))
    if decided == DETECTED:
        return report
    reason = report.get('reason') or ''
    move(report, ATTRIBUTING, actor, 'Correlating metric, log, trace and change evidence.')
    cause = report.get('attribution')
    if cause:
        move(report, ATTRIBUTED, actor, 'Evidence names the object, field and change.',
             commit=cause.get('commit'), changes=[{k: c.get(k) for k in ('object_kind', 'object_name', 'field',
                                                                            'previous_value', 'current_value')}
                                                   for c in cause.get('changes', [])])
        if decided == NEEDS_REVIEW:
            return move(report, NEEDS_REVIEW, actor, reason)
        move(report, PLANNING, actor, 'Recovery ladder plan assembled.',
             proposal=deepcopy(report.get('proposal')), ladder=deepcopy(report.get('recovery_plan')))
        if decided == AWAITING_APPROVAL:
            return move(report, AWAITING_APPROVAL, actor, reason)
        if decided == ESCALATED:
            if report.get('refusal'):
                record(report, 'action_refused', actor, report['refusal'].get('reason') or reason,
                       guard=report['refusal'].get('guard'))
            return move(report, ESCALATED, actor, reason)
        return advance(report, decided, actor, reason)
    if decided == ESCALATED:
        if report.get('refusal'):
            record(report, 'action_refused', actor, report['refusal'].get('reason') or reason,
                   guard=report['refusal'].get('guard'))
        move(report, NEEDS_REVIEW, actor, 'Evidence does not support a specific object, field and value.')
        return move(report, ESCALATED, actor, reason)
    move(report, NEEDS_REVIEW, actor, reason or 'Evidence does not support a specific cause.')
    if decided != NEEDS_REVIEW:
        raise IllegalTransition(f'An unattributed investigation cannot open in {decided}.')
    return report


def to_review(report, actor, reason):
    """Ask a human: move to NEEDS_REVIEW along a legal path, or leave active execution states alone."""
    status = current(report)
    if status in (NEEDS_REVIEW, EXECUTING, VERIFYING, RESOLVED, ESCALATED):
        return report
    if status == DETECTED:
        move(report, ATTRIBUTING, actor, reason)
    return move(report, NEEDS_REVIEW, actor, reason)


def describe():
    """Lifecycle definition for documentation and the operator UI."""
    return dict(statuses=[dict(status=s.name, meaning=s.meaning, next=sorted(s.next)) for s in STATES.values()],
                extensions=[dict(from_status=a, to_status=b, reason=r) for (a, b), r in EXTENSIONS.items()])


def rebuild(events):
    """Fold the persisted `status_changed` stream back into the current status (event-sourced read)."""
    status = None
    for event in events:
        if event['type'] == 'status_changed':
            before, after = (event.get('before') or {}).get('status'), (event.get('after') or {}).get('status')
            if status is None:
                status = before
            if before != status:
                raise IllegalTransition(f'Event stream gap: expected {status}, found {before}.')
            if after not in STATES[before].next:
                raise IllegalTransition(f'Event stream contains an illegal transition {before} -> {after}.')
            status = after
        elif event['type'] == 'incident_detected' and status is None:
            status = DETECTED
    return status
