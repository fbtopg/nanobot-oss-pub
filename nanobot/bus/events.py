"""Event types for the message bus.

Changes from original:
- InboundMessage has 'mode' field (collect/steer/followup/interrupt)
- InboundMessage has 'lane' field (session/system/background)
- InboundMessage has 'priority' field for ordering
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class MessageMode:
    """Execution modes for incoming messages."""
    COLLECT = "collect"        # Queue behind active run (default)
    STEER = "steer"            # Inject mid-run, redirect
    FOLLOWUP = "followup"      # Append as continuation
    INTERRUPT = "interrupt"    # Cancel current, start new


class LaneType:
    """Lane classification for queue routing."""
    SESSION = "session"        # Per-session, serialized
    SYSTEM = "system"          # Cron, maintenance, subagent results
    BACKGROUND = "background"  # Low priority background work


@dataclass
class InboundMessage:
    """Message received from a chat channel."""

    channel: str              # telegram, discord, slack, whatsapp, system
    sender_id: str            # User identifier
    chat_id: str              # Chat/channel identifier
    content: str              # Message text
    timestamp: datetime = field(default_factory=datetime.now)
    media: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    mode: str = field(default=MessageMode.COLLECT)
    lane: str = field(default="")        # Auto-classified if empty
    priority: int = field(default=10)    # Lower = higher priority (0 = highest)

    @property
    def session_key(self) -> str:
        """Unique key for session identification."""
        return f"{self.channel}:{self.chat_id}"


@dataclass
class OutboundMessage:
    """Message to send to a chat channel."""

    channel: str
    chat_id: str
    content: str
    reply_to: str | None = None
    media: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
