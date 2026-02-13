"""
Channel base class for all communication channels.
Provides common interface for different messaging platforms.
"""

import logging
import asyncio
from abc import ABC, abstractmethod
from typing import Optional, Any, Callable, AsyncIterator
from dataclasses import dataclass
from enum import Enum, auto

logger = logging.getLogger(__name__)


class ChannelState(Enum):
    """Channel connection states."""
    DISCONNECTED = auto()
    CONNECTING = auto()
    CONNECTED = auto()
    RECONNECTING = auto()
    ERROR = auto()


@dataclass
class ChannelMessage:
    """A message received from a channel."""
    content: Any
    user_id: str
    chat_id: str
    message_id: Optional[str] = None
    timestamp: Optional[float] = None
    metadata: dict = None
    
    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}
        if self.timestamp is None:
            import time
            self.timestamp = time.time()


@dataclass
class OutgoingMessage:
    """A message to be sent through a channel."""
    content: Any
    chat_id: str
    reply_to: Optional[str] = None
    metadata: dict = None
    
    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}


class Channel(ABC):
    """
    Base class for all communication channels.
    
    Channels handle the communication with external messaging platforms
    like Telegram, Discord, Slack, etc.
    """
    
    def __init__(
        self,
        name: str,
        config: Optional[dict] = None
    ):
        self._name = name
        self._config = config or {}
        self._state = ChannelState.DISCONNECTED
        self._state_lock = asyncio.Lock()
        self._message_handlers: list[Callable[[ChannelMessage], Any]] = []
        self._error_handlers: list[Callable[[Exception], Any]] = []
        self._running = False
        
    @property
    def name(self) -> str:
        """Channel name."""
        return self._name
        
    @property
    def state(self) -> ChannelState:
        """Current connection state."""
        return self._state
        
    @property
    def is_connected(self) -> bool:
        """Check if channel is connected."""
        return self._state == ChannelState.CONNECTED
        
    @property
    def is_running(self) -> bool:
        """Check if channel is running."""
        return self._running
        
    async def _set_state(self, state: ChannelState):
        """Set channel state (thread-safe)."""
        async with self._state_lock:
            old_state = self._state
            self._state = state
            logger.debug(f"Channel {self._name} state: {old_state.name} -> {state.name}")
            
    def on_message(self, handler: Callable[[ChannelMessage], Any]) -> Callable[[], None]:
        """
        Register a message handler.
        
        Args:
            handler: Callback for received messages
            
        Returns:
            Unsubscribe function
        """
        self._message_handlers.append(handler)
        
        def unsubscribe():
            if handler in self._message_handlers:
                self._message_handlers.remove(handler)
                
        return unsubscribe
        
    def on_error(self, handler: Callable[[Exception], Any]) -> Callable[[], None]:
        """
        Register an error handler.
        
        Args:
            handler: Callback for errors
            
        Returns:
            Unsubscribe function
        """
        self._error_handlers.append(handler)
        
        def unsubscribe():
            if handler in self._error_handlers:
                self._error_handlers.remove(handler)
                
        return unsubscribe
        
    async def _notify_message(self, message: ChannelMessage):
        """Notify all message handlers."""
        for handler in self._message_handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(message)
                else:
                    handler(message)
            except Exception as e:
                logger.error(f"Message handler error: {e}")
                
    async def _notify_error(self, error: Exception):
        """Notify all error handlers."""
        for handler in self._error_handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(error)
                else:
                    handler(error)
            except Exception as e:
                logger.error(f"Error handler error: {e}")
                
    @abstractmethod
    async def connect(self):
        """Connect to the channel."""
        pass
        
    @abstractmethod
    async def disconnect(self):
        """Disconnect from the channel."""
        pass
        
    @abstractmethod
    async def send(self, message: OutgoingMessage) -> bool:
        """
        Send a message through the channel.
        
        Args:
            message: Message to send
            
        Returns:
            True if sent successfully
        """
        pass
        
    @abstractmethod
    async def start_listening(self):
        """Start listening for incoming messages."""
        pass
        
    async def start(self):
        """Start the channel (connect and listen)."""
        try:
            self._running = True
            await self.connect()
            await self.start_listening()
            logger.info(f"Channel {self._name} started")
        except Exception as e:
            logger.warning(f"Failed to start channel {self._name}: {e}")
            self._running = False
            await self._set_state(ChannelState.ERROR)
            
    async def stop(self):
        """Stop the channel."""
        self._running = False
        try:
            await self.disconnect()
            logger.info(f"Channel {self._name} stopped")
        except Exception as e:
            logger.error(f"Error stopping channel {self._name}: {e}")
            
    def get_stats(self) -> dict:
        """Get channel statistics."""
        return {
            'name': self._name,
            'state': self._state.name,
            'connected': self.is_connected,
            'running': self._running,
            'message_handlers': len(self._message_handlers),
            'error_handlers': len(self._error_handlers)
        }
