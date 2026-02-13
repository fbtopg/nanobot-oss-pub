"""
Session management with per-session serialization locks.
Ensures that operations on a single session are serialized while allowing
concurrent operations across different sessions.
"""

import logging
import asyncio
from typing import Optional, Any, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from collections import defaultdict
import weakref

logger = logging.getLogger(__name__)


@dataclass
class Session:
    """Represents an active session."""
    key: str
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_activity: datetime = field(default_factory=datetime.utcnow)
    metadata: dict = field(default_factory=dict)
    channel: Optional[str] = None
    user_id: Optional[str] = None
    
    def touch(self):
        """Update last activity timestamp."""
        self.last_activity = datetime.utcnow()


class SessionLock:
    """Lock for a specific session to ensure serialization."""
    
    def __init__(self, session_key: str):
        self._key = session_key
        self._lock = asyncio.Lock()
        self._queue_count = 0
        
    @property
    def key(self) -> str:
        return self._key
        
    @property
    def is_locked(self) -> bool:
        return self._lock.locked()
        
    @property
    def queue_size(self) -> int:
        return self._queue_count
        
    async def __aenter__(self):
        self._queue_count += 1
        await self._lock.acquire()
        self._queue_count -= 1
        return self
        
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self._lock.release()


class SessionManager:
    """
    Manages sessions with per-session serialization locks.
    Each session has its own lock to ensure sequential processing while
    allowing concurrent processing across different sessions.
    """
    
    def __init__(
        self,
        idle_timeout: timedelta = timedelta(minutes=30),
        cleanup_interval: float = 60.0,
        max_sessions: int = 10000
    ):
        self._sessions: dict[str, Session] = {}
        self._session_locks: dict[str, SessionLock] = {}
        self._locks_lock = asyncio.Lock()  # Lock for managing the locks dict
        self._idle_timeout = idle_timeout
        self._cleanup_interval = cleanup_interval
        self._max_sessions = max_sessions
        self._cleanup_task: Optional[asyncio.Task] = None
        self._running = False
        
    async def start(self):
        """Start the session manager with cleanup task."""
        try:
            self._running = True
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())
            logger.info("SessionManager started")
        except Exception as e:
            logger.warning(f"Failed to start SessionManager: {e}")
            self._running = False
            
    async def stop(self):
        """Stop the session manager."""
        self._running = False
        
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
        
        # Clear all sessions
        async with self._locks_lock:
            self._sessions.clear()
            self._session_locks.clear()
            
        logger.info("SessionManager stopped")
        
    async def create_session(
        self, 
        session_key: str,
        channel: Optional[str] = None,
        user_id: Optional[str] = None,
        metadata: Optional[dict] = None
    ) -> Session:
        """
        Create a new session with its own serialization lock.
        
        Args:
            session_key: Unique session identifier
            channel: Channel name (e.g., 'telegram')
            user_id: User identifier from the channel
            metadata: Additional session metadata
            
        Returns:
            The created Session
        """
        if len(self._sessions) >= self._max_sessions:
            raise RuntimeError(f"Maximum sessions reached: {self._max_sessions}")
            
        async with self._locks_lock:
            if session_key not in self._session_locks:
                self._session_locks[session_key] = SessionLock(session_key)
                
        session = Session(
            key=session_key,
            channel=channel,
            user_id=user_id,
            metadata=metadata or {}
        )
        
        self._sessions[session_key] = session
        logger.debug(f"Created session: {session_key}")
        
        return session
        
    def get_session(self, session_key: str) -> Optional[Session]:
        """Get a session by key."""
        session = self._sessions.get(session_key)
        if session:
            session.touch()
        return session
        
    def has_session(self, session_key: str) -> bool:
        """Check if a session exists."""
        return session_key in self._sessions
        
    async def get_session_lock(self, session_key: str) -> SessionLock:
        """
        Get or create the serialization lock for a session.
        
        Args:
            session_key: The session key
            
        Returns:
            SessionLock for the session
        """
        async with self._locks_lock:
            if session_key not in self._session_locks:
                self._session_locks[session_key] = SessionLock(session_key)
            return self._session_locks[session_key]
            
    async def with_session(
        self,
        session_key: str,
        operation: Callable[[Session], Any]
    ) -> Any:
        """
        Execute an operation with exclusive access to a session.
        
        Args:
            session_key: The session to lock
            operation: Async function to execute with session locked
            
        Returns:
            Result of the operation
        """
        lock = await self.get_session_lock(session_key)
        session = self.get_session(session_key)
        
        if not session:
            raise KeyError(f"Session not found: {session_key}")
            
        async with lock:
            if asyncio.iscoroutinefunction(operation):
                return await operation(session)
            else:
                return operation(session)
                
    def end_session(self, session_key: str) -> bool:
        """
        End a session and release its resources.
        
        Args:
            session_key: The session to end
            
        Returns:
            True if session was found and removed
        """
        if session_key in self._sessions:
            del self._sessions[session_key]
            # Keep the lock in case there are pending operations
            logger.debug(f"Ended session: {session_key}")
            return True
        return False
        
    async def _cleanup_loop(self):
        """Periodically clean up idle sessions."""
        while self._running:
            try:
                await asyncio.sleep(self._cleanup_interval)
                await self._cleanup_idle_sessions()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Session cleanup error: {e}")
                
    async def _cleanup_idle_sessions(self):
        """Remove sessions that have been idle too long."""
        now = datetime.utcnow()
        to_remove = []
        
        for key, session in self._sessions.items():
            if now - session.last_activity > self._idle_timeout:
                to_remove.append(key)
                
        for key in to_remove:
            self.end_session(key)
            
        if to_remove:
            logger.info(f"Cleaned up {len(to_remove)} idle sessions")
            
    def get_stats(self) -> dict:
        """Get session manager statistics."""
        return {
            'active_sessions': len(self._sessions),
            'active_locks': len(self._session_locks),
            'max_sessions': self._max_sessions,
            'running': self._running
        }
