"""Shared Working Memory for multi-agent collaboration."""

import json
import time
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

@dataclass
class MemoryEntry:
    key: str
    value: Any
    entry_type: str
    author: str
    timestamp: float = field(default_factory=time.time)
    version: int = 1

@dataclass
class Conflict:
    key: str
    entries: list[MemoryEntry]
    detected_at: float = field(default_factory=time.time)

class SharedWorkingMemory:
    def __init__(self, persist_path: Path | None = None):
        self._entries: dict[str, MemoryEntry] = {}
        self._history: list[MemoryEntry] = []
        self._conflicts: list[Conflict] = []
        self._subscribers: dict[str, list[Callable[[str, MemoryEntry], None]]] = {}
        self._lock = threading.Lock()
        self._persist_path = persist_path
        if persist_path:
            self._load()

    def write(self, key: str, value: Any, entry_type: str = "note", author: str = "unknown"):
        with self._lock:
            existing = self._entries.get(key)
            version = (existing.version + 1) if existing else 1
            if existing and existing.author != author:
                self._conflicts.append(Conflict(key=key, entries=[existing]))
            entry = MemoryEntry(key=key, value=value, entry_type=entry_type, author=author, version=version)
            self._entries[key] = entry
            self._history.append(entry)
            self._notify(key, entry)
            self._save()

    def read(self, key: str) -> Any | None:
        entry = self._entries.get(key)
        return entry.value if entry else None

    def search(self, prefix: str = "", entry_type: str = "") -> list[MemoryEntry]:
        results = []
        for k, v in self._entries.items():
            if prefix and not k.startswith(prefix):
                continue
            if entry_type and v.entry_type != entry_type:
                continue
            results.append(v)
        return results

    def subscribe(self, key_prefix: str, callback: Callable[[str, MemoryEntry], None]):
        self._subscribers.setdefault(key_prefix, []).append(callback)

    def _notify(self, key: str, entry: MemoryEntry):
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
            data = {k: {"value": v.value, "type": v.entry_type, "author": v.author,
                        "version": v.version, "timestamp": v.timestamp}
                    for k, v in self._entries.items()}
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._persist_path, "w") as f:
                json.dump(data, f, indent=2, default=str)
        except Exception as e:
            logger.error(f"Failed to save shared memory: {e}")

    def _load(self):
        if not self._persist_path or not self._persist_path.exists():
            return
        try:
            with open(self._persist_path) as f:
                data = json.load(f)
            for k, v in data.items():
                self._entries[k] = MemoryEntry(
                    key=k, value=v["value"], entry_type=v.get("type", "note"),
                    author=v.get("author", "unknown"), version=v.get("version", 1),
                    timestamp=v.get("timestamp", 0),
                )
        except Exception as e:
            logger.error(f"Failed to load shared memory: {e}")
