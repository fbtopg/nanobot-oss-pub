"""
Context - Agent Context Management

Manages the execution context for agents including:
- Current session state
- Tool access permissions
- Working directory
- Active skills
"""

import os
from typing import Dict, List, Optional, Any, Set
from dataclasses import dataclass, field
from contextvars import ContextVar
import logging

logger = logging.getLogger(__name__)

# Context variable for current agent context
_current_context: ContextVar[Optional["AgentContext"]] = ContextVar(
    "agent_context", default=None
)


@dataclass
class SessionState:
    """State for a single user session."""
    session_key: str
    user_id: Optional[str] = None
    conversation_history: List[Dict[str, Any]] = field(default_factory=list)
    working_files: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=lambda: __import__('time').time())
    last_activity: float = field(default_factory=lambda: __import__('time').time())
    
    def touch(self) -> None:
        """Update last activity timestamp."""
        import time
        self.last_activity = time.time()


@dataclass  
class ToolContext:
    """Context for tool execution."""
    allowed_tools: Set[str] = field(default_factory=set)
    forbidden_tools: Set[str] = field(default_factory=set)
    tool_configs: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    rate_limits: Dict[str, int] = field(default_factory=dict)
    
    def can_use(self, tool_name: str) -> bool:
        """Check if a tool can be used."""
        if tool_name in self.forbidden_tools:
            return False
        if self.allowed_tools and tool_name not in self.allowed_tools:
            return False
        return True


@dataclass
class AgentContext:
    """
    Execution context for an agent.
    
    Contains all state needed for agent execution including
    session info, tool permissions, and workspace settings.
    """
    agent_id: str
    agent_type: str = "default"
    session: Optional[SessionState] = None
    tool_context: ToolContext = field(default_factory=ToolContext)
    working_dir: str = field(default_factory=os.getcwd)
    max_steps: int = 100
    timeout_seconds: float = 300.0
    
    # Execution tracking
    current_step: int = 0
    tools_used: List[str] = field(default_factory=list)
    files_accessed: Set[str] = field(default_factory=set)
    
    # Environment
    env_vars: Dict[str, str] = field(default_factory=dict)
    
    def is_complete(self) -> bool:
        """Check if execution should stop."""
        return self.current_step >= self.max_steps
    
    def record_tool_use(self, tool_name: str) -> None:
        """Record tool usage."""
        self.tools_used.append(tool_name)
        self.current_step += 1
    
    def record_file_access(self, file_path: str) -> None:
        """Record file access."""
        abs_path = os.path.abspath(file_path)
        self.files_accessed.add(abs_path)
        if self.session:
            self.session.working_files.add(abs_path)
    
    def get_session_key(self) -> Optional[str]:
        """Get current session key if any."""
        return self.session.session_key if self.session else None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert context to dictionary."""
        return {
            "agent_id": self.agent_id,
            "agent_type": self.agent_type,
            "session_key": self.get_session_key(),
            "current_step": self.current_step,
            "max_steps": self.max_steps,
            "tools_used_count": len(self.tools_used),
            "files_accessed": list(self.files_accessed),
            "working_dir": self.working_dir,
        }


class ContextManager:
    """
    Manages agent contexts.
    
    Provides:
    - Context creation and cleanup
    - Context variable management
    - Session state persistence
    """
    
    def __init__(self):
        self._sessions: Dict[str, SessionState] = {}
        
    def create_context(
        self,
        agent_id: str,
        agent_type: str = "default",
        session_key: Optional[str] = None,
        allowed_tools: Optional[Set[str]] = None,
        working_dir: Optional[str] = None,
    ) -> AgentContext:
        """
        Create a new agent context.
        
        Args:
            agent_id: Unique agent identifier
            agent_type: Type of agent (default, worker, etc.)
            session_key: Optional session key for state persistence
            allowed_tools: Set of allowed tool names
            working_dir: Working directory for file operations
            
        Returns:
            New AgentContext instance
        """
        # Get or create session
        session = None
        if session_key:
            if session_key not in self._sessions:
                self._sessions[session_key] = SessionState(
                    session_key=session_key
                )
            session = self._sessions[session_key]
            session.touch()
        
        # Create tool context
        tool_context = ToolContext(
            allowed_tools=allowed_tools or set(),
        )
        
        # Create context
        context = AgentContext(
            agent_id=agent_id,
            agent_type=agent_type,
            session=session,
            tool_context=tool_context,
            working_dir=working_dir or os.getcwd(),
        )
        
        logger.debug(f"Created context for {agent_id}")
        return context
    
    def get_session(self, session_key: str) -> Optional[SessionState]:
        """Get existing session state."""
        session = self._sessions.get(session_key)
        if session:
            session.touch()
        return session
    
    def update_session(self, session_key: str, updates: Dict[str, Any]) -> bool:
        """Update session metadata."""
        session = self._sessions.get(session_key)
        if not session:
            return False
        
        session.metadata.update(updates)
        session.touch()
        return True
    
    def add_to_history(self, session_key: str, message: Dict[str, Any]) -> bool:
        """Add message to session conversation history."""
        session = self._sessions.get(session_key)
        if not session:
            return False
        
        session.conversation_history.append(message)
        session.touch()
        return True
    
    def cleanup_session(self, session_key: str) -> bool:
        """Remove session and its state."""
        if session_key in self._sessions:
            del self._sessions[session_key]
            logger.info(f"Cleaned up session {session_key}")
            return True
        return False
    
    def get_active_sessions(self) -> List[str]:
        """Get list of active session keys."""
        return list(self._sessions.keys())
    
    def clear_old_sessions(self, max_age_seconds: float = 3600) -> int:
        """Clear sessions inactive for too long."""
        import time
        current_time = time.time()
        to_remove = []
        
        for key, session in self._sessions.items():
            if current_time - session.last_activity > max_age_seconds:
                to_remove.append(key)
        
        for key in to_remove:
            self.cleanup_session(key)
        
        return len(to_remove)


# Context management functions
def get_current_context() -> Optional[AgentContext]:
    """Get the current agent context."""
    return _current_context.get()


def set_current_context(context: AgentContext) -> None:
    """Set the current agent context."""
    _current_context.set(context)


def clear_current_context() -> None:
    """Clear the current agent context."""
    _current_context.set(None)


# Singleton manager
_context_manager: Optional[ContextManager] = None


def get_context_manager() -> ContextManager:
    """Get the global context manager."""
    global _context_manager
    if _context_manager is None:
        _context_manager = ContextManager()
    return _context_manager
