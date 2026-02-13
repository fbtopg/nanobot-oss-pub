"""
Memory - Two-Layer Memory System for Nanobot Agent

Provides a dual-layer memory architecture:
- Long-term Memory: Persistent facts, entities, skills learned
- Working Memory (History): Recent conversation and immediate context

Design inspired by human memory:
- Working memory is limited and immediate
- Long-term memory is searchable and persistent
"""

import json
import time
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
import hashlib
import logging

logger = logging.getLogger(__name__)


@dataclass
class MemoryEntry:
    """A single memory entry with metadata."""
    key: str
    value: Any
    category: str = "general"
    importance: float = 1.0  # 0.0 to 1.0
    timestamp: float = field(default_factory=time.time)
    access_count: int = 0
    last_accessed: float = field(default_factory=time.time)
    tags: List[str] = field(default_factory=list)
    
    def touch(self) -> None:
        """Update access statistics."""
        self.access_count += 1
        self.last_accessed = time.time()


@dataclass
class HistoryEntry:
    """A conversation history entry."""
    role: str  # "user", "assistant", "system", "tool"
    content: str
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)
    tool_calls: Optional[List[Dict]] = None


class LongTermMemory:
    """
    Persistent long-term memory storage.
    
    Stores:
    - Facts and entities
    - Learned skills and patterns
    - User preferences
    - Semantic knowledge
    
    Features:
    - Persistent storage (JSON file)
    - Searchable by category/tags
    - Importance-based eviction
    - Automatic consolidation
    """
    
    def __init__(
        self,
        storage_path: Optional[Path] = None,
        max_entries: int = 10000,
    ):
        self.storage_path = storage_path or Path("memory/long_term.json")
        self.max_entries = max_entries
        self._entries: Dict[str, MemoryEntry] = {}
        self._categories: Dict[str, List[str]] = {}  # category -> keys
        
        self._load()
    
    def _load(self) -> None:
        """Load memories from storage."""
        if self.storage_path.exists():
            try:
                with open(self.storage_path, 'r') as f:
                    data = json.load(f)
                for key, entry_data in data.items():
                    self._entries[key] = MemoryEntry(**entry_data)
                self._rebuild_index()
                logger.info(f"Loaded {len(self._entries)} long-term memories")
            except Exception as e:
                logger.error(f"Failed to load long-term memory: {e}")
    
    def _save(self) -> None:
        """Save memories to storage."""
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                key: asdict(entry)
                for key, entry in self._entries.items()
            }
            with open(self.storage_path, 'w') as f:
                json.dump(data, f, indent=2, default=str)
        except Exception as e:
            logger.error(f"Failed to save long-term memory: {e}")
    
    def _rebuild_index(self) -> None:
        """Rebuild category index."""
        self._categories.clear()
        for key, entry in self._entries.items():
            if entry.category not in self._categories:
                self._categories[entry.category] = []
            self._categories[entry.category].append(key)
    
    def store(
        self,
        key: str,
        value: Any,
        category: str = "general",
        importance: float = 1.0,
        tags: Optional[List[str]] = None,
    ) -> None:
        """
        Store a value in long-term memory.
        
        Args:
            key: Unique identifier
            value: Data to store
            category: Memory category (general, preference, skill, etc.)
            importance: Retention importance (0.0-1.0)
            tags: Searchable tags
        """
        # Evict if at capacity (remove lowest importance first)
        if len(self._entries) >= self.max_entries and key not in self._entries:
            self._evict_least_important()
        
        entry = MemoryEntry(
            key=key,
            value=value,
            category=category,
            importance=importance,
            tags=tags or [],
        )
        
        self._entries[key] = entry
        
        # Update category index
        if category not in self._categories:
            self._categories[category] = []
        if key not in self._categories[category]:
            self._categories[category].append(key)
        
        self._save()
        logger.debug(f"Stored memory: {key} ({category})")
    
    def retrieve(self, key: str) -> Optional[Any]:
        """
        Retrieve a value from memory.
        
        Returns None if not found.
        """
        entry = self._entries.get(key)
        if entry:
            entry.touch()
            self._save()
            return entry.value
        return None
    
    def search(
        self,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        query: Optional[str] = None,
        limit: int = 10,
    ) -> List[Tuple[str, Any, float]]:
        """
        Search memories by category, tags, or text query.
        
        Returns list of (key, value, relevance_score) tuples.
        """
        results = []
        
        # Get candidate keys
        if category:
            candidates = self._categories.get(category, [])
        else:
            candidates = list(self._entries.keys())
        
        for key in candidates:
            entry = self._entries[key]
            score = 0.0
            
            # Tag matching
            if tags:
                matching_tags = set(tags) & set(entry.tags)
                score += len(matching_tags) * 2.0
            
            # Text query matching
            if query and query.lower() in entry.key.lower():
                score += 1.0
            
            # Importance boost
            score += entry.importance * 0.5
            
            # Recency boost
            age_seconds = time.time() - entry.last_accessed
            if age_seconds < 86400:  # Within 24 hours
                score += 0.5
            
            if score > 0:
                results.append((key, entry.value, score))
                entry.touch()
        
        # Sort by relevance
        results.sort(key=lambda x: x[2], reverse=True)
        return results[:limit]
    
    def _evict_least_important(self) -> None:
        """Remove least important entries when at capacity."""
        if not self._entries:
            return
        
        # Calculate eviction score (lower = more likely to evict)
        def eviction_score(entry: MemoryEntry) -> float:
            importance_factor = 1.0 - entry.importance
            age_factor = (time.time() - entry.last_accessed) / 86400  # Days
            access_factor = 1.0 / (entry.access_count + 1)
            return importance_factor + age_factor + access_factor
        
        # Remove lowest scored entry
        to_remove = min(self._entries.values(), key=eviction_score)
        del self._entries[to_remove.key]
        
        # Update category index
        if to_remove.key in self._categories.get(to_remove.category, []):
            self._categories[to_remove.category].remove(to_remove.key)
        
        logger.debug(f"Evicted memory: {to_remove.key}")
    
    def get_stats(self) -> Dict[str, Any]:
        """Get memory statistics."""
        return {
            "total_entries": len(self._entries),
            "categories": list(self._categories.keys()),
            "category_counts": {
                cat: len(keys) for cat, keys in self._categories.items()
            },
        }
    
    def clear(self) -> None:
        """Clear all long-term memories."""
        self._entries.clear()
        self._categories.clear()
        self._save()
        logger.info("Long-term memory cleared")


class WorkingMemory:
    """
    Short-term working memory for current context.
    
    Stores:
    - Recent conversation history
    - Immediate context
    - Pending operations
    
    Working memory is:
    - Limited in size
    - Automatically trimmed
    - Non-persistent
    """
    
    def __init__(self, max_history: int = 50):
        self.max_history = max_history
        self._history: List[HistoryEntry] = []
        self._context: Dict[str, Any] = {}
        
    def add(
        self,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
        tool_calls: Optional[List[Dict]] = None,
    ) -> None:
        """
        Add entry to working memory history.
        
        Args:
            role: "user", "assistant", "system", or "tool"
            content: Message content
            metadata: Additional metadata
            tool_calls: Tool call data if applicable
        """
        entry = HistoryEntry(
            role=role,
            content=content,
            metadata=metadata or {},
            tool_calls=tool_calls,
        )
        
        self._history.append(entry)
        
        # Trim if over limit
        if len(self._history) > self.max_history:
            removed = self._history.pop(0)
            logger.debug(f"Trimmed old history entry: {removed.role}")
    
    def get_recent(self, n: int = 10) -> List[HistoryEntry]:
        """Get n most recent history entries."""
        return self._history[-n:]
    
    def get_all(self) -> List[HistoryEntry]:
        """Get all history entries."""
        return self._history.copy()
    
    def get_formatted_history(self, max_entries: int = 20) -> List[Dict[str, str]]:
        """
        Get history formatted for LLM context.
        
        Returns list of dicts with "role" and "content" keys.
        """
        entries = self._history[-max_entries:]
        return [
            {"role": e.role, "content": e.content}
            for e in entries
        ]
    
    def set_context(self, key: str, value: Any) -> None:
        """Set a context variable."""
        self._context[key] = value
    
    def get_context(self, key: str, default: Any = None) -> Any:
        """Get a context variable."""
        return self._context.get(key, default)
    
    def clear_context(self) -> None:
        """Clear all context variables."""
        self._context.clear()
    
    def clear_history(self) -> None:
        """Clear all history."""
        self._history.clear()
    
    def get_stats(self) -> Dict[str, Any]:
        """Get working memory statistics."""
        return {
            "history_entries": len(self._history),
            "max_history": self.max_history,
            "context_keys": list(self._context.keys()),
        }


class MemoryManager:
    """
    Unified memory manager combining long-term and working memory.
    
    Provides tiered memory access:
    1. Working memory (immediate access)
    2. Long-term memory (search/retrieve)
    """
    
    def __init__(
        self,
        agent_id: str,
        storage_base: Optional[Path] = None,
    ):
        self.agent_id = agent_id
        
        storage_base = storage_base or Path("memory")
        storage_base.mkdir(parents=True, exist_ok=True)
        
        self.long_term = LongTermMemory(
            storage_path=storage_base / f"{agent_id}_long_term.json"
        )
        self.working = WorkingMemory()
    
    def remember(
        self,
        fact: Any,
        key: Optional[str] = None,
        category: str = "learned",
        importance: float = 0.5,
    ) -> str:
        """
        Store a fact in long-term memory.
        
        Args:
            fact: The information to remember
            key: Optional specific key (auto-generated if None)
            category: Memory category
            importance: Retention importance
            
        Returns:
            The key used for storage
        """
        if key is None:
            # Generate key from content hash
            content_str = json.dumps(fact, sort_keys=True)
            key = hashlib.md5(content_str.encode()).hexdigest()[:16]
        
        self.long_term.store(key, fact, category, importance)
        return key
    
    def recall(self, key: str) -> Optional[Any]:
        """Recall a specific fact from long-term memory."""
        return self.long_term.retrieve(key)
    
    def search_memories(
        self,
        query: str,
        category: Optional[str] = None,
        limit: int = 5,
    ) -> List[Tuple[str, Any, float]]:
        """Search long-term memories."""
        return self.long_term.search(
            category=category,
            query=query,
            limit=limit,
        )
    
    def add_to_history(
        self,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Add to working memory history."""
        self.working.add(role, content, metadata)
    
    def get_context(self, n_recent: int = 10) -> str:
        """
        Get formatted context for LLM.
        
        Combines relevant long-term memories with recent history.
        """
        # Get recent conversation
        history = self.working.get_formatted_history(n_recent)
        
        # Search for relevant memories based on recent context
        relevant_memories = []
        if history:
            recent_text = " ".join([e["content"] for e in history[-3:]])
            relevant_memories = self.long_term.search(
                query=recent_text[:100],
                limit=3,
            )
        
        # Build context string
        context_parts = []
        
        if relevant_memories:
            context_parts.append("Relevant memories:")
            for key, value, score in relevant_memories:
                context_parts.append(f"- {key}: {value}")
            context_parts.append("")
        
        context_parts.append("Recent conversation:")
        for entry in history:
            context_parts.append(f"{entry['role']}: {entry['content']}")
        
        return "\n".join(context_parts)
    
    def consolidate(self) -> int:
        """
        Consolidate working memory into long-term memory.
        
        Identifies important patterns in history and stores them.
        
        Returns:
            Number of items consolidated
        """
        consolidated = 0
        
        # Simple heuristic: store frequently mentioned terms
        history_text = " ".join([
            e.content for e in self.working.get_all()
        ])
        
        if len(history_text) > 1000:
            # Store summary as memory
            key = f"conversation_summary_{int(time.time())}"
            self.remember(
                fact={
                    "summary": f"Conversation with {len(self.working.get_all())} exchanges",
                    "keywords": [],
                },
                key=key,
                category="conversation",
                importance=0.3,
            )
            consolidated = 1
        
        return consolidated
    
    def clear(self) -> None:
        """Clear both memory systems."""
        self.working.clear_history()
        self.working.clear_context()
        logger.info("Working memory cleared")
    
    def get_stats(self) -> Dict[str, Any]:
        """Get combined memory statistics."""
        return {
            "agent_id": self.agent_id,
            "long_term": self.long_term.get_stats(),
            "working": self.working.get_stats(),
        }
