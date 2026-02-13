"""Adversarial Validation (Pattern C): builder-breaker review cycles."""

from __future__ import annotations
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from nanobot.providers.base import LLMProvider

class ValidationSeverity(Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"

@dataclass
class ValidationIssue:
    severity: ValidationSeverity
    description: str
    suggestion: str = ""

@dataclass
class ValidationResult:
    issues: list[ValidationIssue]
    approved: bool
    iteration: int
    summary: str = ""
    duration: float = 0.0

class AdversarialValidator:
    def __init__(self, provider: LLMProvider, model: str, max_iterations: int = 3):
        self.provider = provider
        self.model = model
        self.max_iterations = max_iterations

    async def validate(self, artifact: str, artifact_type: str = "code", context: str = "", iteration: int = 1) -> ValidationResult:
        start = time.time()
        system_prompt = self._build_breaker_prompt(artifact_type)
        user_parts = [f"## Artifact ({artifact_type})\n\n```\n{artifact}\n```"]
        if context:
            user_parts.insert(0, f"## Context\n\n{context}\n")
        response = await self.provider.chat(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "\n\n".join(user_parts)},
            ],
            model=self.model,
        )
        return self._parse_response(response.content or "", iteration, time.time() - start)

    def _build_breaker_prompt(self, artifact_type: str) -> str:
        return (
            f"You are an adversarial reviewer for {artifact_type} artifacts. "
            f"Your job is to find flaws, edge cases, security issues, logical errors, "
            f"and performance problems. Be thorough and critical. "
            f"For each issue found, provide severity (INFO/WARNING/CRITICAL), "
            f"a description, and a suggestion for fixing it. "
            f"If the artifact is solid, say APPROVED with a brief summary."
        )

    def _parse_response(self, raw: str, iteration: int, duration: float) -> ValidationResult:
        issues = []
        for sev in ValidationSeverity:
            for match in re.finditer(rf"\*?\*?{sev.value}\*?\*?[:\s]+(.+?)(?:\n|$)", raw, re.IGNORECASE):
                issues.append(ValidationIssue(severity=sev, description=match.group(1).strip()))
        approved = "APPROVED" in raw.upper() and not any(i.severity == ValidationSeverity.CRITICAL for i in issues)
        return ValidationResult(
            issues=issues, approved=approved, iteration=iteration,
            summary=raw[:500], duration=duration,
        )
