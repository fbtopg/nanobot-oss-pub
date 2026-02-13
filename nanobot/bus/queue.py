"""
MessageBus with priority queue and session management.
Priority: system(0) > session(10) > background(20)
"""

import logging
import asyncio
from typing import Optional, Callable, Any
from enum import IntEnum
from dataclasses import dataclass, field
from collections import deque

logger = logging.getLogger(__name__)


class Priority(IntEnum):
    """Message priority levels."""
    SYSTEM = 0
    SESSION = 10
    BACKGROUND = 20


@dataclass
class Message:
    """A message in the bus."""
    priority: Priority
    payload: Any
    session_key: Optional[str] = None
    timestamp: float = field(default_factory=lambda: asyncio.get_event_loop().time())


class MessageBus:
    """
    Priority message bus with async queue operations.
    Manages active sessions and dispatches messages by priority.
    """
    
    def __init__(self, maxsize: int = 10000):
        self._queues = {
            Priority.SYSTEM: asyncio.Queue(maxsize=maxsize),
            Priority.SESSION: asyncio.Queue(maxsize=maxsize),
            Priority.BACKGROUND: asyncio.Queue(maxsize=maxsize),
        }
        self._active_sessions: set[str] = set()
        self._lock = asyncio.Lock()
        self._handlers: dict[Priority, list[Callable[[Message], Any]]] = {
            Priority.SYSTEM: [],
            Priority.SESSION: [],
            Priority.BACKGROUND: [],
        }
        self._running = False
        self._dispatch_task: Optional[asyncio.Task] = None
        
    async def start(self):
        """Start the message dispatch loop."""
        self._running = True
        self._dispatch_task = asyncio.create_task(self._dispatch_loop())
        logger.info("MessageBus started")
        
    async def stop(self):
        """Stop the message dispatch loop."""
        self._running = False
        if self._dispatch_task:
            self._dispatch_task.cancel()
            try:
                await self._dispatch_task
            except asyncio.CancelledError:
                pass
        logger.info("MessageBus stopped")
        
    async def publish(
        self, 
        payload: Any, 
        priority: Priority = Priority.SESSION,
        session_key: Optional[str] = None
    ) -> None:
        """
        Publish a message to the bus.
        
        Args:
            payload: The message payload
            priority: Message priority (default: SESSION)
            session_key: Optional session identifier
        """
        message = Message(
            priority=priority,
            payload=payload,
            session_key=session_key
        )
        await self._queues[priority].put(message)
        
    async def consume_inbound(self) -> Message:
        """
        Consume the next inbound message from the bus.
        Adds session_key to _active_sessions before returning.
        
        Returns:
            The next message from the highest priority non-empty queue
        """
        while self._running:
            # Check queues in priority order
            for priority in Priority:
                if not self._queues[priority].empty():
                    try:
                        message = self._queues[priority].get_nowait()
                        # Add session to active sessions
                        if message.session_key:
                            async with self._lock:
                                self._active_sessions.add(message.session_key)
                        return message
                    except asyncio.QueueEmpty:
                        continue
            # Small sleep to prevent busy-waiting
            await asyncio.sleep(0.001)
            
        raise RuntimeError("MessageBus is not running")
        
    def release_session(self, session_key: str) -> None:
        """
        Release a session, removing it from _active_sessions.
        
        Args:
            session_key: The session key to release
        """
        if session_key in self._active_sessions:
            self._active_sessions.discard(session_key)
            logger.debug(f"Released session: {session_key}")
            
    def register_handler(
        self, 
        priority: Priority, 
        handler: Callable[[Message], Any]
    ) -> None:
        """Register a handler for a specific priority level."""
        self._handlers[priority].append(handler)
        
    def unregister_handler(
        self, 
        priority: Priority, 
        handler: Callable[[Message], Any]
    ) -> None:
        """Unregister a handler."""
        if handler in self._handlers[priority]:
            self._handlers[priority].remove(handler)
            
    async def _dispatch_loop(self):
        """Main dispatch loop - processes messages by priority."""
        while self._running:
            try:
                message = await self.consume_inbound()
                await self._process_message(message)
            except Exception as e:
                logger.error(f"Error dispatching message: {e}")
                
    async def _process_message(self, message: Message):
        """Process a single message through registered handlers."""
        handlers = self._handlers[message.priority]
        for handler in handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(message)
                else:
                    handler(message)
            except Exception as e:
                logger.error(f"Handler error: {e}")
                
    def is_session_active(self, session_key: str) -> bool:
        """Check if a session is currently active."""
        return session_key in self._active_sessions
        
    @property
    def active_sessions(self) -> set[str]:
        """Get the set of currently active session keys."""
        return self._active_sessions.copy()
        
    def get_queue_size(self, priority: Optional[Priority] = None) -> int:
        """Get the size of a specific queue or all queues."""
        if priority:
            return self._queues[priority].qsize()
        return sum(q.qsize() for q in self._queues.values())
