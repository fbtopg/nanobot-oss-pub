"""
Event system for loosely coupled component communication.
Provides publish/subscribe pattern with async support.
"""

import logging
import asyncio
import inspect
from typing import Any, Callable, Type, TypeVar, Optional
from dataclasses import dataclass
from collections import defaultdict

logger = logging.getLogger(__name__)

T = TypeVar('T')


@dataclass(frozen=True)
class Event:
    """Base class for all events."""
    timestamp: float = None
    
    def __post_init__(self):
        if self.timestamp is None:
            object.__setattr__(self, 'timestamp', asyncio.get_event_loop().time())


class SessionCreated(Event):
    """Emitted when a new session is created."""
    session_key: str


class SessionEnded(Event):
    """Emitted when a session ends."""
    session_key: str


class MessageReceived(Event):
    """Emitted when a message is received from a channel."""
    session_key: str
    channel: str
    content: Any


class MessageSent(Event):
    """Emitted when a message is sent to a channel."""
    session_key: str
    channel: str
    content: Any


class SystemEvent(Event):
    """Base class for system-level events."""
    pass


class ShutdownRequested(SystemEvent):
    """Emitted when system shutdown is requested."""
    reason: Optional[str] = None


class EventBus:
    """
    Event bus for publish/subscribe communication.
    Type-safe event handling with async support.
    """
    
    def __init__(self):
        # Map event types to list of handlers
        self._handlers: dict[Type[Event], list[Callable[[Event], Any]]] = defaultdict(list)
        self._global_handlers: list[Callable[[Event], Any]] = []
        self._running = False
        self._event_queue: asyncio.Queue = asyncio.Queue()
        self._dispatch_task: Optional[asyncio.Task] = None
        
    async def start(self):
        """Start the event dispatch loop."""
        self._running = True
        self._dispatch_task = asyncio.create_task(self._dispatch_loop())
        logger.info("EventBus started")
        
    async def stop(self):
        """Stop the event dispatch loop."""
        self._running = False
        if self._dispatch_task:
            self._dispatch_task.cancel()
            try:
                await self._dispatch_task
            except asyncio.CancelledError:
                pass
        logger.info("EventBus stopped")
        
    async def publish(self, event: Event) -> None:
        """
        Publish an event to all subscribers.
        
        Args:
            event: The event to publish
        """
        await self._event_queue.put(event)
        
    def subscribe(
        self, 
        event_type: Type[T], 
        handler: Callable[[T], Any]
    ) -> Callable[[], None]:
        """
        Subscribe to a specific event type.
        
        Args:
            event_type: The type of event to subscribe to
            handler: Callback function for the event
            
        Returns:
            Unsubscribe function
        """
        self._handlers[event_type].append(handler)
        
        def unsubscribe():
            if handler in self._handlers[event_type]:
                self._handlers[event_type].remove(handler)
                
        return unsubscribe
        
    def subscribe_all(self, handler: Callable[[Event], Any]) -> Callable[[], None]:
        """
        Subscribe to all events (global subscriber).
        
        Args:
            handler: Callback for all events
            
        Returns:
            Unsubscribe function
        """
        self._global_handlers.append(handler)
        
        def unsubscribe():
            if handler in self._global_handlers:
                self._global_handlers.remove(handler)
                
        return unsubscribe
        
    async def _dispatch_loop(self):
        """Dispatch events to subscribers."""
        while self._running:
            try:
                event = await asyncio.wait_for(
                    self._event_queue.get(), 
                    timeout=1.0
                )
                await self._dispatch_event(event)
            except asyncio.TimeoutError:
                continue
            except Exception as e:
                logger.error(f"Event dispatch error: {e}")
                
    async def _dispatch_event(self, event: Event):
        """Dispatch a single event to all handlers."""
        event_type = type(event)
        
        # Get handlers for this event type and parent types
        handlers = []
        
        # Add specific handlers
        for key in self._handlers:
            if isinstance(event, key):
                handlers.extend(self._handlers[key])
                
        # Add global handlers
        handlers.extend(self._global_handlers)
        
        # Invoke handlers
        for handler in handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(event)
                else:
                    handler(event)
            except Exception as e:
                logger.error(f"Event handler error for {event_type.__name__}: {e}")


class EventEmitter:
    """Mixin class for components that emit events."""
    
    def __init__(self):
        self._event_bus: Optional[EventBus] = None
        
    def set_event_bus(self, event_bus: EventBus):
        """Set the event bus to use for emitting events."""
        self._event_bus = event_bus
        
    async def emit(self, event: Event) -> None:
        """Emit an event if event bus is available."""
        if self._event_bus:
            await self._event_bus.publish(event)
        else:
            logger.warning(f"No event bus configured, dropping event: {type(event).__name__}")


# Global event bus instance
_global_event_bus: Optional[EventBus] = None


def get_event_bus() -> EventBus:
    """Get the global event bus instance."""
    global _global_event_bus
    if _global_event_bus is None:
        _global_event_bus = EventBus()
    return _global_event_bus


def set_event_bus(event_bus: EventBus):
    """Set the global event bus instance."""
    global _global_event_bus
    _global_event_bus = event_bus
