"""Domain-owned structural contracts; adapters depend on these, not vice versa."""
from typing import Protocol


class MetricsQuery(Protocol):
    def query(self, expression: str, start: str, end: str) -> dict: ...


class LogQuery(Protocol):
    def query(self, expression: str, start: str, end: str) -> dict: ...


class TraceQuery(Protocol):
    def query(self, expression: str, start: str, end: str) -> dict: ...


class ChangeEvent(Protocol):
    def list_changes(self, start: str, end: str) -> list: ...


class Remediation(Protocol):
    def execute(self, command: dict) -> dict: ...
    def undo(self, command: dict) -> dict: ...


class Reasoning(Protocol):
    def decide(self, context: dict) -> dict: ...


class Notification(Protocol):
    def send(self, event: dict) -> None: ...


class AuditStore(Protocol):
    def get(self, incident_id: int) -> dict: ...
    def history(self, incident_id: int) -> list: ...


class Clock(Protocol):
    def now(self) -> str: ...
    def monotonic(self) -> float: ...


class IncidentCommand(Protocol):
    def command(self, incident_id: int, action: str, payload: dict, key: str) -> dict: ...
