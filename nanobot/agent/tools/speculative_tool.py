"""Speculative Branching tool — Pattern B."""
from typing import Any
from nanobot.agent.tools.base import Tool

class SpeculativeTool(Tool):
    def __init__(self, brancher):
        self._brancher = brancher

    @property
    def name(self) -> str:
        return "speculative_branch"

    @property
    def description(self) -> str:
        return "Explore multiple options in parallel and compare them. Use for decisions with multiple valid paths."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "The decision to explore"},
                "options": {"type": "array", "items": {"type": "string"}, "description": "Options to compare"},
                "context": {"type": "string", "description": "Optional context"},
            },
            "required": ["question", "options"],
        }

    async def execute(self, question: str, options: list[str], context: str = "", **kwargs) -> str:
        try:
            result = await self._brancher.branch(question=question, options=options, context=context)
            parts = [f"## Speculative Branching: {question}\n"]
            if result.synthesis:
                parts.append(f"### Synthesis\n{result.synthesis}\n")
            for br in result.branches:
                parts.append(f"\n**{br.label}:** {br.result[:500]}")
            return "\n".join(parts)
        except Exception as e:
            return f"Speculative branching failed: {e}"
