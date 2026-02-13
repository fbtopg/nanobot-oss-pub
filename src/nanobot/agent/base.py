"""Base agent class."""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nanobot.config import Settings
    from nanobot.db.connection import Database


class BaseAgent(ABC):
    """Base class for all agents."""

    def __init__(
        self,
        settings: "Settings",
        database: "Database",
        agent_id: str,
    ) -> None:
        """Initialize the agent.

        Args:
            settings: Application settings.
            database: Database connection.
            agent_id: Unique identifier for this agent.
        """
        self.settings = settings
        self.db = database
        self.agent_id = agent_id

    @abstractmethod
    async def execute(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a task.

        Args:
            task: The task description.
            context: Optional context from parent agent.

        Returns:
            Task result dictionary.
        """
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Return agent description for orchestrator selection."""
        ...
