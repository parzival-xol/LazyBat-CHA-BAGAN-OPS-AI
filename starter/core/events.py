"""Domain events and an in-process event bus (Observer).

The core records what happened as named domain events; it never calls the UI, the
audit store or the notifier. Infrastructure subscribes to the bus, so a new
subscriber needs no change to the code that raises an event.
"""
from copy import deepcopy

# Section 9 minimum history event types.
SECTION9_EVENTS = frozenset({
    'incident_detected', 'indicator_computed', 'cause_attributed', 'cause_declined',
    'severity_changed', 'plan_proposed', 'approval_requested', 'action_executed',
    'action_replayed', 'action_refused', 'recovery_verified', 'incident_resolved',
    'incident_escalated',
})

# Additional lifecycle facts the platform records alongside the Section 9 set.
EXTRA_EVENTS = frozenset({
    'status_changed', 'attribution_started', 'review_requested', 'review_input_received',
    'approval_granted', 'approval_rejected', 'execution_started', 'verification_started',
    'verification_failed', 'plan_reopened', 'incident_resumed', 'incident_reopened',
    'recurrence_linked', 'attribution_corrected', 'closure_refused',
})

EVENT_TYPES = SECTION9_EVENTS | EXTRA_EVENTS

PENDING = '_pending_events'


def record(report, event_type, actor='platform', note='', before=None, after=None, **data):
    """Queue a domain event on the aggregate; the store publishes it on save."""
    if event_type not in EVENT_TYPES:
        raise ValueError(f'Unknown domain event type: {event_type}')
    event = dict(type=event_type, actor=actor or 'platform', note=note or '',
                 before=deepcopy(before), after=deepcopy(after), data=deepcopy(data))
    report.setdefault(PENDING, []).append(event)
    return event


def drain(report):
    """Remove and return the queued events so they are never persisted inside a snapshot."""
    return report.pop(PENDING, [])


class EventBus:
    """Synchronous publish/subscribe. Handlers run inside the caller's transaction."""

    def __init__(self):
        self._handlers = {}

    def subscribe(self, event_type, handler):
        if event_type != '*' and event_type not in EVENT_TYPES | {'snapshot_saved'}:
            raise ValueError(f'Cannot subscribe to unknown event type: {event_type}')
        self._handlers.setdefault(event_type, []).append(handler)
        return handler

    def publish(self, event, context=None):
        for handler in self._handlers.get(event['type'], []) + self._handlers.get('*', []):
            handler(event, context)

    def subscribers(self, event_type='*'):
        return list(self._handlers.get(event_type, []))
