"""Message and conversation models."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Message(BaseModel):
    """A single message in a conversation."""

    id: int | None = None
    conversation_id: int
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    metadata: dict | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Conversation(BaseModel):
    """A conversation session."""

    id: int | None = None
    user_id: int
    chat_id: int
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class AgentMessage(BaseModel):
    """Internal message format for agent communication."""

    role: Literal["orchestrator", "sub-agent", "tool", "system"]
    task_id: str
    content: str
    status: Literal["pending", "in_progress", "completed", "failed", "escalated"]
    artifacts: list[dict] | None = None
    metadata: dict | None = None
