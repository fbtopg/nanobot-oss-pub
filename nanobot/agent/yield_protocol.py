"""Yield-to-Human primitive and Attention Management.

Changes from original:
- Timeout handling: check_timeouts() processes expired yields
- auto_resolve(): applies timeout_action automatically
- Integration with AttentionManager for notification delivery
- format_all_pending() for batch yield display
"""

from __future__ import annotations
import enum
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from loguru import logger


class YieldReason(enum.Enum):
    DECISION_REQUIRED = "decision_required"
    LOW_CONFIDENCE = "low_confidence"
    BUDGET_EXCEEDED = "budget_exceeded"
    STUCK = "stuck"
    APPROVAL_REQUIRED = "approval_required"
    CONFLICT = "conflict"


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
    timeout_action: str = "wait"  # wait, use_recommendation, abort
    timeout_seconds: float = 300.0
    work_completed: str = ""
    resumable_state: dict[str, Any] | None = None
    created_at: float = field(default_factory=time.time)
    resolved: bool = False
    resolution: str = ""


class YieldManager:
    def __init__(self, attention_manager: "AttentionManager | None" = None) -> None:
        self.pending_yields: dict[str, YieldRequest] = {}
        self._resolved_yields: dict[str, YieldRequest] = {}
        self._attention = attention_manager

    def set_attention_manager(self, am: "AttentionManager"):
        self._attention = am

    def create_yield(
        self,
        reason: YieldReason,
        decision_needed: str,
        options: list[dict[str, str]],
        *,
        priority: NotificationPriority = NotificationPriority.P1_NOTIFY,
        recommendation: str | None = None,
        timeout_action: str = "wait",
        timeout_seconds: float = 300.0,
        work_completed: str = "",
        resumable_state: dict[str, Any] | None = None,
    ) -> str:
        yield_id = uuid.uuid4().hex[:12]
        request = YieldRequest(
            reason=reason,
            priority=priority,
            decision_needed=decision_needed,
            options=options,
            recommendation=recommendation,
            timeout_action=timeout_action,
            timeout_seconds=timeout_seconds,
            work_completed=work_completed,
            resumable_state=resumable_state,
        )
        self.pending_yields[yield_id] = request

        # Notify via attention manager
        if self._attention:
            self._attention.notify(
                message=f"Yield [{yield_id}]: {decision_needed}",
                priority=priority,
                yield_id=yield_id,
                reason=reason.value,
            )

        logger.info(f"🤚 Yield created [{yield_id}]: {reason.value} — {decision_needed[:80]}")
        return yield_id

    def resolve_yield(self, yield_id: str, decision: str) -> YieldRequest | None:
        req = self.pending_yields.pop(yield_id, None)
        if req:
            req.resolved = True
            req.resolution = decision
            self._resolved_yields[yield_id] = req
            logger.info(f"🤚 Yield resolved [{yield_id}]: {decision}")
        return req

    def check_timeouts(self) -> list[tuple[str, YieldRequest, str]]:
        """Check for timed-out yields and auto-resolve them.

        Returns list of (yield_id, request, action_taken).
        """
        now = time.time()
        resolved = []

        for yield_id, req in list(self.pending_yields.items()):
            elapsed = now - req.created_at
            if elapsed <= req.timeout_seconds:
                continue

            action = req.timeout_action
            if action == "wait":
                continue  # Never auto-resolve
            elif action == "use_recommendation" and req.recommendation:
                decision = f"auto:{req.recommendation}"
                self.resolve_yield(yield_id, decision)
                resolved.append((yield_id, req, f"auto-resolved with recommendation: {req.recommendation}"))
                logger.info(f"🤚 Yield [{yield_id}] auto-resolved: {req.recommendation}")
            elif action == "abort":
                self.resolve_yield(yield_id, "auto:abort")
                resolved.append((yield_id, req, "auto-aborted on timeout"))
                logger.info(f"🤚 Yield [{yield_id}] auto-aborted")

        return resolved

    def get_pending(self) -> dict[str, YieldRequest]:
        return dict(self.pending_yields)

    def get_by_priority(self, max_priority: NotificationPriority = NotificationPriority.P3_LOG) -> list[tuple[str, YieldRequest]]:
        """Get pending yields filtered by max priority level."""
        return [
            (yid, req) for yid, req in self.pending_yields.items()
            if req.priority <= max_priority
        ]

    def format_yield_message(self, yield_id: str) -> str:
        req = self.pending_yields.get(yield_id) or self._resolved_yields.get(yield_id)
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
        elapsed = time.time() - req.created_at
        if not req.resolved and req.timeout_action != "wait":
            remaining = max(0, req.timeout_seconds - elapsed)
            lines.append(f"\n_Auto-{req.timeout_action} in {remaining:.0f}s_")
        return "\n".join(lines)

    def format_all_pending(self) -> str:
        """Format all pending yields into a single message."""
        if not self.pending_yields:
            return ""
        parts = []
        for yield_id, req in sorted(
            self.pending_yields.items(),
            key=lambda x: x[1].priority,
        ):
            parts.append(self.format_yield_message(yield_id))
        return "\n\n---\n\n".join(parts)

    def has_pending(self) -> bool:
        return len(self.pending_yields) > 0

    def has_blocking(self) -> bool:
        """Check if there are P0 yields that should block execution."""
        return any(
            req.priority == NotificationPriority.P0_INTERRUPT
            for req in self.pending_yields.values()
        )

    @property
    def stats(self) -> dict[str, int]:
        return {
            "pending": len(self.pending_yields),
            "resolved": len(self._resolved_yields),
            "blocking": sum(
                1 for r in self.pending_yields.values()
                if r.priority == NotificationPriority.P0_INTERRUPT
            ),
        }


class AttentionManager:
    def __init__(self) -> None:
        self._notifications: list[dict] = []

    def notify(
        self,
        message: str,
        priority: NotificationPriority = NotificationPriority.P1_NOTIFY,
        **kwargs,
    ):
        self._notifications.append({
            "message": message,
            "priority": priority.value,
            "timestamp": time.time(),
            **kwargs,
        })

    def get_digest(self, max_priority: NotificationPriority = NotificationPriority.P2_BATCH) -> str:
        """Get digest of notifications up to given priority level."""
        filtered = [
            n for n in self._notifications
            if n["priority"] <= max_priority.value
        ]
        if not filtered:
            return "No notifications."
        lines = [f"📋 {len(filtered)} notifications:"]
        for n in filtered[-10:]:
            prio_label = {0: "🔴", 1: "🟡", 2: "🔵", 3: "⚪"}.get(n["priority"], "?")
            lines.append(f"  {prio_label} {n['message']}")
        return "\n".join(lines)

    def get_unread_count(self, since: float | None = None) -> int:
        if since is None:
            return len(self._notifications)
        return sum(1 for n in self._notifications if n["timestamp"] >= since)

    def clear_digest(self) -> None:
        self._notifications.clear()

    def get_log(self, since: float | None = None) -> list[dict]:
        if since is None:
            return list(self._notifications)
        return [n for n in self._notifications if n["timestamp"] >= since]
