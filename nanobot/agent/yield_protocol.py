"""Yield-to-Human primitive and Attention Management."""

from __future__ import annotations
import enum
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

class YieldReason(enum.Enum):
    DECISION_REQUIRED = "decision_required"
    LOW_CONFIDENCE = "low_confidence"
    BUDGET_EXCEEDED = "budget_exceeded"
    STUCK = "stuck"
    APPROVAL_REQUIRED = "approval_required"

class NotificationPriority(int, enum.Enum):
    P0_INTERRUPT = 0
    P1_NOTIFY = 1
    P2_BATCH = 2
    P3_LOG = 3

@dataclass
class YieldRequest:
    reason: YieldReason
    priority: NotificationPriority
    decision_needed: str
    options: list[dict[str, str]]
    recommendation: str | None = None
    timeout_action: str = "wait"
    work_completed: str = ""
    resumable_state: dict[str, Any] | None = None
    created_at: float = field(default_factory=time.time)

class YieldManager:
    def __init__(self) -> None:
        self.pending_yields: dict[str, YieldRequest] = {}

    def create_yield(
        self, reason: YieldReason, decision_needed: str, options: list[dict[str, str]], *,
        priority: NotificationPriority = NotificationPriority.P1_NOTIFY,
        recommendation: str | None = None, timeout_action: str = "wait",
        work_completed: str = "", resumable_state: dict[str, Any] | None = None,
    ) -> str:
        yield_id = uuid.uuid4().hex[:12]
        request = YieldRequest(
            reason=reason, priority=priority, decision_needed=decision_needed,
            options=options, recommendation=recommendation,
            timeout_action=timeout_action, work_completed=work_completed,
            resumable_state=resumable_state,
        )
        self.pending_yields[yield_id] = request
        return yield_id

    def resolve_yield(self, yield_id: str, decision: str) -> YieldRequest | None:
        return self.pending_yields.pop(yield_id, None)

    def get_pending(self) -> dict[str, YieldRequest]:
        return dict(self.pending_yields)

    def format_yield_message(self, yield_id: str) -> str:
        req = self.pending_yields.get(yield_id)
        if not req:
            return ""
        lines = [
            f"⚠️ **Yield to Human** — {req.reason.value}",
            f"\n**Decision needed:** {req.decision_needed}",
        ]
        if req.work_completed:
            lines.append(f"\n**Work completed:** {req.work_completed}")
        lines.append("\n**Options:**")
        for i, opt in enumerate(req.options, 1):
            lines.append(f"  {i}. {opt.get('option', '?')} — _{opt.get('tradeoff', '')}_")
        if req.recommendation:
            lines.append(f"\n**Recommendation:** {req.recommendation}")
        return "\n".join(lines)

    def has_pending(self) -> bool:
        return len(self.pending_yields) > 0

class AttentionManager:
    def __init__(self) -> None:
        self._notifications: list[dict] = []

    def notify(self, message: str, priority: NotificationPriority = NotificationPriority.P1_NOTIFY, **kwargs):
        self._notifications.append({
            "message": message, "priority": priority.value,
            "timestamp": time.time(), **kwargs,
        })

    def get_digest(self) -> str:
        if not self._notifications:
            return "No notifications."
        lines = [f"📋 {len(self._notifications)} notifications:"]
        for n in self._notifications[-10:]:
            lines.append(f"  [{n['priority']}] {n['message']}")
        return "\n".join(lines)

    def clear_digest(self) -> None:
        self._notifications.clear()

    def get_log(self, since: float | None = None) -> list[dict]:
        if since is None:
            return list(self._notifications)
        return [n for n in self._notifications if n["timestamp"] >= since]
