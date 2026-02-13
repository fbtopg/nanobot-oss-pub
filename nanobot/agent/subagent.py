"""
Subagent - Worker Spawning and Management

Handles spawning worker agents for delegated tasks.

CRITICAL: Workers have restricted toolsets:
- ALLOWED: filesystem, exec, web (search, fetch)
- NOT ALLOWED: message, spawn, cron

Results are delivered back to parent agent.
"""

import asyncio
import uuid
import time
from typing import Dict, List, Optional, Any, Callable, Set
from dataclasses import dataclass, field
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class SubagentStatus(Enum):
    """Status of a subagent worker."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkerType(Enum):
    """Types of worker subagents."""
    FILESYSTEM = "filesystem"  # File operations
    EXEC = "exec"             # Command execution
    WEB = "web"               # Web search/fetch
    COMBINED = "combined"     # All allowed tools


# Tool restrictions for workers
# Workers CANNOT have: message, spawn, cron
ALLOWED_TOOLS = {
    WorkerType.FILESYSTEM: ["read_file", "write_file", "edit_file", "list_dir"],
    WorkerType.EXEC: ["exec"],
    WorkerType.WEB: ["web_search", "web_fetch"],
    WorkerType.COMBINED: [
        "read_file", "write_file", "edit_file", "list_dir",
        "exec", "web_search", "web_fetch"
    ],
}

FORBIDDEN_TOOLS = ["message", "spawn", "cron"]


@dataclass
class SubagentConfig:
    """Configuration for a subagent worker."""
    worker_type: WorkerType
    task_description: str
    timeout_seconds: float = 300.0
    max_retries: int = 2
    context_files: List[str] = field(default_factory=list)
    working_dir: Optional[str] = None


@dataclass
class SubagentResult:
    """Result from a subagent worker."""
    subagent_id: str
    status: SubagentStatus
    result: Any = None
    error: Optional[str] = None
    duration_seconds: float = 0.0
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    output_files: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None


@dataclass
class Subagent:
    """A running subagent worker."""
    subagent_id: str
    config: SubagentConfig
    status: SubagentStatus
    task: Optional[asyncio.Task] = None
    result: Optional[SubagentResult] = None
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    parent_callback: Optional[Callable[[SubagentResult], None]] = None


class SubagentManager:
    """
    Manages subagent workers for delegated tasks.
    
    Responsibilities:
    - Spawn workers with appropriate tool restrictions
    - Track running workers
    - Deliver results back to parent
    - Enforce timeout and resource limits
    """
    
    def __init__(self, parent_agent_id: str):
        self.parent_agent_id = parent_agent_id
        self._subagents: Dict[str, Subagent] = {}
        self._completed: List[SubagentResult] = []
        self._lock = asyncio.Lock()
        self._max_concurrent = 5
        
    async def spawn(
        self,
        config: SubagentConfig,
        result_callback: Optional[Callable[[SubagentResult], None]] = None,
    ) -> str:
        """
        Spawn a new subagent worker.
        
        Args:
            config: Subagent configuration
            result_callback: Optional callback for when worker completes
            
        Returns:
            Subagent ID
            
        Raises:
            RuntimeError: If max concurrent workers reached
        """
        subagent_id = f"worker_{uuid.uuid4().hex[:12]}"
        
        async with self._lock:
            running_count = sum(
                1 for s in self._subagents.values()
                if s.status in (SubagentStatus.PENDING, SubagentStatus.RUNNING)
            )
            if running_count >= self._max_concurrent:
                raise RuntimeError(
                    f"Max concurrent workers ({self._max_concurrent}) reached"
                )
            
            # Validate tools don't include forbidden ones
            allowed = ALLOWED_TOOLS.get(config.worker_type, [])
            for tool in FORBIDDEN_TOOLS:
                if tool in allowed:
                    raise ValueError(f"Worker cannot have forbidden tool: {tool}")
            
            # Create subagent
            subagent = Subagent(
                subagent_id=subagent_id,
                config=config,
                status=SubagentStatus.PENDING,
                parent_callback=result_callback,
            )
            self._subagents[subagent_id] = subagent
        
        logger.info(f"Spawned subagent {subagent_id} (type: {config.worker_type.value})")
        
        # Start execution
        task = asyncio.create_task(
            self._execute_subagent(subagent_id),
            name=f"subagent_{subagent_id}"
        )
        
        async with self._lock:
            self._subagents[subagent_id].task = task
        
        return subagent_id
    
    async def _execute_subagent(self, subagent_id: str) -> None:
        """
        Execute a subagent task with timeout and error handling.
        """
        subagent = self._subagents.get(subagent_id)
        if not subagent:
            logger.error(f"Subagent {subagent_id} not found")
            return
        
        start_time = time.time()
        subagent.started_at = start_time
        subagent.status = SubagentStatus.RUNNING
        
        # Build restricted toolset
        allowed_tools = ALLOWED_TOOLS.get(subagent.config.worker_type, [])
        
        try:
            # Create worker execution context
            # In production, this would initialize the actual worker
            result = await asyncio.wait_for(
                self._run_worker_task(subagent, allowed_tools),
                timeout=subagent.config.timeout_seconds
            )
            
            subagent.status = SubagentStatus.COMPLETED
            result.status = SubagentStatus.COMPLETED
            
        except asyncio.TimeoutError:
            logger.warning(f"Subagent {subagent_id} timed out")
            subagent.status = SubagentStatus.FAILED
            result = SubagentResult(
                subagent_id=subagent_id,
                status=SubagentStatus.FAILED,
                error=f"Timeout after {subagent.config.timeout_seconds}s",
                duration_seconds=time.time() - start_time,
            )
        except Exception as e:
            logger.error(f"Subagent {subagent_id} failed: {e}")
            subagent.status = SubagentStatus.FAILED
            result = SubagentResult(
                subagent_id=subagent_id,
                status=SubagentStatus.FAILED,
                error=str(e),
                duration_seconds=time.time() - start_time,
            )
        finally:
            result.completed_at = time.time()
            subagent.result = result
            
            async with self._lock:
                self._completed.append(result)
            
            # Deliver result to parent
            if subagent.parent_callback:
                try:
                    subagent.parent_callback(result)
                except Exception as e:
                    logger.error(f"Result callback error: {e}")
    
    async def _run_worker_task(
        self,
        subagent: Subagent,
        allowed_tools: List[str],
    ) -> SubagentResult:
        """
        Run the actual worker task with restricted tools.
        
        This is a placeholder - in production this would:
        1. Initialize Agent/AgentSession with restricted tools
        2. Execute the task_description
        3. Collect results
        """
        start_time = time.time()
        
        # Mock execution for demonstration
        # In production, this runs actual worker agent
        await asyncio.sleep(0.1)  # Simulate work
        
        # Track tool usage
        tool_calls = []
        output_files = []
        
        # Example of actual implementation:
        # worker = AgentSession(
        #     tools=allowed_tools,
        #     working_dir=subagent.config.working_dir,
        # )
        # result = await worker.execute(subagent.config.task_description)
        
        return SubagentResult(
            subagent_id=subagent.subagent_id,
            status=SubagentStatus.COMPLETED,
            result={
                "task": subagent.config.task_description,
                "tools_used": allowed_tools,
                "completion": "mock_result",
            },
            duration_seconds=time.time() - start_time,
            tool_calls=tool_calls,
            output_files=output_files,
        )
    
    async def cancel(self, subagent_id: str) -> bool:
        """
        Cancel a running subagent.
        
        Returns:
            True if cancelled, False if not found or already done
        """
        async with self._lock:
            subagent = self._subagents.get(subagent_id)
            if not subagent:
                return False
            
            if subagent.status in (SubagentStatus.COMPLETED, SubagentStatus.FAILED):
                return False
            
            if subagent.task and not subagent.task.done():
                subagent.task.cancel()
                subagent.status = SubagentStatus.CANCELLED
                
                # Create cancelled result
                subagent.result = SubagentResult(
                    subagent_id=subagent_id,
                    status=SubagentStatus.CANCELLED,
                    duration_seconds=time.time() - subagent.created_at,
                )
                
                logger.info(f"Cancelled subagent {subagent_id}")
                return True
            
        return False
    
    async def get_result(self, subagent_id: str) -> Optional[SubagentResult]:
        """
        Get result for a completed subagent.
        
        Waits if still running (respecting timeout).
        """
        async with self._lock:
            subagent = self._subagents.get(subagent_id)
            if not subagent:
                return None
            
        if subagent.status in (SubagentStatus.PENDING, SubagentStatus.RUNNING):
            if subagent.task:
                try:
                    await subagent.task
                except asyncio.CancelledError:
                    pass
        
        return subagent.result if subagent else None
    
    def get_active(self) -> List[str]:
        """Get list of currently active subagent IDs."""
        return [
            sid for sid, s in self._subagents.items()
            if s.status in (SubagentStatus.PENDING, SubagentStatus.RUNNING)
        ]
    
    def get_completed(self, limit: int = 10) -> List[SubagentResult]:
        """Get recent completed results."""
        return sorted(
            self._completed,
            key=lambda r: r.completed_at or 0,
            reverse=True
        )[:limit]
    
    def get_stats(self) -> Dict[str, Any]:
        """Get subagent statistics."""
        statuses = {s.status for s in self._subagents.values()}
        
        return {
            "total_spawned": len(self._subagents),
            "active": len(self.get_active()),
            "completed": sum(1 for s in self._subagents.values() if s.status == SubagentStatus.COMPLETED),
            "failed": sum(1 for s in self._subagents.values() if s.status == SubagentStatus.FAILED),
            "cancelled": sum(1 for s in self._subagents.values() if s.status == SubagentStatus.CANCELLED),
        }
    
    async def cleanup_old(self, max_age_seconds: float = 3600.0) -> int:
        """
        Remove old completed subagents from memory.
        
        Returns:
            Number removed
        """
        current_time = time.time()
        to_remove = []
        
        async with self._lock:
            for sid, subagent in self._subagents.items():
                if subagent.status in (SubagentStatus.COMPLETED, SubagentStatus.FAILED, SubagentStatus.CANCELLED):
                    if subagent.result and subagent.result.completed_at:
                        age = current_time - subagent.result.completed_at
                        if age > max_age_seconds:
                            to_remove.append(sid)
            
            for sid in to_remove:
                del self._subagents[sid]
        
        logger.debug(f"Cleaned up {len(to_remove)} old subagents")
        return len(to_remove)


class SubagentPool:
    """
    Pool of pre-warmed subagents for quick task execution.
    """
    
    def __init__(self, max_size: int = 3):
        self.max_size = max_size
        self._available: asyncio.Queue[Subagent] = asyncio.Queue()
        self._in_use: Set[str] = set()
        
    async def acquire(self, timeout: float = 10.0) -> Optional[Subagent]:
        """Acquire a subagent from the pool."""
        try:
            return await asyncio.wait_for(self._available.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None
    
    def release(self, subagent: Subagent) -> None:
        """Release a subagent back to the pool."""
        if subagent.subagent_id not in self._in_use:
            return
        self._in_use.discard(subagent.subagent_id)
        # Reset and return to pool
        self._available.put_nowait(subagent)
    
    async def warmup(self, worker_type: WorkerType = WorkerType.COMBINED) -> None:
        """Pre-warm the pool with ready workers."""
        for _ in range(self.max_size):
            # In production, this would create actual ready workers
            pass
