"""Speculative Branching (Pattern B) for parallel option exploration."""

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from loguru import logger
from nanobot.providers.base import LLMProvider

@dataclass
class BranchResult:
    branch_id: str
    label: str
    result: str
    duration: float
    success: bool
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass
class ComparisonResult:
    question: str
    branches: list[BranchResult]
    synthesis: str
    recommendation: str
    trade_offs: str
    duration: float

class SpeculativeBrancher:
    def __init__(self, provider: LLMProvider, model: str, workspace: Path, max_branches: int = 4):
        self.provider = provider
        self.model = model
        self.workspace = workspace
        self.max_branches = max_branches

    async def branch(self, question: str, options: list[str], context: str = "") -> ComparisonResult:
        start = time.time()
        options = options[:self.max_branches]
        tasks = [self._explore_option(question, opt, context) for opt in options]
        branches = await asyncio.gather(*tasks)
        synthesis_result = await self._synthesize(question, branches)
        return ComparisonResult(
            question=question, branches=branches,
            synthesis=synthesis_result.get("synthesis", ""),
            recommendation=synthesis_result.get("recommendation", ""),
            trade_offs=synthesis_result.get("trade_offs", ""),
            duration=time.time() - start,
        )

    async def _explore_option(self, question: str, option: str, context: str) -> BranchResult:
        start = time.time()
        branch_id = uuid.uuid4().hex[:8]
        prompt = f"Explore this option thoroughly:\n\nQuestion: {question}\nOption: {option}"
        if context:
            prompt += f"\nContext: {context}"
        prompt += "\n\nProvide a detailed analysis of this option including pros, cons, and key considerations."
        try:
            response = await self.provider.chat(
                messages=[{"role": "user", "content": prompt}], model=self.model,
            )
            return BranchResult(
                branch_id=branch_id, label=option,
                result=response.content or "", duration=time.time() - start, success=True,
            )
        except Exception as e:
            return BranchResult(
                branch_id=branch_id, label=option,
                result="", duration=time.time() - start, success=False, error=str(e),
            )

    async def _synthesize(self, question: str, branches: list[BranchResult]) -> dict:
        branch_text = "\n\n".join(
            f"## Option: {b.label}\n{b.result}" for b in branches if b.success
        )
        prompt = (
            f"Given the question: {question}\n\n"
            f"Here are explorations of each option:\n\n{branch_text}\n\n"
            f"Provide:\n1. A synthesis comparing all options\n"
            f"2. Your recommendation\n3. Key trade-offs for each option"
        )
        try:
            response = await self.provider.chat(
                messages=[{"role": "user", "content": prompt}], model=self.model,
            )
            content = response.content or ""
            return {"synthesis": content, "recommendation": "", "trade_offs": ""}
        except Exception:
            return {"synthesis": "Synthesis failed", "recommendation": "", "trade_offs": ""}
