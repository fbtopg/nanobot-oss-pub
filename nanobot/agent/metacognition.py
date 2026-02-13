"""Layer 3 – Meta-Cognition: self-monitoring, resource budgeting, strategy selection."""

from __future__ import annotations
import hashlib
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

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
        if len(set(recent)) == 1:
            return True, "identical outputs detected"
        return False, ""

class MetaCognitionLoop:
    def __init__(self, token_limit: int = 100_000, time_limit_seconds: float = 300.0, cost_limit_usd: float = 1.0):
        self.budget = ResourceBudget(
            token_limit=token_limit,
            time_limit_seconds=time_limit_seconds,
            cost_limit_usd=cost_limit_usd,
        )
        self.progress = ProgressMonitor()

    def start_task(self):
        self.budget.start()
        self.progress = ProgressMonitor()

    def on_iteration(self, approach: str, output: str, usage: dict[str, Any] | None = None):
        self.progress.record(approach, output)
        if usage:
            self.budget.record_usage(tokens=usage.get("tokens", 0), cost=usage.get("cost", 0.0))

    def should_continue(self) -> tuple[bool, Strategy, str]:
        over, reason = self.budget.is_over_budget()
        if over:
            return False, Strategy.ABORT, f"Over budget: {reason}"
        stuck, reason = self.progress.is_stuck()
        if stuck:
            return False, Strategy.PIVOT, f"Stuck: {reason}"
        return True, Strategy.CONTINUE, ""
