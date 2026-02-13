"""Cost-Aware Routing (Pattern D) — pick the cheapest model that can handle the task."""

from __future__ import annotations
import re
from dataclasses import dataclass, field
from enum import IntEnum, auto
from typing import Any

class TaskComplexity(IntEnum):
    TRIVIAL = 1
    SIMPLE = 2
    MODERATE = 3
    COMPLEX = 4
    EXPERT = 5

class OutputVisibility(IntEnum):
    INTERNAL = 1
    USER_FACING = 2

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
    "security audit", "threat model", "system design", "distributed system",
    "architecture", "design pattern", "refactor.*module", "optimize.*algorithm",
    "formal verification", "proof", "novel approach",
]

_COMPLEX_KEYWORDS = [
    "implement", "build", "create.*system", "debug.*complex", "analyze",
    "compare.*approach", "trade-off", "multi-step", "workflow",
]

_SIMPLE_KEYWORDS = [
    "list", "show", "what is", "how to", "explain", "define",
    "read file", "check", "status",
]

_TRIVIAL_KEYWORDS = [
    "hi", "hello", "hey", "thanks", "ok", "yes", "no", "bye",
    "good morning", "good night",
]

def _classify(message: str) -> TaskComplexity:
    lower = message.lower().strip()
    if len(lower) < 10:
        return TaskComplexity.TRIVIAL
    for kw in _TRIVIAL_KEYWORDS:
        if lower == kw or lower.startswith(kw + " ") or lower.startswith(kw + "!"):
            return TaskComplexity.TRIVIAL
    for kw in _EXPERT_KEYWORDS:
        if re.search(kw, lower):
            return TaskComplexity.EXPERT
    for kw in _COMPLEX_KEYWORDS:
        if re.search(kw, lower):
            return TaskComplexity.COMPLEX
    for kw in _SIMPLE_KEYWORDS:
        if re.search(kw, lower):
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
    def __init__(self, tiers: list[ModelTier] | None = None, default_model: str = ""):
        self.tiers = tiers if tiers is not None else _default_tiers()
        self.tiers.sort(key=lambda t: t.cost_per_1k_tokens)
        self.default_model = default_model
        self._total_spent = 0.0

    def route(self, message: str) -> RoutingDecision:
        complexity = _classify(message)
        for tier in self.tiers:
            if tier.max_complexity >= complexity:
                model = tier.models[0]
                est_tokens = {1: 500, 2: 2000, 3: 4000, 4: 8000, 5: 12000}.get(complexity, 4000)
                est_cost = est_tokens * tier.cost_per_1k_tokens / 1000
                return RoutingDecision(
                    model=model,
                    reason=f"task classified as {complexity.name}; routed to tier '{tier.name}'",
                    complexity=complexity,
                    estimated_tokens=est_tokens,
                    estimated_cost=est_cost,
                )
        fallback = self.default_model or self.tiers[-1].models[0]
        return RoutingDecision(model=fallback, reason="fallback to default")

    def record_usage(self, cost: float):
        self._total_spent += cost
