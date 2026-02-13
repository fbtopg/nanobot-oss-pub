"""
Agent Loop - Core Event Loop for Nanobot Agent

This is THE MOST CRITICAL FILE in the agent system. It handles:
- Single run loop with proper session management
- Priority-based message processing (system > session > background)
- Spawn detection for dispatcher pattern
- Session lifecycle management

CRITICAL: This file MUST have EXACTLY ONE `async def run(self)` method.
"""

import asyncio
import time
from typing import Dict, Set, Optional, List, Any, Callable
from dataclasses import dataclass, field
from enum import IntEnum
import logging

logger = logging.getLogger(__name__)


class Priority(IntEnum):
    """Message priority levels - lower number = higher priority."""
    SYSTEM = 0      # Critical system events (stop, pause, etc.)
    SESSION = 10    # Active session messages
    BACKGROUND = 20 # Background tasks, cron jobs


@dataclass
class InboundMessage:
    """An incoming message to be processed by the agent."""
    msg_id: str
    priority: Priority
    session_key: Optional[str]
    content: Dict[str, Any]
    timestamp: float = field(default_factory=time.time)
    
    def __lt__(self, other):
        # For priority queue - lower number = higher priority
        return self.priority < other.priority


@dataclass
class AgentLoopState:
    """Current state of the agent loop."""
    is_running: bool = False
    should_stop: bool = False
    spawn_detected: bool = False
    last_activity: float = 0.0
    processed_count: int = 0


class AgentLoop:
    """
    Core event loop for the Nanobot agent.
    
    CRITICAL DESIGN:
    - EXACTLY ONE `run()` method that drives all processing
    - Uses asyncio.Queue for priority-based message handling
    - Session management with automatic cleanup
    - Spawn detection breaks loop for dispatcher pattern
    
    SESSION MANAGEMENT:
    - Sessions are tracked in _active_sessions
    - release_session() MUST be called in finally block
    - Prevents session locks from orphaned sessions
    
    PRIORITY ORDER:
    1. SYSTEM (0) - Control commands (stop, pause, reload)
    2. SESSION (10) - Active user sessions
    3. BACKGROUND (20) - Cron, maintenance, cleanup
    """
    
    def __init__(
        self,
        agent_id: str,
        message_handler: Optional[Callable[[InboundMessage], Any]] = None,
        spawn_detector: Optional[Callable[[InboundMessage], bool]] = None,
        max_session_idle: float = 3600.0,  # 1 hour
    ):
        self.agent_id = agent_id
        self.message_handler = message_handler
        self.spawn_detector = spawn_detector or self._default_spawn_detector
        self.max_session_idle = max_session_idle
        
        # Priority queue for messages (lower priority number = processed first)
        self._queue: asyncio.PriorityQueue[InboundMessage] = asyncio.PriorityQueue()
        
        # Session management - CRITICAL for preventing locks
        self._active_sessions: Set[str] = set()
        self._session_lock = asyncio.Lock()
        
        # State tracking
        self._state = AgentLoopState()
        self._session_last_seen: Dict[str, float] = {}
        
    def _default_spawn_detector(self, message: InboundMessage) -> bool:
        """Default spawn detection - checks for spawn/subagent requests."""
        content = message.content or {}
        msg_type = content.get("type", "").lower()
        
        # Detect spawn-related messages
        spawn_keywords = ["spawn", "subagent", "worker", "delegate"]
        return any(kw in msg_type for kw in spawn_keywords)
    
    async def consume_inbound(self, message_data: Dict[str, Any]) -> None:
        """
        Consume an inbound message from external sources (WebSocket, HTTP, etc.).
        
        This method adds messages to the priority queue and tracks session keys.
        CRITICAL: session_key is added to _active_sessions here.
        """
        try:
            # Parse priority
            priority_val = message_data.get("priority", 20)
            if isinstance(priority_val, str):
                priority = Priority[priority_val.upper()]
            else:
                priority = Priority(min(priority_val, 20))
            
            # Extract session key
            session_key = message_data.get("session_key")
            
            # Create message object
            message = InboundMessage(
                msg_id=message_data.get("id", f"msg_{time.time()}"),
                priority=priority,
                session_key=session_key,
                content=message_data.get("content", message_data),
            )
            
            # Track session if present
            if session_key:
                async with self._session_lock:
                    self._active_sessions.add(session_key)
                    self._session_last_seen[session_key] = time.time()
                    logger.debug(f"Added session {session_key} to active sessions")
            
            # Add to priority queue
            await self._queue.put(message)
            logger.debug(f"Queued message {message.msg_id} with priority {message.priority.name}")
            
        except Exception as e:
            logger.error(f"Failed to consume inbound message: {e}")
            raise
    
    async def release_session(self, session_key: Optional[str]) -> None:
        """
        Release a session from active tracking.
        
        CRITICAL: This MUST be called in a finally block in run()
        to prevent session locks. This is the ONLY way sessions are removed
        from _active_sessions.
        
        Args:
            session_key: The session to release, or None if no session
        """
        if not session_key:
            return
            
        try:
            async with self._session_lock:
                if session_key in self._active_sessions:
                    self._active_sessions.discard(session_key)
                    self._session_last_seen.pop(session_key, None)
                    logger.info(f"Released session {session_key}")
        except Exception as e:
            logger.error(f"Error releasing session {session_key}: {e}")
    
    async def _cleanup_stale_sessions(self) -> None:
        """Remove sessions that have been idle too long."""
        current_time = time.time()
        stale_sessions = []
        
        async with self._session_lock:
            for session_key, last_seen in list(self._session_last_seen.items()):
                if current_time - last_seen > self.max_session_idle:
                    stale_sessions.append(session_key)
            
            for session_key in stale_sessions:
                self._active_sessions.discard(session_key)
                self._session_last_seen.pop(session_key, None)
                logger.warning(f"Cleaned up stale session {session_key}")
    
    async def _process_single_message(self, message: InboundMessage) -> bool:
        """
        Process a single message and return whether to continue loop.
        
        Returns False if spawn detected (break loop for dispatcher pattern).
        
        CRITICAL: Always calls release_session in finally block.
        """
        session_key = message.session_key
        should_continue = True
        
        try:
            logger.info(f"Processing message {message.msg_id} (priority: {message.priority.name})")
            
            # Check for spawn - if detected, break loop (dispatcher pattern)
            if self.spawn_detector(message):
                logger.info("Spawn detected - breaking loop for dispatcher")
                self._state.spawn_detected = True
                should_continue = False
                return should_continue
            
            # Update session activity
            if session_key:
                async with self._session_lock:
                    self._session_last_seen[session_key] = time.time()
            
            # Process via handler if available
            if self.message_handler:
                try:
                    await self.message_handler(message)
                except Exception as e:
                    logger.error(f"Message handler error: {e}")
                    # Continue loop even on handler errors
            
            self._state.processed_count += 1
            self._state.last_activity = time.time()
            
        except asyncio.CancelledError:
            logger.info("Message processing cancelled")
            raise
        except Exception as e:
            logger.error(f"Error processing message {message.msg_id}: {e}")
        finally:
            # CRITICAL: Always release session in finally block
            await self.release_session(session_key)
        
        return should_continue
    
    async def run(self) -> None:
        """
        THE MAIN AND ONLY run() METHOD - Drives all agent processing.
        
        CRITICAL REQUIREMENTS:
        1. EXACTLY ONE run() method in this file
        2. Uses finally block for release_session() to prevent session locks
        3. Priority order: system(0) > session(10) > background(20)
        4. Spawn detection breaks loop immediately for dispatcher pattern
        5. Handles session_key lifecycle properly
        
        This method runs until:
        - should_stop is set
        - Spawn is detected (dispatcher takes over)
        - Critical error occurs
        """
        logger.info(f"Starting agent loop for {self.agent_id}")
        self._state.is_running = True
        self._state.should_stop = False
        self._state.spawn_detected = False
        
        try:
            while not self._state.should_stop:
                # Periodic cleanup of stale sessions
                if self._state.processed_count % 100 == 0:
                    await self._cleanup_stale_sessions()
                
                try:
                    # Wait for message with timeout (allows periodic checks)
                    message = await asyncio.wait_for(
                        self._queue.get(), 
                        timeout=1.0
                    )
                    
                    # Process the message
                    should_continue = await self._process_single_message(message)
                    
                    # Mark task done in queue
                    self._queue.task_done()
                    
                    # If spawn detected, break loop (dispatcher pattern)
                    if not should_continue:
                        logger.info("Spawn detected - yielding to dispatcher")
                        break
                    
                except asyncio.TimeoutError:
                    # No messages, continue loop (allows periodic tasks)
                    continue
                except Exception as e:
                    logger.error(f"Error in main loop: {e}")
                    # Small delay to prevent tight error loops
                    await asyncio.sleep(0.1)
                    
        except asyncio.CancelledError:
            logger.info("Agent loop cancelled")
        finally:
            # Cleanup
            self._state.is_running = False
            
            # Release all remaining sessions
            async with self._session_lock:
                remaining_sessions = list(self._active_sessions)
                for session_key in remaining_sessions:
                    await self.release_session(session_key)
            
            logger.info(f"Agent loop stopped. Processed: {self._state.processed_count}")
    
    def stop(self) -> None:
        """Signal the loop to stop gracefully."""
        self._state.should_stop = True
        logger.info("Stop signal received")
    
    @property
    def is_running(self) -> bool:
        """Check if the loop is currently running."""
        return self._state.is_running
    
    @property
    def active_sessions(self) -> Set[str]:
        """Get currently active sessions."""
        return self._active_sessions.copy()
    
    def get_stats(self) -> Dict[str, Any]:
        """Get loop statistics."""
        return {
            "agent_id": self.agent_id,
            "is_running": self._state.is_running,
            "should_stop": self._state.should_stop,
            "spawn_detected": self._state.spawn_detected,
            "processed_count": self._state.processed_count,
            "active_sessions": len(self._active_sessions),
            "last_activity": self._state.last_activity,
        }
