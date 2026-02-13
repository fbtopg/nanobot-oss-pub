"""Plan tool — exposes task decomposition + DAG execution to the agent."""
from typing import Any
from nanobot.agent.tools.base import Tool


class PlanTool(Tool):
    def __init__(self, planner, executor, provider, model):
        self._planner = planner
        self._executor = executor
        self._provider = provider
        self._model = model

    @property
    def name(self) -> str:
        return "plan"

    @property
    def description(self) -> str:
        return (
            "Decompose a complex task into a step-by-step execution plan with "
            "dependency tracking. Steps run in parallel where possible. "
            "Use this for multi-step tasks that benefit from structured execution."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "goal": {
                    "type": "string",
                    "description": "The task/goal to decompose and execute",
                },
                "context": {
                    "type": "string",
                    "description": "Optional context about the task",
                },
                "plan_only": {
                    "type": "boolean",
                    "description": "If true, only create the plan without executing (default false)",
                },
            },
            "required": ["goal"],
        }

    async def execute(
        self,
        goal: str,
        context: str = "",
        plan_only: bool = False,
        **kwargs,
    ) -> str:
        try:
            plan = await self._planner.decompose(goal, context)

            if plan_only:
                return f"## Execution Plan\n\n{plan.summary()}"

            executed = await self._executor.execute_plan(plan)

            parts = [f"## Plan Results: {goal}\n"]
            parts.append(executed.summary())

            # Collect all completed results
            results = executed.completed_results
            if results:
                parts.append("\n### Results")
                for nid, result in results.items():
                    node = executed.nodes[nid]
                    parts.append(f"\n**{node.description}:**\n{result[:500]}")

            if executed.has_failures:
                failed = [n for n in executed.nodes.values() if n.status.value == "failed"]
                parts.append(f"\n### ⚠️ {len(failed)} step(s) failed")
                for n in failed:
                    parts.append(f"- [{n.id}] {n.description}: {n.error[:200]}")

            return "\n".join(parts)

        except Exception as e:
            return f"Planning failed: {e}"
