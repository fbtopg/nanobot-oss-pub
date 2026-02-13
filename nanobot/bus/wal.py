"""
Write-Ahead Log (WAL) for durability guarantees.
Ensures sessions survive crashes by persisting state changes before applying them.
"""

import logging
import json
import os
import asyncio
import aiofiles
from pathlib import Path
from typing import Optional, Callable, Any
from dataclasses import dataclass, asdict, is_dataclass
from datetime import datetime
from enum import Enum
from collections import deque

logger = logging.getLogger(__name__)


class LogEntryType(Enum):
    """Types of WAL entries."""
    SESSION_STATE = "session_state"
    MESSAGE = "message"
    CHECKPOINT = "checkpoint"
    COMMAND = "command"


@dataclass
class LogEntry:
    """A single WAL entry."""
    type: LogEntryType
    session_key: Optional[str]
    data: dict
    timestamp: str = None
    sequence: int = 0
    
    def __post_init__(self):
        if self.timestamp is None:
            object.__setattr__(self, 'timestamp', datetime.utcnow().isoformat())


class WriteAheadLog:
    """
    Write-ahead log for durability.
    Persists state changes before applying them to ensure recoverability.
    """
    
    def __init__(
        self, 
        log_dir: Path,
        max_file_size: int = 1024 * 1024 * 100,  # 100MB
        flush_interval: float = 1.0
    ):
        self._log_dir = Path(log_dir)
        self._max_file_size = max_file_size
        self._flush_interval = flush_interval
        
        self._current_file: Optional[Path] = None
        self._sequence = 0
        self._buffer: deque[LogEntry] = deque()
        self._lock = asyncio.Lock()
        self._flush_task: Optional[asyncio.Task] = None
        self._running = False
        self._replay_handlers: dict[LogEntryType, Callable[[LogEntry], Any]] = {}
        
    async def start(self):
        """Start the WAL with periodic flushing."""
        try:
            self._log_dir.mkdir(parents=True, exist_ok=True)
            self._current_file = self._get_next_logfile()
            self._running = True
            self._flush_task = asyncio.create_task(self._flush_loop())
            logger.info(f"WAL started at {self._log_dir}")
        except Exception as e:
            logger.warning(f"Failed to start WAL: {e}")
            self._running = False
            
    async def stop(self):
        """Stop the WAL, flushing any pending entries."""
        self._running = False
        
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass
                
        # Final flush
        await self._flush_buffer()
        logger.info("WAL stopped")
        
    async def append(
        self, 
        entry_type: LogEntryType,
        data: dict,
        session_key: Optional[str] = None
    ) -> LogEntry:
        """
        Append an entry to the WAL.
        
        Args:
            entry_type: Type of log entry
            data: Entry data
            session_key: Optional session identifier
            
        Returns:
            The created log entry
        """
        entry = LogEntry(
            type=entry_type,
            session_key=session_key,
            data=data,
            sequence=self._get_next_sequence()
        )
        
        async with self._lock:
            self._buffer.append(entry)
            
        return entry
        
    async def checkpoint(self, session_key: Optional[str] = None):
        """
        Create a checkpoint for the given session or globally.
        Allows truncation of old log entries.
        """
        await self.append(
            LogEntryType.CHECKPOINT,
            {"checkpoint": True},
            session_key
        )
        await self._flush_buffer()
        
        # TODO: Truncate old entries after checkpoint
        
    async def replay(
        self, 
        session_key: Optional[str] = None,
        since_sequence: int = 0
    ) -> list[LogEntry]:
        """
        Replay log entries.
        
        Args:
            session_key: If set, only replay entries for this session
            since_sequence: Replay entries with sequence >= this value
            
        Returns:
            List of replayed entries
        """
        entries = []
        
        try:
            # Get all log files sorted by name
            log_files = sorted(self._log_dir.glob("*.wal"))
            
            for log_file in log_files:
                async with aiofiles.open(log_file, 'r') as f:
                    async for line in f:
                        line = line.strip()
                        if not line:
                            continue
                            
                        try:
                            data = json.loads(line)
                            entry = LogEntry(
                                type=LogEntryType(data['type']),
                                session_key=data.get('session_key'),
                                data=data.get('data', {}),
                                timestamp=data.get('timestamp'),
                                sequence=data.get('sequence', 0)
                            )
                            
                            # Filter by session and sequence
                            if entry.sequence >= since_sequence:
                                if session_key is None or entry.session_key == session_key:
                                    entries.append(entry)
                                    
                                    # Invoke replay handler if registered
                                    if entry.type in self._replay_handlers:
                                        handler = self._replay_handlers[entry.type]
                                        if asyncio.iscoroutinefunction(handler):
                                            await handler(entry)
                                        else:
                                            handler(entry)
                        except (json.JSONDecodeError, KeyError) as e:
                            logger.warning(f"Invalid log entry in {log_file}: {e}")
                            
        except Exception as e:
            logger.error(f"Error replaying WAL: {e}")
            
        return entries
        
    def register_replay_handler(
        self, 
        entry_type: LogEntryType, 
        handler: Callable[[LogEntry], Any]
    ):
        """Register a handler for replaying specific entry types."""
        self._replay_handlers[entry_type] = handler
        
    def _get_next_sequence(self) -> int:
        """Get the next sequence number."""
        self._sequence += 1
        return self._sequence
        
    def _get_next_logfile(self) -> Path:
        """Get the next log file path."""
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        return self._log_dir / f"wal_{timestamp}_{self._sequence:010d}.wal"
        
    async def _flush_loop(self):
        """Periodic flush loop."""
        while self._running:
            try:
                await asyncio.sleep(self._flush_interval)
                await self._flush_buffer()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"WAL flush error: {e}")
                
    async def _flush_buffer(self):
        """Flush buffered entries to disk."""
        if not self._buffer:
            return
            
        entries_to_flush = []
        async with self._lock:
            while self._buffer:
                entries_to_flush.append(self._buffer.popleft())
                
        if not entries_to_flush:
            return
            
        try:
            # Rotate file if too large
            if self._current_file and self._current_file.exists():
                if self._current_file.stat().st_size > self._max_file_size:
                    self._current_file = self._get_next_logfile()
                    
            if not self._current_file:
                self._current_file = self._get_next_logfile()
                
            # Write entries
            lines = []
            for entry in entries_to_flush:
                entry_dict = {
                    'type': entry.type.value,
                    'session_key': entry.session_key,
                    'data': entry.data,
                    'timestamp': entry.timestamp,
                    'sequence': entry.sequence
                }
                lines.append(json.dumps(entry_dict, separators=(',', ':')) + '\n')
                
            async with aiofiles.open(self._current_file, 'a') as f:
                await f.writelines(lines)
                await f.flush()
                os.fsync(f.fileno())
                
            logger.debug(f"Flushed {len(entries_to_flush)} entries to WAL")
            
        except Exception as e:
            logger.error(f"Failed to flush WAL: {e}")
            # Put entries back in buffer for retry
            async with self._lock:
                for entry in reversed(entries_to_flush):
                    self._buffer.appendleft(entry)
                    
    async def truncate(self, before_sequence: int):
        """
        Truncate log entries before the given sequence number.
        Called after successful checkpoint.
        """
        try:
            log_files = sorted(self._log_dir.glob("*.wal"))
            for log_file in log_files:
                # Read and filter entries
                keep_entries = []
                async with aiofiles.open(log_file, 'r') as f:
                    async for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                            if data.get('sequence', 0) >= before_sequence:
                                keep_entries.append(line)
                        except json.JSONDecodeError:
                            continue
                            
                if not keep_entries:
                    # Delete empty log file
                    log_file.unlink()
                    logger.info(f"Truncated WAL file: {log_file}")
                else:
                    # Rewrite with filtered entries
                    temp_file = log_file.with_suffix('.tmp')
                    async with aiofiles.open(temp_file, 'w') as f:
                        for entry in keep_entries:
                            await f.write(entry + '\n')
                    temp_file.replace(log_file)
                    
        except Exception as e:
            logger.error(f"Failed to truncate WAL: {e}")
            
    def get_stats(self) -> dict:
        """Get WAL statistics."""
        return {
            'buffered_entries': len(self._buffer),
            'current_sequence': self._sequence,
            'current_file': str(self._current_file) if self._current_file else None,
            'running': self._running
        }
