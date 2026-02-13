"""Adversarial Validation tool — Pattern C."""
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
        return "Adversarially validate code, configs, or plans. Finds edge cases, security holes, and logical flaws."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "artifact": {"type": "string", "description": "The artifact to validate"},
                "artifact_type": {"type": "string", "description": "Type: code, config, plan, documentation"},
                "context": {"type": "string", "description": "Optional context"},
            },
            "required": ["artifact", "artifact_type"],
        }

    async def execute(self, artifact: str, artifact_type: str = "code", context: str = "", **kwargs) -> str:
        try:
            result = await self._validator.validate(artifact=artifact, artifact_type=artifact_type, context=context)
            status = "✅ APPROVED" if result.approved else "❌ ISSUES FOUND"
            parts = [f"## Validation Report ({artifact_type})\n**Status:** {status}\n"]
            if result.issues:
                parts.append(f"### Issues ({len(result.issues)})")
                for issue in result.issues:
                    parts.append(f"- **{issue.severity.value}**: {issue.description}")
            if result.summary:
                parts.append(f"\n### Summary\n{result.summary}")
            return "\n".join(parts)
        except Exception as e:
            return f"Validation failed: {e}"
