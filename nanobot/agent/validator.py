"""Adversarial Validation (Pattern C): builder-breaker review cycles.

Changes from original:
- Added validate_iterative() for multi-round build→break→fix→revalidate
- Builder agent generates fixes, breaker re-reviews
- Stops when approved or max iterations reached
"""

from __future__ import annotations
import json
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from loguru import logger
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


@dataclass
class IterativeValidationResult:
    """Result of a full build→break→fix cycle."""
    original_artifact: str
    final_artifact: str
    rounds: list[ValidationResult]
    approved: bool
    total_duration: float = 0.0
    total_iterations: int = 0


class AdversarialValidator:
    def __init__(self, provider: LLMProvider, model: str, max_iterations: int = 3):
        self.provider = provider
        self.model = model
        self.max_iterations = max_iterations

    async def validate(
        self,
        artifact: str,
        artifact_type: str = "code",
        context: str = "",
        iteration: int = 1,
    ) -> ValidationResult:
        """Single-pass breaker review."""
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

    async def validate_iterative(
        self,
        artifact: str,
        artifact_type: str = "code",
        context: str = "",
    ) -> IterativeValidationResult:
        """Full build→break→fix→revalidate cycle.

        1. Breaker reviews the artifact
        2. If issues found, builder generates a fixed version
        3. Breaker re-reviews
        4. Repeat until approved or max_iterations reached
        """
        start = time.time()
        current_artifact = artifact
        rounds: list[ValidationResult] = []

        for i in range(1, self.max_iterations + 1):
            # BREAK: Review current artifact
            result = await self.validate(
                artifact=current_artifact,
                artifact_type=artifact_type,
                context=context,
                iteration=i,
            )
            rounds.append(result)

            if result.approved:
                logger.info(f"🛡️ Validator: approved at round {i}")
                return IterativeValidationResult(
                    original_artifact=artifact,
                    final_artifact=current_artifact,
                    rounds=rounds,
                    approved=True,
                    total_duration=time.time() - start,
                    total_iterations=i,
                )

            # BUILD: Generate fix based on issues
            if i < self.max_iterations:
                critical_issues = [
                    iss for iss in result.issues
                    if iss.severity in (ValidationSeverity.CRITICAL, ValidationSeverity.WARNING)
                ]
                if not critical_issues:
                    # Only INFO issues — good enough
                    logger.info(f"🛡️ Validator: only INFO issues at round {i}, accepting")
                    result.approved = True
                    return IterativeValidationResult(
                        original_artifact=artifact,
                        final_artifact=current_artifact,
                        rounds=rounds,
                        approved=True,
                        total_duration=time.time() - start,
                        total_iterations=i,
                    )

                fixed = await self._generate_fix(
                    artifact=current_artifact,
                    artifact_type=artifact_type,
                    issues=critical_issues,
                    context=context,
                )
                if fixed and fixed != current_artifact:
                    current_artifact = fixed
                    logger.info(f"🛡️ Validator: builder generated fix at round {i}")
                else:
                    logger.warning(f"🛡️ Validator: builder couldn't fix at round {i}")
                    break

        return IterativeValidationResult(
            original_artifact=artifact,
            final_artifact=current_artifact,
            rounds=rounds,
            approved=False,
            total_duration=time.time() - start,
            total_iterations=len(rounds),
        )

    async def _generate_fix(
        self,
        artifact: str,
        artifact_type: str,
        issues: list[ValidationIssue],
        context: str,
    ) -> str | None:
        """Builder role: generate a fixed version of the artifact."""
        issues_text = "\n".join(
            f"- [{iss.severity.value}] {iss.description}"
            + (f" (suggestion: {iss.suggestion})" if iss.suggestion else "")
            for iss in issues
        )
        prompt = (
            f"You are a builder fixing a {artifact_type} artifact.\n\n"
            f"## Current Artifact\n```\n{artifact}\n```\n\n"
            f"## Issues Found\n{issues_text}\n\n"
        )
        if context:
            prompt += f"## Context\n{context}\n\n"
        prompt += (
            f"Generate a FIXED version of the artifact that addresses all issues. "
            f"Return ONLY the fixed artifact, no explanations."
        )
        try:
            response = await self.provider.chat(
                messages=[{"role": "user", "content": prompt}],
                model=self.model,
            )
            content = response.content or ""
            # Try to extract code block
            code_match = re.search(r"```(?:\w+)?\n(.*?)```", content, re.DOTALL)
            if code_match:
                return code_match.group(1).strip()
            return content.strip()
        except Exception as e:
            logger.error(f"Builder fix failed: {e}")
            return None

    def _build_breaker_prompt(self, artifact_type: str) -> str:
        return (
            f"You are an adversarial reviewer for {artifact_type} artifacts. "
            f"Your job is to find flaws, edge cases, security issues, logical errors, "
            f"and performance problems. Be thorough and critical.\n\n"
            f"For each issue, use this exact format on its own line:\n"
            f"**CRITICAL**: description of critical issue\n"
            f"**WARNING**: description of warning\n"
            f"**INFO**: description of minor note\n\n"
            f"If the artifact is solid with no significant issues, write APPROVED "
            f"followed by a brief summary."
        )

    def _parse_response(self, raw: str, iteration: int, duration: float) -> ValidationResult:
        issues = []
        for sev in ValidationSeverity:
            for match in re.finditer(
                rf"\*?\*?{sev.value}\*?\*?[:\s]+(.+?)(?:\n|$)", raw, re.IGNORECASE
            ):
                desc = match.group(1).strip()
                if desc:
                    issues.append(ValidationIssue(severity=sev, description=desc))
        approved = (
            "APPROVED" in raw.upper()
            and not any(i.severity == ValidationSeverity.CRITICAL for i in issues)
        )
        return ValidationResult(
            issues=issues,
            approved=approved,
            iteration=iteration,
            summary=raw[:500],
            duration=duration,
        )
