"""Cost-Aware Routing (Pattern D) — pick the cheapest model that can handle the task.

Changes from original:
- Budget-aware: downgrades model when budget is low
- OutputVisibility: uses cheaper model for internal/draft work
- Weighted keyword scoring instead of first-match
"""

from __future__ import annotations
import re
from dataclasses import dataclass, field
from enum import IntEnum, auto
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from nanobot.agent.metacognition import MetaCognitionLoop


class TaskComplexity(IntEnum):
    TRIVIAL = 1
    SIMPLE = 2
    MODERATE = 3
    COMPLEX = 4
    EXPERT = 5


class OutputVisibility(IntEnum):
    INTERNAL = 1      # Draft, scratchpad, sub-agent work
    USER_FACING = 2   # Direct reply to user


@dataclass
class RoutingDecision:
    model: str
    reason: str
    complexity: TaskComplexity = TaskComplexity.MODERATE
    estimated_tokens: int = 4000
    estimated_cost: float = 0.0


@dataclass
class ModelTier:
    name: str
    description: str
    models: list[str]
    max_complexity: TaskComplexity
    cost_per_1k_tokens: float = 1.0


_EXPERT_KEYWORDS = [
    ("security audit", 3), ("threat model", 3), ("system design", 2),
    ("distributed system", 2), ("architecture", 2), ("design pattern", 2),
    ("refactor.*module", 2), ("optimize.*algorithm", 2),
    ("formal verification", 3), ("proof", 2), ("novel approach", 2),
]

_COMPLEX_KEYWORDS = [
    ("implement", 2), ("build", 2), ("create", 2),
    ("write.*(?:app|api|server|service|system|tool|script|module)", 2),
    ("debug.*complex", 2), ("analyze", 1), ("compare.*approach", 2),
    ("trade-off", 1), ("multi-step", 2), ("workflow", 1),
    ("refactor", 2), ("migrate", 2), ("deploy", 2),
    ("test", 1), ("auth", 1), ("database", 1), ("endpoint", 1),
    (r"\b\d+\).*\d+\).*\d+\)", 3),  # Numbered list: 1) ... 2) ... 3) ...
    (r"\bthree things\b", 2), (r"\bfirst.+then.+finally\b", 2),
    (r"\bstep\s*1\b.*\bstep\s*2\b", 2),
    (r"\bmultiple\s+(tasks|steps|things)\b", 2),
    (r"\band then\b.*\band then\b", 2),  # Chained "and then"
]

_SIMPLE_KEYWORDS = [
    ("list", 1), ("show", 1), ("what is", 1), ("how to", 1),
    ("explain", 1), ("define", 1), ("read file", 1), ("check", 1),
    ("status", 1),
]

_TRIVIAL_KEYWORDS = [
    "hi", "hello", "hey", "thanks", "ok", "yes", "no", "bye",
    "good morning", "good night",
]


def _classify(message: str) -> TaskComplexity:
    lower = message.lower().strip()

    # Very short messages are trivial
    if len(lower) < 10:
        return TaskComplexity.TRIVIAL

    # Exact match for greetings
    for kw in _TRIVIAL_KEYWORDS:
        if lower == kw or lower.startswith(kw + " ") or lower.startswith(kw + "!"):
            return TaskComplexity.TRIVIAL

    # Weighted scoring across all levels
    scores = {
        TaskComplexity.EXPERT: 0,
        TaskComplexity.COMPLEX: 0,
        TaskComplexity.SIMPLE: 0,
    }

    for kw, weight in _EXPERT_KEYWORDS:
        if re.search(kw, lower):
            scores[TaskComplexity.EXPERT] += weight

    for kw, weight in _COMPLEX_KEYWORDS:
        if re.search(kw, lower):
            scores[TaskComplexity.COMPLEX] += weight

    for kw, weight in _SIMPLE_KEYWORDS:
        if re.search(kw, lower):
            scores[TaskComplexity.SIMPLE] += weight

    # Length as a complexity signal
    if len(lower) > 500:
        scores[TaskComplexity.COMPLEX] += 2
    elif len(lower) > 200:
        scores[TaskComplexity.COMPLEX] += 1

    # Return highest scoring level
    if scores[TaskComplexity.EXPERT] >= 3:
        return TaskComplexity.EXPERT
    if scores[TaskComplexity.COMPLEX] >= 2:
        return TaskComplexity.COMPLEX
    if scores[TaskComplexity.SIMPLE] >= 1:
        return TaskComplexity.SIMPLE

    return TaskComplexity.MODERATE


def _default_tiers() -> list[ModelTier]:
    return [
        ModelTier(
            name="fast",
            description="Quick, cheap responses for simple tasks",
            models=["openrouter/anthropic/claude-3-haiku"],
            max_complexity=TaskComplexity.SIMPLE,
            cost_per_1k_tokens=0.25,
        ),
        ModelTier(
            name="balanced",
            description="Good balance of quality and cost",
            models=["openrouter/moonshotai/kimi-k2.5", "openrouter/anthropic/claude-sonnet-4"],
            max_complexity=TaskComplexity.MODERATE,
            cost_per_1k_tokens=3.0,
        ),
        ModelTier(
            name="capable",
            description="Top-tier reasoning for complex tasks",
            models=["openrouter/anthropic/claude-opus-4.5"],
            max_complexity=TaskComplexity.EXPERT,
            cost_per_1k_tokens=15.0,
        ),
    ]


class CostAwareRouter:
    def __init__(
        self,
        tiers: list[ModelTier] | None = None,
        default_model: str = "",
        metacognition: "MetaCognitionLoop | None" = None,
    ):
        self.tiers = tiers if tiers is not None else _default_tiers()
        self.tiers.sort(key=lambda t: t.cost_per_1k_tokens)
        self.default_model = default_model
        self._metacognition = metacognition
        self._total_spent = 0.0

    def set_metacognition(self, meta: "MetaCognitionLoop"):
        """Wire metacognition for budget-aware routing."""
        self._metacognition = meta

    def route(
        self,
        message: str,
        visibility: OutputVisibility = OutputVisibility.USER_FACING,
    ) -> RoutingDecision:
        complexity = _classify(message)

        # Budget-aware downgrade: if budget is low, cap complexity
        if self._metacognition:
            remaining = self._metacognition.budget.budget_remaining_fraction
            if remaining < 0.3:
                # Low budget: cap at MODERATE
                complexity = min(complexity, TaskComplexity.MODERATE)
            elif remaining < 0.1:
                # Very low budget: cap at SIMPLE
                complexity = min(complexity, TaskComplexity.SIMPLE)

        # Internal work uses cheaper models (one tier down)
        effective_complexity = complexity
        if visibility == OutputVisibility.INTERNAL and complexity > TaskComplexity.COMPLEX:
            effective_complexity = TaskComplexity(complexity - 1)

        for tier in self.tiers:
            if tier.max_complexity >= effective_complexity:
                model = tier.models[0]
                est_tokens = {
                    1: 500, 2: 2000, 3: 4000, 4: 8000, 5: 12000,
                }.get(complexity, 4000)
                est_cost = est_tokens * tier.cost_per_1k_tokens / 1000
                reason_parts = [f"complexity={complexity.name}"]
                if visibility == OutputVisibility.INTERNAL:
                    reason_parts.append("internal-work")
                if self._metacognition:
                    remaining = self._metacognition.budget.budget_remaining_fraction
                    if remaining < 0.3:
                        reason_parts.append(f"budget-low({remaining:.0%})")
                reason_parts.append(f"tier='{tier.name}'")
                return RoutingDecision(
                    model=model,
                    reason="; ".join(reason_parts),
                    complexity=complexity,
                    estimated_tokens=est_tokens,
                    estimated_cost=est_cost,
                )

        fallback = self.default_model or self.tiers[-1].models[0]
        return RoutingDecision(model=fallback, reason="fallback to default")

    def record_usage(self, cost: float):
        self._total_spent += cost
