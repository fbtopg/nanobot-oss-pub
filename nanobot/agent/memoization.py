"""
Pattern E: Semantic Memoization — embedding-based query cache.

- Hash-based exact match (fast path)
- Cosine similarity on simple TF-IDF vectors (no external deps)
- Freshness tracking + access counting
- Quality scoring
"""

from __future__ import annotations
import hashlib
import json
import math
import re
import time
import threading
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from loguru import logger


@dataclass
class CacheEntry:
    query: str
    query_vector: list[float]
    result: str
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    access_count: int = 1
    source_quality: float = 1.0   # 0.0 to 1.0
    model: str = ""
    tokens_saved: int = 0

    @property
    def age_seconds(self) -> float:
        return time.time() - self.created_at

    @property
    def freshness(self) -> float:
        """0.0 (stale) to 1.0 (fresh). Decays over 24 hours."""
        age_hours = self.age_seconds / 3600
        return max(0.0, 1.0 - (age_hours / 24.0))


def _tokenize(text: str) -> list[str]:
    """Simple whitespace + punctuation tokenizer."""
    return re.findall(r'\b\w+\b', text.lower())


def _tfidf_vector(tokens: list[str], vocab: dict[str, int]) -> list[float]:
    """Create a TF-IDF-like vector from tokens."""
    if not vocab:
        return []
    tf = Counter(tokens)
    vec = [0.0] * len(vocab)
    for token, count in tf.items():
        if token in vocab:
            vec[vocab[token]] = count / len(tokens) if tokens else 0
    return vec


def _cosine_sim(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two vectors."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


class SemanticCache:
    """Embedding-based query cache with similarity matching."""

    def __init__(
        self,
        persist_path: Path | None = None,
        similarity_threshold: float = 0.85,
        max_entries: int = 500,
        max_age_hours: float = 24.0,
    ):
        self._entries: dict[str, CacheEntry] = {}  # hash -> entry
        self._vocab: dict[str, int] = {}
        self._lock = threading.Lock()
        self._persist_path = persist_path
        self.similarity_threshold = similarity_threshold
        self.max_entries = max_entries
        self.max_age_hours = max_age_hours

        # Stats
        self._hits = 0
        self._misses = 0

        if persist_path:
            self._load()

    def _build_vocab(self):
        """Rebuild vocabulary from all cached queries."""
        all_tokens: set[str] = set()
        for entry in self._entries.values():
            all_tokens.update(_tokenize(entry.query))
        self._vocab = {token: i for i, token in enumerate(sorted(all_tokens))}
        # Re-vectorize all entries
        for entry in self._entries.values():
            entry.query_vector = _tfidf_vector(_tokenize(entry.query), self._vocab)

    def _vectorize(self, text: str) -> list[float]:
        tokens = _tokenize(text)
        # Add new tokens to vocab
        changed = False
        for t in tokens:
            if t not in self._vocab:
                self._vocab[t] = len(self._vocab)
                changed = True
        if changed:
            # Extend all existing vectors
            for entry in self._entries.values():
                entry.query_vector.extend([0.0] * (len(self._vocab) - len(entry.query_vector)))
        return _tfidf_vector(tokens, self._vocab)

    def get(self, query: str) -> tuple[str | None, float]:
        """Look up a query in cache.

        Returns (result, similarity) or (None, 0.0) on miss.
        """
        with self._lock:
            # Fast path: exact hash match
            query_hash = hashlib.md5(query.lower().strip().encode()).hexdigest()
            if query_hash in self._entries:
                entry = self._entries[query_hash]
                if entry.freshness > 0:
                    entry.last_accessed = time.time()
                    entry.access_count += 1
                    self._hits += 1
                    return entry.result, 1.0

            # Slow path: similarity search
            query_vec = self._vectorize(query)
            best_sim = 0.0
            best_entry: CacheEntry | None = None

            for entry in self._entries.values():
                if entry.freshness <= 0:
                    continue
                sim = _cosine_sim(query_vec, entry.query_vector)
                if sim > best_sim:
                    best_sim = sim
                    best_entry = entry

            if best_entry and best_sim >= self.similarity_threshold:
                best_entry.last_accessed = time.time()
                best_entry.access_count += 1
                self._hits += 1
                logger.debug(
                    f"Cache hit: sim={best_sim:.2f} "
                    f"'{query[:30]}' ≈ '{best_entry.query[:30]}'"
                )
                return best_entry.result, best_sim

            self._misses += 1
            return None, 0.0

    def put(
        self,
        query: str,
        result: str,
        quality: float = 1.0,
        model: str = "",
        estimated_tokens: int = 0,
    ):
        """Cache a query result."""
        with self._lock:
            query_hash = hashlib.md5(query.lower().strip().encode()).hexdigest()
            query_vec = self._vectorize(query)
            self._entries[query_hash] = CacheEntry(
                query=query,
                query_vector=query_vec,
                result=result,
                source_quality=quality,
                model=model,
                tokens_saved=estimated_tokens,
            )
            self._evict_if_needed()
            self._save()

    def _evict_if_needed(self):
        """Evict old/low-value entries if over capacity."""
        if len(self._entries) <= self.max_entries:
            return
        # Score entries: freshness * quality * log(access_count)
        scored = []
        for key, entry in self._entries.items():
            score = entry.freshness * entry.source_quality * math.log1p(entry.access_count)
            scored.append((key, score))
        scored.sort(key=lambda x: x[1])
        # Remove bottom 20%
        remove_count = len(scored) // 5
        for key, _ in scored[:remove_count]:
            del self._entries[key]

    def invalidate(self, query: str):
        """Remove a specific query from cache."""
        query_hash = hashlib.md5(query.lower().strip().encode()).hexdigest()
        with self._lock:
            self._entries.pop(query_hash, None)

    def clear(self):
        """Clear entire cache."""
        with self._lock:
            self._entries.clear()
            self._save()

    @property
    def stats(self) -> dict[str, Any]:
        total = self._hits + self._misses
        return {
            "entries": len(self._entries),
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": round(self._hits / total, 2) if total > 0 else 0,
            "total_tokens_saved": sum(e.tokens_saved for e in self._entries.values()),
        }

    def _save(self):
        if not self._persist_path:
            return
        try:
            data = {}
            for key, entry in self._entries.items():
                data[key] = {
                    "query": entry.query,
                    "result": entry.result,
                    "created_at": entry.created_at,
                    "last_accessed": entry.last_accessed,
                    "access_count": entry.access_count,
                    "source_quality": entry.source_quality,
                    "model": entry.model,
                    "tokens_saved": entry.tokens_saved,
                }
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._persist_path.with_suffix(".tmp")
            with open(tmp, "w") as f:
                json.dump(data, f, default=str)
            tmp.replace(self._persist_path)
        except Exception as e:
            logger.error(f"Cache save failed: {e}")

    def _load(self):
        if not self._persist_path or not self._persist_path.exists():
            return
        try:
            with open(self._persist_path) as f:
                data = json.load(f)
            for key, d in data.items():
                self._entries[key] = CacheEntry(
                    query=d["query"],
                    query_vector=[],
                    result=d["result"],
                    created_at=d.get("created_at", 0),
                    last_accessed=d.get("last_accessed", 0),
                    access_count=d.get("access_count", 1),
                    source_quality=d.get("source_quality", 1.0),
                    model=d.get("model", ""),
                    tokens_saved=d.get("tokens_saved", 0),
                )
            self._build_vocab()
            logger.info(f"💾 Cache loaded: {len(self._entries)} entries")
        except Exception as e:
            logger.error(f"Cache load failed: {e}")
