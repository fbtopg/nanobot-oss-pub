"""
Layer 2 – Planning & Coordination: Task decomposition + dependency graph execution.

Implements:
- Decompose user request into dependency graph (DAG)
- Schedule parallel execution of independent nodes
- Dynamic replanning when sub-tasks fail or new info emerges
- Yield to human when replanning options are ambiguous
"""

from __future__ import annotations
import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Awaitable
from loguru import logger


class NodeStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"        # All deps satisfied
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class PlanNode:
    """A single task in the execution plan."""
    id: str
    description: str
    dependencies: list[str] = field(default_factory=list)
    status: NodeStatus = NodeStatus.PENDING
    result: str = ""
    error: str = ""
    started_at: float = 0.0
    completed_at: float = 0.0
    approach: str = ""       # How to execute: "llm", "tool", "subagent"
    tool_hint: str = ""      # Suggested tool name
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        if self.started_at and self.completed_at:
            return self.completed_at - self.started_at
        return 0.0


@dataclass
class ExecutionPlan:
    """A DAG of tasks to execute."""
    id: str
    goal: str
    nodes: dict[str, PlanNode] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    completed_at: float = 0.0
    replan_count: int = 0

    def add_node(
        self,
        description: str,
        dependencies: list[str] | None = None,
        approach: str = "llm",
        tool_hint: str = "",
        node_id: str | None = None,
    ) -> str:
        nid = node_id or uuid.uuid4().hex[:8]
        self.nodes[nid] = PlanNode(
            id=nid,
            description=description,
            dependencies=dependencies or [],
            approach=approach,
            tool_hint=tool_hint,
        )
        return nid

    def get_ready_nodes(self) -> list[PlanNode]:
        """Get nodes whose dependencies are all completed."""
        ready = []
        for node in self.nodes.values():
            if node.status != NodeStatus.PENDING:
                continue
            deps_met = all(
                self.nodes[d].status == NodeStatus.COMPLETED
                for d in node.dependencies
                if d in self.nodes
            )
            if deps_met:
                ready.append(node)
        return ready

    def mark_running(self, node_id: str):
        if node_id in self.nodes:
            self.nodes[node_id].status = NodeStatus.RUNNING
            self.nodes[node_id].started_at = time.time()

    def mark_completed(self, node_id: str, result: str):
        if node_id in self.nodes:
            self.nodes[node_id].status = NodeStatus.COMPLETED
            self.nodes[node_id].result = result
            self.nodes[node_id].completed_at = time.time()

    def mark_failed(self, node_id: str, error: str):
        if node_id in self.nodes:
            self.nodes[node_id].status = NodeStatus.FAILED
            self.nodes[node_id].error = error
            self.nodes[node_id].completed_at = time.time()

    def mark_skipped(self, node_id: str, reason: str = "dependency failed"):
        if node_id in self.nodes:
            self.nodes[node_id].status = NodeStatus.SKIPPED
            self.nodes[node_id].error = reason
            self.nodes[node_id].completed_at = time.time()

    @property
    def is_complete(self) -> bool:
        return all(
            n.status in (NodeStatus.COMPLETED, NodeStatus.SKIPPED, NodeStatus.FAILED)
            for n in self.nodes.values()
        )

    @property
    def has_failures(self) -> bool:
        return any(n.status == NodeStatus.FAILED for n in self.nodes.values())

    @property
    def completed_results(self) -> dict[str, str]:
        return {
            nid: n.result
            for nid, n in self.nodes.items()
            if n.status == NodeStatus.COMPLETED
        }

    def get_dependents(self, node_id: str) -> list[PlanNode]:
        """Get nodes that depend on the given node."""
        return [
            n for n in self.nodes.values()
            if node_id in n.dependencies
        ]

    def summary(self) -> str:
        lines = [f"Plan: {self.goal} ({len(self.nodes)} steps)"]
        for nid, node in self.nodes.items():
            deps = f" (after: {', '.join(node.dependencies)})" if node.dependencies else ""
            status_icon = {
                "pending": "⏳", "ready": "🟢", "running": "🔄",
                "completed": "✅", "failed": "❌", "skipped": "⏭️",
            }.get(node.status, "?")
            lines.append(f"  {status_icon} [{nid}] {node.description}{deps}")
            if node.status == NodeStatus.COMPLETED and node.result:
                lines.append(f"       → {node.result[:100]}")
            if node.status == NodeStatus.FAILED and node.error:
                lines.append(f"       ✗ {node.error[:100]}")
        if self.replan_count > 0:
            lines.append(f"  (replanned {self.replan_count} times)")
        return "\n".join(lines)

    def to_context(self) -> str:
        """Generate context string for LLM showing plan state + completed results."""
        parts = [f"## Current Plan: {self.goal}\n"]
        completed = []
        remaining = []
        for nid, node in self.nodes.items():
            if node.status == NodeStatus.COMPLETED:
                completed.append(f"- [{nid}] {node.description}: {node.result[:300]}")
            elif node.status == NodeStatus.FAILED:
                completed.append(f"- [{nid}] {node.description}: FAILED — {node.error[:200]}")
            elif node.status != NodeStatus.SKIPPED:
                remaining.append(f"- [{nid}] {node.description}")
        if completed:
            parts.append("### Completed:\n" + "\n".join(completed))
        if remaining:
            parts.append("### Remaining:\n" + "\n".join(remaining))
        return "\n\n".join(parts)


class Planner:
    """Creates execution plans from user requests using LLM decomposition."""

    def __init__(self, provider: Any, model: str):
        self.provider = provider
        self.model = model

    async def decompose(self, goal: str, context: str = "") -> ExecutionPlan:
        """Decompose a goal into an execution plan (DAG)."""
        plan = ExecutionPlan(id=uuid.uuid4().hex[:8], goal=goal)

        prompt = self._build_decomposition_prompt(goal, context)
        try:
            response = await self.provider.chat(
                messages=[{"role": "user", "content": prompt}],
                model=self.model,
                temperature=0.3,
            )
            content = response.content or ""
            self._parse_plan(content, plan)
        except Exception as e:
            logger.error(f"Plan decomposition failed: {e}")
            # Fallback: single node
            plan.add_node(goal, approach="llm")

        if not plan.nodes:
            plan.add_node(goal, approach="llm")

        logger.info(f"📋 Plan created: {len(plan.nodes)} steps for: {goal[:50]}")
        return plan

    async def replan(
        self,
        plan: ExecutionPlan,
        failed_node: PlanNode,
        context: str = "",
    ) -> list[dict[str, str]]:
        """Generate replanning options when a node fails.

        Returns list of options:
          [{"label": "...", "description": "...", "action": "modify|substitute|skip|yield"}]
        """
        prompt = (
            f"A task in an execution plan has failed.\n\n"
            f"## Plan Goal\n{plan.goal}\n\n"
            f"## Failed Step\n{failed_node.description}\n"
            f"Error: {failed_node.error}\n\n"
            f"## Completed So Far\n{plan.to_context()}\n\n"
        )
        if context:
            prompt += f"## Additional Context\n{context}\n\n"
        prompt += (
            "Suggest 2-3 alternatives. For each, provide:\n"
            "- label: short name\n"
            "- description: what to do differently\n"
            "- action: one of 'modify' (change approach), 'substitute' (replace step), "
            "'skip' (skip and continue), 'yield' (ask human)\n\n"
            "Format as JSON array."
        )

        try:
            response = await self.provider.chat(
                messages=[{"role": "user", "content": prompt}],
                model=self.model,
                temperature=0.3,
            )
            content = response.content or ""
            # Try to parse JSON from response
            import re
            json_match = re.search(r'$$.*$$', content, re.DOTALL)
            if json_match:
                options = json.loads(json_match.group())
                return options
        except Exception as e:
            logger.error(f"Replan failed: {e}")

        # Default options
        return [
            {"label": "Retry with different approach", "description": "Try again", "action": "modify"},
            {"label": "Skip and continue", "description": "Skip failed step", "action": "skip"},
            {"label": "Ask human", "description": "Yield to human for guidance", "action": "yield"},
        ]

    def _build_decomposition_prompt(self, goal: str, context: str) -> str:
        parts = [
            "Decompose this task into a step-by-step execution plan.",
            "Each step should be a concrete, actionable task.",
            "Steps can depend on other steps (for ordering).",
            "Steps without dependencies can run in parallel.",
            "",
            f"## Task\n{goal}",
        ]
        if context:
            parts.append(f"\n## Context\n{context}")
        parts.append("""
## Output Format
For each step, output one line:
STEP <id> | <description> | depends:<comma-separated-dep-ids-or-none> | approach:<llm|tool|subagent> | tool:<tool-name-or-none>

Example:
STEP s1 | Research current best practices for X | depends:none | approach:subagent | tool:none
STEP s2 | Fetch the existing config file | depends:none | approach:tool | tool:read_file
STEP s3 | Analyze findings and propose changes | depends:s1,s2 | approach:llm | tool:none
STEP s4 | Implement the changes | depends:s3 | approach:tool | tool:write_file
STEP s5 | Validate the implementation | depends:s4 | approach:tool | tool:validate

Keep it to 2-7 steps. Be specific, not generic.""")
        return "\n".join(parts)

    def _parse_plan(self, raw: str, plan: ExecutionPlan):
        """Parse LLM output into plan nodes."""
        import re
        for line in raw.split("\n"):
            line = line.strip()
            match = re.match(
                r"STEP\s+(\S+)\s*\|\s*(.+?)\s*\|\s*depends?:(.+?)\s*\|\s*approach:(\w+)\s*\|\s*tool:(\S+)",
                line,
                re.IGNORECASE,
            )
            if not match:
                continue
            nid = match.group(1)
            desc = match.group(2).strip()
            deps_raw = match.group(3).strip()
            approach = match.group(4).strip().lower()
            tool = match.group(5).strip()

            deps = []
            if deps_raw.lower() != "none":
                deps = [d.strip() for d in deps_raw.split(",") if d.strip()]

            plan.add_node(
                description=desc,
                dependencies=deps,
                approach=approach if approach in ("llm", "tool", "subagent") else "llm",
                tool_hint=tool if tool.lower() != "none" else "",
                node_id=nid,
            )


class PlanExecutor:
    """Executes a plan by running ready nodes in parallel."""

    def __init__(
        self,
        provider: Any,
        model: str,
        execute_fn: Callable[[str, str, str], Awaitable[str]],
        max_parallel: int = 3,
        max_replans: int = 3,
        yield_manager: Any = None,
        shared_memory: Any = None,
    ):
        self.provider = provider
        self.model = model
        self.execute_fn = execute_fn  # (description, approach, context) -> result
        self.max_parallel = max_parallel
        self.max_replans = max_replans
        self.planner = Planner(provider, model)
        self._yield_manager = yield_manager
        self._shared_memory = shared_memory

    async def execute_plan(self, plan: ExecutionPlan) -> ExecutionPlan:
        """Execute all nodes in dependency order, parallel where possible."""
        logger.info(f"📋 Executing plan: {plan.goal} ({len(plan.nodes)} steps)")

        while not plan.is_complete:
            ready = plan.get_ready_nodes()
            if not ready:
                # No ready nodes but plan not complete — all remaining have unmet deps
                # Check for failed dependencies
                stuck = [
                    n for n in plan.nodes.values()
                    if n.status == NodeStatus.PENDING
                ]
                if stuck:
                    for node in stuck:
                        # Check if any dependency failed
                        failed_deps = [
                            d for d in node.dependencies
                            if d in plan.nodes and plan.nodes[d].status == NodeStatus.FAILED
                        ]
                        if failed_deps:
                            plan.mark_skipped(
                                node.id,
                                f"dependency failed: {', '.join(failed_deps)}",
                            )
                    # If still stuck after skipping, break
                    if not plan.get_ready_nodes() and not plan.is_complete:
                        logger.warning("📋 Plan stuck — no executable nodes remain")
                        break
                continue

            # Execute ready nodes (up to max_parallel)
            batch = ready[:self.max_parallel]
            tasks = []
            for node in batch:
                plan.mark_running(node.id)
                self._write_progress(plan, node, "running")
                tasks.append(self._execute_node(plan, node))

            await asyncio.gather(*tasks)

        plan.completed_at = time.time()
        self._write_progress_summary(plan)
        logger.info(
            f"📋 Plan completed: "
            f"{sum(1 for n in plan.nodes.values() if n.status == NodeStatus.COMPLETED)}/{len(plan.nodes)} succeeded"
        )
        return plan

    async def _execute_node(self, plan: ExecutionPlan, node: PlanNode):
        """Execute a single node, handling failure with replanning."""
        context = plan.to_context()
        try:
            result = await self.execute_fn(node.description, node.approach, context)
            plan.mark_completed(node.id, result)
            self._write_progress(plan, node, "completed")
            logger.info(f"  ✅ [{node.id}] {node.description[:50]}")
        except Exception as e:
            error = str(e)
            plan.mark_failed(node.id, error)
            self._write_progress(plan, node, "failed")
            logger.warning(f"  ❌ [{node.id}] {node.description[:50]}: {error[:100]}")

            # Attempt replan
            if plan.replan_count < self.max_replans:
                await self._handle_failure(plan, node)

    async def _handle_failure(self, plan: ExecutionPlan, failed_node: PlanNode):
        """Handle a failed node by generating replan options."""
        options = await self.planner.replan(plan, failed_node)

        if not options:
            return

        # Auto-select best option (prefer modify > substitute > skip > yield)
        priority = {"modify": 0, "substitute": 1, "skip": 2, "yield": 3}
        options.sort(key=lambda o: priority.get(o.get("action", "yield"), 99))
        best = options[0]
        action = best.get("action", "yield")

        if action == "skip":
            plan.mark_skipped(failed_node.id, best.get("description", "replanned: skip"))
            plan.replan_count += 1
            logger.info(f"  🔄 Replan: skipping [{failed_node.id}]")

        elif action == "modify":
            # Reset the node and update description
            failed_node.status = NodeStatus.PENDING
            failed_node.error = ""
            failed_node.description = best.get("description", failed_node.description)
            plan.replan_count += 1
            logger.info(f"  🔄 Replan: modifying [{failed_node.id}]")

        elif action == "substitute":
            # Mark old as skipped, add new node
            plan.mark_skipped(failed_node.id, "replaced by substitute")
            new_id = plan.add_node(
                description=best.get("description", "substitute task"),
                dependencies=failed_node.dependencies,
                approach="llm",
            )
            # Update dependents to point to new node
            for dep in plan.get_dependents(failed_node.id):
                dep.dependencies = [
                    new_id if d == failed_node.id else d
                    for d in dep.dependencies
                ]
            plan.replan_count += 1
            logger.info(f"  🔄 Replan: substituted [{failed_node.id}] → [{new_id}]")

        elif action == "yield":
            if self._yield_manager:
                try:
                    from nanobot.agent.yield_protocol import YieldReason, NotificationPriority
                    self._yield_manager.create_yield(
                        reason=YieldReason.DECISION_REQUIRED,
                        decision_needed=f"Plan step failed: {failed_node.description}",
                        options=[
                            {"option": o.get("label", "?"), "tradeoff": o.get("description", "")}
                            for o in options
                        ],
                        priority=NotificationPriority.P1_NOTIFY,
                        work_completed=plan.to_context()[:500],
                    )
                except Exception:
                    pass
            logger.info(f"  🤚 Replan: yielding to human for [{failed_node.id}]")

    def _write_progress(self, plan: ExecutionPlan, node: PlanNode, status: str):
        if not self._shared_memory:
            return
        try:
            self._shared_memory.write(
                key=f"plan:{plan.id}:{node.id}",
                value={"status": status, "description": node.description[:200]},
                entry_type="progress",
                author="planner",
            )
        except Exception:
            pass

    def _write_progress_summary(self, plan: ExecutionPlan):
        if not self._shared_memory:
            return
        try:
            self._shared_memory.write(
                key=f"plan:{plan.id}:summary",
                value=plan.summary()[:1000],
                entry_type="result",
                author="planner",
            )
        except Exception:
            pass
