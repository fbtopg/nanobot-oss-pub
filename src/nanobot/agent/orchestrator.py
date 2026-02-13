"""Main orchestrator agent that coordinates sub-agents."""

import logging
from typing import TYPE_CHECKING, Any

from nanobot.agent.base import BaseAgent

if TYPE_CHECKING:
    from nanobot.config import Settings
    from nanobot.db.connection import Database

logger = logging.getLogger(__name__)


class Orchestrator:
    """Top-level orchestrator that coordinates sub-agents."""

    def __init__(self, settings: "Settings", database: "Database") -> None:
        """Initialize the orchestrator.

        Args:
            settings: Application settings.
            database: Database connection.
        """
        self.settings = settings
        self.db = database
        self._agents: dict[str, BaseAgent] = {}

    def register_agent(self, agent: BaseAgent) -> None:
        """Register a sub-agent.

        Args:
            agent: The agent to register.
        """
        self._agents[agent.agent_id] = agent
        logger.debug("Registered agent: %s", agent.agent_id)

    async def process_request(
        self, user_id: int, message: str, conversation_id: int | None = None
    ) -> str:
        """Process a user request.

        Args:
            user_id: The user's ID.
            message: The user's message.
            conversation_id: Optional conversation ID for context.

        Returns:
            Response message.
        """
        logger.info("Processing request from user %d", user_id)

        # TODO: Implement delegation logic
        # 1. Analyze request
        # 2. Determine if decomposition needed
        # 3. Delegate to sub-agents
        # 4. Aggregate results

        return "Orchestrator integration in progress..."

    async def _decompose_task(self, task: str) -> list[dict[str, Any]]:
        """Decompose a task into sub-tasks.

        Args:
            task: The task to decompose.

        Returns:
            List of sub-task specifications.
        """
        # TODO: Use LLM to decompose tasks
        return [{"agent_id": "research", "task": task}]

    async def _execute_sub_task(self, sub_task: dict[str, Any]) -> dict[str, Any]:
        """Execute a sub-task.

        Args:
            sub_task: Sub-task specification.

        Returns:
            Sub-task result.
        """
        agent_id = sub_task.get("agent_id")
        task = sub_task.get("task", "")

        if agent_id not in self._agents:
            return {"error": f"Unknown agent: {agent_id}"}

        agent = self._agents[agent_id]
        return await agent.execute(task)
