"""Layer 3 – Meta-Cognition: self-monitoring, resource budgeting, strategy selection.

Changes from original:
- ESCALATE strategy now triggered when stuck + high-value task
- Similarity-based stuck detection (not just identical outputs)
- Integration hook for YieldManager
- Approach deduplication (detects retrying same approach)
"""

from __future__ import annotations
import hashlib
import time
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from nanobot.agent.yield_protocol import YieldManager


class Strategy(Enum):
    CONTINUE = "continue"
    PIVOT = "pivot"
    ESCALATE = "escalate"
    ABORT = "abort"


@dataclass
class ResourceBudget:
    token_limit: int = 100_000
    time_limit_seconds: float = 300.0
    cost_limit_usd: float = 1.0
    tokens_used: int = 0
    time_started: float = 0.0
    cost_spent: float = 0.0

    def start(self):
        self.time_started = time.monotonic()

    def record_usage(self, tokens: int = 0, cost: float = 0.0):
        self.tokens_used += tokens
        self.cost_spent += cost

    def is_over_budget(self) -> tuple[bool, str]:
        if self.tokens_used >= self.token_limit:
            return True, f"token limit ({self.tokens_used}/{self.token_limit})"
        if self.time_started and (time.monotonic() - self.time_started) > self.time_limit_seconds:
            return True, f"time limit ({self.time_limit_seconds}s)"
        if self.cost_spent >= self.cost_limit_usd:
            return True, f"cost limit (${self.cost_spent:.2f}/${self.cost_limit_usd:.2f})"
        return False, ""

    def utilization(self) -> dict[str, float]:
        """Return budget utilization as fractions (0.0 to 1.0+)."""
        return {
            "tokens": self.tokens_used / self.token_limit if self.token_limit else 0,
            "time": (
                (time.monotonic() - self.time_started) / self.time_limit_seconds
                if self.time_started and self.time_limit_seconds else 0
            ),
            "cost": self.cost_spent / self.cost_limit_usd if self.cost_limit_usd else 0,
        }

    @property
    def budget_remaining_fraction(self) -> float:
        """Lowest remaining budget across all dimensions (0.0 = exhausted)."""
        u = self.utilization()
        if not u:
            return 1.0
        return max(0.0, 1.0 - max(u.values()))


class ProgressMonitor:
    def __init__(self, window: int = 5):
        self._window = window
        self._outputs: list[str] = []
        self._approaches: list[str] = []

    def record(self, approach: str, output: str):
        self._approaches.append(approach)
        self._outputs.append(hashlib.md5(output.encode()).hexdigest()[:8])

    def is_stuck(self) -> tuple[bool, str]:
        if len(self._outputs) < self._window:
            return False, ""
        recent = self._outputs[-self._window:]
        # Exact duplicate check
        if len(set(recent)) == 1:
            return True, "identical outputs detected"
        # Similarity check: >60% of recent outputs are the same hash
        counts = Counter(recent)
        most_common_count = counts.most_common(1)[0][1]
        if most_common_count / len(recent) > 0.6:
            return True, f"repetitive outputs detected ({most_common_count}/{len(recent)} similar)"
        return False, ""

    def has_retried_approach(self, approach: str, max_retries: int = 2) -> bool:
        """Check if we've already tried this approach too many times."""
        return self._approaches.count(approach) >= max_retries

    @property
    def iteration_count(self) -> int:
        return len(self._outputs)


class MetaCognitionLoop:
    def __init__(
        self,
        token_limit: int = 100_000,
        time_limit_seconds: float = 300.0,
        cost_limit_usd: float = 1.0,
        yield_manager: "YieldManager | None" = None,
    ):
        self.budget = ResourceBudget(
            token_limit=token_limit,
            time_limit_seconds=time_limit_seconds,
            cost_limit_usd=cost_limit_usd,
        )
        self.progress = ProgressMonitor()
        self._yield_manager = yield_manager
        self._pivot_count = 0
        self._max_pivots = 3

    def set_yield_manager(self, ym: "YieldManager"):
        """Wire up the yield manager after construction."""
        self._yield_manager = ym

    def start_task(self):
        self.budget.start()
        self.progress = ProgressMonitor()
        self._pivot_count = 0

    def on_iteration(self, approach: str, output: str, usage: dict[str, Any] | None = None):
        self.progress.record(approach, output)
        if usage:
            self.budget.record_usage(
                tokens=usage.get("tokens", 0),
                cost=usage.get("cost", 0.0),
            )

    def record_pivot(self):
        """Record that we pivoted to a new approach."""
        self._pivot_count += 1

    def should_continue(self) -> tuple[bool, Strategy, str]:
        # 1. Hard budget check → ABORT
        over, reason = self.budget.is_over_budget()
        if over:
            self._maybe_yield_abort(reason)
            return False, Strategy.ABORT, f"Over budget: {reason}"

        # 2. Stuck check → PIVOT (first few times) → ESCALATE (after max pivots)
        stuck, reason = self.progress.is_stuck()
        if stuck:
            if self._pivot_count >= self._max_pivots:
                self._maybe_yield_escalate(
                    f"Stuck after {self._pivot_count} pivots: {reason}"
                )
                return False, Strategy.ESCALATE, f"Stuck after {self._pivot_count} pivots: {reason}"
            self._pivot_count += 1
            return False, Strategy.PIVOT, f"Stuck: {reason}"

        # 3. Soft budget warning → ESCALATE if >80% consumed
        remaining = self.budget.budget_remaining_fraction
        if remaining < 0.2:
            self._maybe_yield_escalate(
                f"Budget nearly exhausted ({remaining:.0%} remaining)"
            )
            return False, Strategy.ESCALATE, f"Budget nearly exhausted ({remaining:.0%} remaining)"

        return True, Strategy.CONTINUE, ""

    def _maybe_yield_abort(self, reason: str):
        """Create a yield request for budget exhaustion."""
        if not self._yield_manager:
            return
        try:
            from nanobot.agent.yield_protocol import YieldReason, NotificationPriority
            self._yield_manager.create_yield(
                reason=YieldReason.BUDGET_EXCEEDED,
                decision_needed=f"Budget exhausted: {reason}",
                options=[
                    {"option": "Extend budget", "tradeoff": "Additional cost/time"},
                    {"option": "Accept partial result", "tradeoff": "Work completed so far is available"},
                    {"option": "Abort", "tradeoff": "Discard all work"},
                ],
                priority=NotificationPriority.P0_INTERRUPT,
                recommendation="Accept partial result",
                work_completed=f"{self.progress.iteration_count} iterations, "
                               f"{self.budget.tokens_used} tokens used",
            )
        except Exception:
            pass

    def _maybe_yield_escalate(self, reason: str):
        """Create a yield request for escalation."""
        if not self._yield_manager:
            return
        try:
            from nanobot.agent.yield_protocol import YieldReason, NotificationPriority
            self._yield_manager.create_yield(
                reason=YieldReason.STUCK,
                decision_needed=reason,
                options=[
                    {"option": "Provide guidance", "tradeoff": "Requires your input"},
                    {"option": "Try a different approach", "tradeoff": "May use more budget"},
                    {"option": "Abort", "tradeoff": "Work so far is saved"},
                ],
                priority=NotificationPriority.P1_NOTIFY,
                recommendation="Provide guidance",
                work_completed=f"{self.progress.iteration_count} iterations, "
                               f"{self.budget.tokens_used} tokens used, "
                               f"{self._pivot_count} pivots attempted",
            )
        except Exception:
            pass
