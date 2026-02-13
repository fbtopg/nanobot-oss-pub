"""Adversarial Validation tool — Pattern C.

Changes from original:
- Supports iterative mode (build→break→fix→revalidate)
- Default is iterative for code, single-pass for other types
"""
from typing import Any
from nanobot.agent.tools.base import Tool


class ValidateTool(Tool):
    def __init__(self, validator):
        self._validator = validator

    @property
    def name(self) -> str:
        return "validate"

    @property
    def description(self) -> str:
        return (
            "Adversarially validate code, configs, or plans. "
            "Finds edge cases, security holes, and logical flaws. "
            "For code, runs iterative build→break→fix cycles automatically."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "artifact": {
                    "type": "string",
                    "description": "The artifact to validate",
                },
                "artifact_type": {
                    "type": "string",
                    "description": "Type: code, config, plan, documentation",
                },
                "context": {
                    "type": "string",
                    "description": "Optional context about what the artifact should do",
                },
                "iterative": {
                    "type": "boolean",
                    "description": "Run iterative fix cycles (default true for code)",
                },
            },
            "required": ["artifact", "artifact_type"],
        }

    async def execute(
        self,
        artifact: str,
        artifact_type: str = "code",
        context: str = "",
        iterative: bool | None = None,
        **kwargs,
    ) -> str:
        try:
            # Default: iterative for code/config, single-pass for docs/plans
            use_iterative = iterative if iterative is not None else (
                artifact_type in ("code", "config")
            )

            if use_iterative and hasattr(self._validator, "validate_iterative"):
                result = await self._validator.validate_iterative(
                    artifact=artifact,
                    artifact_type=artifact_type,
                    context=context,
                )
                status = "✅ APPROVED" if result.approved else "❌ ISSUES REMAIN"
                parts = [
                    f"## Validation Report ({artifact_type}) — Iterative",
                    f"**Status:** {status}",
                    f"**Rounds:** {result.total_iterations}",
                    f"**Duration:** {result.total_duration:.1f}s",
                ]

                for i, rnd in enumerate(result.rounds, 1):
                    issue_count = len(rnd.issues)
                    rnd_status = "approved" if rnd.approved else f"{issue_count} issues"
                    parts.append(f"\n### Round {i}: {rnd_status}")
                    for issue in rnd.issues:
                        parts.append(f"- **{issue.severity.value}**: {issue.description}")

                if not result.approved and result.final_artifact != result.original_artifact:
                    parts.append("\n### Attempted Fix (not fully approved)")
                    parts.append(f"```\n{result.final_artifact[:2000]}\n```")
                elif result.approved and result.final_artifact != result.original_artifact:
                    parts.append("\n### Fixed Version")
                    parts.append(f"```\n{result.final_artifact[:2000]}\n```")

                return "\n".join(parts)
            else:
                result = await self._validator.validate(
                    artifact=artifact,
                    artifact_type=artifact_type,
                    context=context,
                )
                status = "✅ APPROVED" if result.approved else "❌ ISSUES FOUND"
                parts = [
                    f"## Validation Report ({artifact_type})",
                    f"**Status:** {status}",
                ]
                if result.issues:
                    parts.append(f"### Issues ({len(result.issues)})")
                    for issue in result.issues:
                        parts.append(
                            f"- **{issue.severity.value}**: {issue.description}"
                        )
                if result.summary:
                    parts.append(f"\n### Summary\n{result.summary}")
                return "\n".join(parts)
        except Exception as e:
            return f"Validation failed: {e}"
