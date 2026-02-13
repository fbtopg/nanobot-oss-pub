"""
Router - Cost-Aware Model Selection for Nanobot Agent

Implements tiered model selection based on task complexity, with cost estimation
and keyword-based routing.

Tiers:
- fast: gpt-4o-mini (simple tasks, quick responses)
- balanced: default (moderate complexity)
- capable: o1-preview (complex reasoning, planning)
"""

from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass
from enum import Enum
import re
import logging

logger = logging.getLogger(__name__)


class ModelTier(Enum):
    """Model capability tiers - ordered by capability and cost."""
    FAST = "fast"           # gpt-4o-mini - quick, cheap
    BALANCED = "balanced"   # default model - moderate
    CAPABLE = "capable"     # o1-preview - complex reasoning


@dataclass
class ModelConfig:
    """Configuration for a model tier."""
    model_id: str
    tier: ModelTier
    cost_per_1k_input: float  # USD per 1K input tokens
    cost_per_1k_output: float  # USD per 1K output tokens
    avg_latency_ms: int       # Average response time
    context_window: int       # Max tokens in context
    supports_reasoning: bool  # Advanced reasoning capabilities
    description: str


# Production model configurations
MODEL_REGISTRY: Dict[ModelTier, ModelConfig] = {
    ModelTier.FAST: ModelConfig(
        model_id="gpt-4o-mini",
        tier=ModelTier.FAST,
        cost_per_1k_input=0.00015,
        cost_per_1k_output=0.00060,
        avg_latency_ms=500,
        context_window=128000,
        supports_reasoning=False,
        description="Fast, cost-effective model for simple tasks",
    ),
    ModelTier.BALANCED: ModelConfig(
        model_id="gpt-4o",
        tier=ModelTier.BALANCED,
        cost_per_1k_input=0.00250,
        cost_per_1k_output=0.01000,
        avg_latency_ms=2000,
        context_window=128000,
        supports_reasoning=False,
        description="Balanced performance for moderate complexity",
    ),
    ModelTier.CAPABLE: ModelConfig(
        model_id="o1-preview",
        tier=ModelTier.CAPABLE,
        cost_per_1k_input=0.01500,
        cost_per_1k_output=0.06000,
        avg_latency_ms=8000,
        context_window=128000,
        supports_reasoning=True,
        description="Advanced reasoning for complex tasks",
    ),
}


# Keywords that trigger tier selection
TIER_KEYWORDS: Dict[ModelTier, List[str]] = {
    ModelTier.FAST: [
        "summarize", "greet", "quick", "simple", "brief",
        "status", "ping", "help", "echo", "format",
        "convert", "extract", "list", "show", "get",
        "translation", "translate", "sentiment", "classify",
    ],
    ModelTier.BALANCED: [
        "analyze", "explain", "describe", "compare", "search",
        "research", "investigate", "document", "report",
        "implement", "code", "script", "function",
        "refactor", "review", "test", "debug",
    ],
    ModelTier.CAPABLE: [
        "design", "architect", "plan", "strategy", "complex",
        "research deeply", "investigate thoroughly", "comprehensive",
        "optimize", "algorithm", "framework", "system",
        "reasoning", "logic", "prove", "theorem",
        "plan project", "architect solution", "design pattern",
    ],
}


class CostAwareRouter:
    """
    Routes requests to appropriate model tier based on task complexity.
    
    Features:
    - Keyword-based tier selection
    - Explicit tier override capability
    - Cost estimation before request
    - Usage tracking for budget management
    """
    
    def __init__(
        self,
        default_tier: ModelTier = ModelTier.BALANCED,
        budget_daily_usd: Optional[float] = None,
    ):
        self.default_tier = default_tier
        self.budget_daily_usd = budget_daily_usd
        self._usage_stats: Dict[ModelTier, Dict[str, float]] = {
            tier: {"input_tokens": 0, "output_tokens": 0, "total_cost": 0}
            for tier in ModelTier
        }
        self._request_count = 0
        
    def select_tier(
        self,
        query: str,
        explicit_tier: Optional[ModelTier] = None,
        estimated_complexity: Optional[int] = None,
    ) -> ModelTier:
        """
        Select appropriate model tier for a query.
        
        Priority order:
        1. Explicit tier override
        2. Keyword matching
        3. Complexity score
        4. Default tier
        
        Args:
            query: The user query or task description
            explicit_tier: Optional explicit tier override
            estimated_complexity: 1-10 complexity score (optional)
            
        Returns:
            Selected model tier
        """
        query_lower = query.lower()
        
        # 1. Explicit override
        if explicit_tier is not None:
            logger.debug(f"Using explicit tier: {explicit_tier.value}")
            return explicit_tier
        
        # 2. Keyword matching (capable > balanced > fast)
        for tier in [ModelTier.CAPABLE, ModelTier.BALANCED, ModelTier.FAST]:
            keywords = TIER_KEYWORDS.get(tier, [])
            for keyword in keywords:
                # Use word boundary matching for precision
                pattern = rf'\b{re.escape(keyword)}\b'
                if re.search(pattern, query_lower):
                    logger.debug(f"Keyword '{keyword}' matched for tier {tier.value}")
                    return tier
        
        # 3. Complexity score fallback
        if estimated_complexity is not None:
            if estimated_complexity >= 7:
                return ModelTier.CAPABLE
            elif estimated_complexity >= 4:
                return ModelTier.BALANCED
            else:
                return ModelTier.FAST
        
        # 4. Default
        return self.default_tier
    
    def get_model_config(self, tier: ModelTier) -> ModelConfig:
        """Get configuration for a model tier."""
        return MODEL_REGISTRY[tier]
    
    def estimate_cost(
        self,
        tier: ModelTier,
        estimated_input_tokens: int,
        estimated_output_tokens: int,
    ) -> Dict[str, float]:
        """
        Estimate cost for a request.
        
        Args:
            tier: The model tier to use
            estimated_input_tokens: Expected input token count
            estimated_output_tokens: Expected output token count
            
        Returns:
            Cost breakdown dict
        """
        config = MODEL_REGISTRY[tier]
        
        input_cost = (estimated_input_tokens / 1000) * config.cost_per_1k_input
        output_cost = (estimated_output_tokens / 1000) * config.cost_per_1k_output
        total_cost = input_cost + output_cost
        
        return {
            "input_cost": round(input_cost, 6),
            "output_cost": round(output_cost, 6),
            "total_cost": round(total_cost, 6),
            "tier": tier.value,
            "model_id": config.model_id,
        }
    
    def record_usage(
        self,
        tier: ModelTier,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        """Record actual usage for tracking."""
        config = MODEL_REGISTRY[tier]
        
        input_cost = (input_tokens / 1000) * config.cost_per_1k_input
        output_cost = (output_tokens / 1000) * config.cost_per_1k_output
        
        self._usage_stats[tier]["input_tokens"] += input_tokens
        self._usage_stats[tier]["output_tokens"] += output_tokens
        self._usage_stats[tier]["total_cost"] += input_cost + output_cost
        self._request_count += 1
        
        logger.debug(f"Recorded usage for {tier.value}: {input_tokens} in, {output_tokens} out")
    
    def get_usage_report(self) -> Dict[str, Any]:
        """Get comprehensive usage statistics."""
        total_cost = sum(stats["total_cost"] for stats in self._usage_stats.values())
        
        tier_breakdown = {
            tier.value: {
                "input_tokens": int(stats["input_tokens"]),
                "output_tokens": int(stats["output_tokens"]),
                "cost_usd": round(stats["total_cost"], 4),
                "percentage": round(
                    (stats["total_cost"] / total_cost * 100) if total_cost > 0 else 0, 1
                ),
            }
            for tier, stats in self._usage_stats.items()
        }
        
        return {
            "total_requests": self._request_count,
            "total_cost_usd": round(total_cost, 4),
            "budget_remaining": (
                round(self.budget_daily_usd - total_cost, 4)
                if self.budget_daily_usd else None
            ),
            "tier_breakdown": tier_breakdown,
        }
    
    def is_within_budget(self, estimated_cost: float) -> bool:
        """Check if a request is within budget."""
        if self.budget_daily_usd is None:
            return True
            
        current_total = sum(s["total_cost"] for s in self._usage_stats.values())
        return (current_total + estimated_cost) <= self.budget_daily_usd
    
    def route_request(
        self,
        query: str,
        estimated_input_tokens: int = 1000,
        estimated_output_tokens: int = 500,
        explicit_tier: Optional[ModelTier] = None,
    ) -> Dict[str, Any]:
        """
        Full routing decision with cost estimation.
        
        Returns complete routing information including:
        - Selected tier and model
        - Cost estimate
        - Budget status
        
        Args:
            query: User query
            estimated_input_tokens: Expected input size
            estimated_output_tokens: Expected output size
            explicit_tier: Optional tier override
            
        Returns:
            Routing decision dict
        """
        # Select tier
        tier = self.select_tier(query, explicit_tier)
        config = MODEL_REGISTRY[tier]
        
        # Estimate cost
        cost_estimate = self.estimate_cost(
            tier, estimated_input_tokens, estimated_output_tokens
        )
        
        # Check budget
        budget_ok = self.is_within_budget(cost_estimate["total_cost"])
        
        # If over budget, fallback to cheaper tier
        fallback_tier = None
        if not budget_ok and tier != ModelTier.FAST:
            # Try next cheaper tier
            fallback_order = {
                ModelTier.CAPABLE: ModelTier.BALANCED,
                ModelTier.BALANCED: ModelTier.FAST,
            }
            fallback_tier = fallback_order.get(tier)
            if fallback_tier:
                cost_estimate = self.estimate_cost(
                    fallback_tier, estimated_input_tokens, estimated_output_tokens
                )
                tier = fallback_tier
                config = MODEL_REGISTRY[tier]
                budget_ok = self.is_within_budget(cost_estimate["total_cost"])
        
        return {
            "tier": tier.value,
            "model_id": config.model_id,
            "routing_reason": (
                "explicit" if explicit_tier else
                "keyword_match" if tier != self.default_tier else
                "default"
            ),
            "cost_estimate": cost_estimate,
            "within_budget": budget_ok,
            "fallback_used": fallback_tier is not None,
            "latency_estimate_ms": config.avg_latency_ms,
            "supports_reasoning": config.supports_reasoning,
        }
    
    def reset_usage_stats(self) -> None:
        """Reset usage statistics (e.g., daily reset)."""
        self._usage_stats = {
            tier: {"input_tokens": 0, "output_tokens": 0, "total_cost": 0}
            for tier in ModelTier
        }
        self._request_count = 0
        logger.info("Usage stats reset")


# Singleton router instance
_default_router: Optional[CostAwareRouter] = None


def get_router(
    default_tier: ModelTier = ModelTier.BALANCED,
    budget_daily_usd: Optional[float] = None,
) -> CostAwareRouter:
    """Get or create default router instance."""
    global _default_router
    if _default_router is None:
        _default_router = CostAwareRouter(default_tier, budget_daily_usd)
    return _default_router
