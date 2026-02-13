"""Shared Working Memory for multi-agent collaboration.

Step 8: CRDT-based implementation.
- LWW-Register (Last-Writer-Wins) for individual key-value entries
- OR-Set (Observed-Remove Set) semantics for the entry collection
- Proper merge() for multi-agent concurrent writes
- No mutex needed for reads (eventual consistency)
- Write lock only for local mutations
- Conflict detection still yields to human when wired
"""

import json
import time
import uuid
import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable
from loguru import logger


class EntryType(str, Enum):
    SCRATCHPAD = "scratchpad"
    HYPOTHESIS = "hypothesis"
    PARTIAL_WORK = "partial_work"
    RESULT = "result"
    CONFLICT = "conflict"
    NOTE = "note"
    PROGRESS = "progress"


@dataclass
class LWWEntry:
    """Last-Writer-Wins Register entry.

    The entry with the highest (timestamp, tie_breaker) wins on merge.
    tie_breaker is a random UUID fragment to break ties deterministically.
    """
    key: str
    value: Any
    entry_type: str
    author: str
    timestamp: float = field(default_factory=time.time)
    tie_breaker: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    version: int = 1
    tombstone: bool = False   # True = deleted (OR-Set remove)

    @property
    def sort_key(self) -> tuple[float, str]:
        """Deterministic ordering for LWW resolution."""
        return (self.timestamp, self.tie_breaker)

    def wins_over(self, other: "LWWEntry") -> bool:
        """True if this entry should win in a LWW merge."""
        return self.sort_key > other.sort_key


# Backward compatibility alias
MemoryEntry = LWWEntry


@dataclass
class Conflict:
    key: str
    entries: list[LWWEntry]
    resolved: bool = False
    resolution: str = ""
    detected_at: float = field(default_factory=time.time)


class SharedWorkingMemory:
    """CRDT-based shared working memory.

    Uses LWW-Register semantics: each key maps to the entry with the
    highest (timestamp, tie_breaker). Merges are commutative, associative,
    and idempotent — safe for concurrent multi-agent use.
    """

    def __init__(self, persist_path: Path | None = None, yield_manager: Any = None):
        self._entries: dict[str, LWWEntry] = {}
        self._history: list[LWWEntry] = []
        self._conflicts: list[Conflict] = []
        self._subscribers: dict[str, list[Callable[[str, LWWEntry], None]]] = {}
        self._lock = threading.Lock()
        self._persist_path = persist_path
        self._yield_manager = yield_manager
        self._save_counter = 0
        self._save_every = 5
        self._node_id = uuid.uuid4().hex[:8]  # Unique ID for this memory instance
        if persist_path:
            self._load()

    def set_yield_manager(self, ym: Any):
        self._yield_manager = ym

    def write(
        self,
        key: str,
        value: Any,
        entry_type: str = "note",
        author: str = "unknown",
    ):
        """Write a value using LWW-Register semantics."""
        with self._lock:
            new_entry = LWWEntry(
                key=key,
                value=value,
                entry_type=entry_type,
                author=author,
                timestamp=time.time(),
                tie_breaker=uuid.uuid4().hex[:8],
            )

            existing = self._entries.get(key)
            if existing:
                new_entry.version = existing.version + 1
                # Detect semantic conflict (different author overwriting)
                if existing.author != author and not existing.tombstone:
                    conflict = Conflict(key=key, entries=[existing])
                    self._conflicts.append(conflict)
                    self._escalate_conflict(conflict, author, value)

            # LWW: new entry always wins (it has the latest timestamp)
            self._entries[key] = new_entry
            self._history.append(new_entry)
            self._notify(key, new_entry)

            self._save_counter += 1
            if self._save_counter >= self._save_every:
                self._save()
                self._save_counter = 0

    def delete(self, key: str, author: str = "unknown"):
        """Tombstone-based delete (OR-Set remove)."""
        with self._lock:
            existing = self._entries.get(key)
            if not existing:
                return
            tombstone = LWWEntry(
                key=key,
                value=None,
                entry_type=existing.entry_type,
                author=author,
                timestamp=time.time(),
                tie_breaker=uuid.uuid4().hex[:8],
                version=existing.version + 1,
                tombstone=True,
            )
            self._entries[key] = tombstone
            self._history.append(tombstone)
            self._save_counter += 1
            if self._save_counter >= self._save_every:
                self._save()
                self._save_counter = 0

    def merge(self, remote_entries: dict[str, dict[str, Any]]):
        """Merge remote state using LWW semantics.

        This is the CRDT merge operation — commutative, associative, idempotent.
        For each key, the entry with the highest (timestamp, tie_breaker) wins.
        """
        with self._lock:
            merged_count = 0
            for key, remote_data in remote_entries.items():
                remote = LWWEntry(
                    key=key,
                    value=remote_data.get("value"),
                    entry_type=remote_data.get("type", "note"),
                    author=remote_data.get("author", "unknown"),
                    timestamp=remote_data.get("timestamp", 0),
                    tie_breaker=remote_data.get("tie_breaker", ""),
                    version=remote_data.get("version", 1),
                    tombstone=remote_data.get("tombstone", False),
                )
                local = self._entries.get(key)
                if local is None or remote.wins_over(local):
                    self._entries[key] = remote
                    merged_count += 1
                    self._notify(key, remote)

            if merged_count > 0:
                self._save()
                logger.debug(f"CRDT merge: {merged_count} entries updated")
            return merged_count

    def export_state(self) -> dict[str, dict[str, Any]]:
        """Export full state for replication/merge."""
        return {
            key: {
                "value": e.value,
                "type": e.entry_type,
                "author": e.author,
                "timestamp": e.timestamp,
                "tie_breaker": e.tie_breaker,
                "version": e.version,
                "tombstone": e.tombstone,
            }
            for key, e in self._entries.items()
        }

    def read(self, key: str) -> Any | None:
        entry = self._entries.get(key)
        if entry and not entry.tombstone:
            return entry.value
        return None

    def read_entry(self, key: str) -> LWWEntry | None:
        entry = self._entries.get(key)
        if entry and not entry.tombstone:
            return entry
        return None

    def search(
        self,
        prefix: str = "",
        entry_type: str = "",
        author: str = "",
        since: float | None = None,
    ) -> list[LWWEntry]:
        results = []
        for k, v in self._entries.items():
            if v.tombstone:
                continue
            if prefix and not k.startswith(prefix):
                continue
            if entry_type and v.entry_type != entry_type:
                continue
            if author and v.author != author:
                continue
            if since and v.timestamp < since:
                continue
            results.append(v)
        return sorted(results, key=lambda e: e.timestamp, reverse=True)

    def get_recent(self, n: int = 10) -> list[LWWEntry]:
        live = [e for e in self._history if not e.tombstone]
        return sorted(live[-n * 2:], key=lambda e: e.timestamp, reverse=True)[:n]

    def get_progress(self, task_prefix: str = "") -> list[LWWEntry]:
        return self.search(prefix=task_prefix, entry_type=EntryType.PROGRESS)

    def summary(self, max_entries: int = 20) -> str:
        live_count = sum(1 for e in self._entries.values() if not e.tombstone)
        if live_count == 0:
            return "Shared memory is empty."
        lines = [f"Shared memory: {live_count} entries (CRDT node: {self._node_id})"]
        recent = self.get_recent(max_entries)
        for entry in recent:
            val_str = str(entry.value)[:100]
            lines.append(
                f"  [{entry.entry_type}] {entry.key} = {val_str} "
                f"(by {entry.author}, v{entry.version})"
            )
        unresolved = [c for c in self._conflicts if not c.resolved]
        if unresolved:
            lines.append(f"  ⚠️ {len(unresolved)} unresolved conflicts")
        return "\n".join(lines)

    def get_conflicts(self, unresolved_only: bool = True) -> list[Conflict]:
        if unresolved_only:
            return [c for c in self._conflicts if not c.resolved]
        return list(self._conflicts)

    def resolve_conflict(self, index: int, resolution: str = "accepted"):
        if 0 <= index < len(self._conflicts):
            self._conflicts[index].resolved = True
            self._conflicts[index].resolution = resolution

    def subscribe(self, key_prefix: str, callback: Callable[[str, LWWEntry], None]):
        self._subscribers.setdefault(key_prefix, []).append(callback)

    def flush(self):
        with self._lock:
            self._save()
            self._save_counter = 0

    def compact(self):
        """Remove tombstoned entries older than 1 hour."""
        with self._lock:
            cutoff = time.time() - 3600
            to_remove = [
                k for k, e in self._entries.items()
                if e.tombstone and e.timestamp < cutoff
            ]
            for k in to_remove:
                del self._entries[k]
            if to_remove:
                self._save()
                logger.debug(f"CRDT compact: removed {len(to_remove)} tombstones")

    def _escalate_conflict(self, conflict: Conflict, new_author: str, new_value: Any):
        if not self._yield_manager:
            return
        try:
            from nanobot.agent.yield_protocol import YieldReason, NotificationPriority
            existing = conflict.entries[0]
            self._yield_manager.create_yield(
                reason=YieldReason.DECISION_REQUIRED,
                decision_needed=f"Memory conflict on key '{conflict.key}'",
                options=[
                    {
                        "option": f"Keep existing (by {existing.author})",
                        "tradeoff": f"Value: {str(existing.value)[:80]}",
                    },
                    {
                        "option": f"Accept new (by {new_author})",
                        "tradeoff": f"Value: {str(new_value)[:80]}",
                    },
                ],
                priority=NotificationPriority.P2_BATCH,
                recommendation=f"Accept new (by {new_author})",
            )
        except Exception:
            pass

    def _notify(self, key: str, entry: LWWEntry):
        for prefix, callbacks in self._subscribers.items():
            if key.startswith(prefix):
                for cb in callbacks:
                    try:
                        cb(key, entry)
                    except Exception:
                        pass

    def _save(self):
        if not self._persist_path:
            return
        try:
            data = {}
            for k, e in self._entries.items():
                data[k] = {
                    "value": e.value,
                    "type": e.entry_type,
                    "author": e.author,
                    "version": e.version,
                    "timestamp": e.timestamp,
                    "tie_breaker": e.tie_breaker,
                    "tombstone": e.tombstone,
                }
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._persist_path.with_suffix(".tmp")
            with open(tmp, "w") as f:
                json.dump(data, f, indent=2, default=str)
            tmp.replace(self._persist_path)
        except Exception as e:
            logger.error(f"Failed to save shared memory: {e}")

    def _load(self):
        if not self._persist_path or not self._persist_path.exists():
            return
        try:
            with open(self._persist_path) as f:
                data = json.load(f)
            for k, v in data.items():
                self._entries[k] = LWWEntry(
                    key=k,
                    value=v["value"],
                    entry_type=v.get("type", "note"),
                    author=v.get("author", "unknown"),
                    version=v.get("version", 1),
                    timestamp=v.get("timestamp", 0),
                    tie_breaker=v.get("tie_breaker", ""),
                    tombstone=v.get("tombstone", False),
                )
        except Exception as e:
            logger.error(f"Failed to load shared memory: {e}")
