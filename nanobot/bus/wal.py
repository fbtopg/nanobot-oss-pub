"""
Write-Ahead Log for message bus crash recovery.

Level 1-2 durability: survives restart + crash resume.
- Appends every inbound message to a log file before processing
- On startup, replays unacknowledged messages
- Checkpoints mark messages as processed (ack)
"""

import json
import time
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any
from loguru import logger


class WriteAheadLog:
    """Append-only WAL for inbound messages."""

    def __init__(self, log_dir: Path):
        self._log_dir = log_dir
        self._log_dir.mkdir(parents=True, exist_ok=True)
        self._log_path = self._log_dir / "inbound.wal"
        self._ack_path = self._log_dir / "acked.json"
        self._lock = threading.Lock()
        self._acked: set[str] = set()
        self._sequence = 0
        self._load_acked()

    def _load_acked(self):
        """Load set of acknowledged message IDs."""
        if self._ack_path.exists():
            try:
                with open(self._ack_path) as f:
                    data = json.load(f)
                self._acked = set(data.get("acked", []))
                self._sequence = data.get("sequence", 0)
            except Exception as e:
                logger.warning(f"WAL: failed to load acked: {e}")
                self._acked = set()

    def _save_acked(self):
        """Persist acknowledged set."""
        try:
            tmp = self._ack_path.with_suffix(".tmp")
            with open(tmp, "w") as f:
                json.dump({
                    "acked": list(self._acked),
                    "sequence": self._sequence,
                    "saved_at": time.time(),
                }, f)
            tmp.replace(self._ack_path)
        except Exception as e:
            logger.error(f"WAL: failed to save acked: {e}")

    def append(self, msg_id: str, msg_data: dict[str, Any]) -> int:
        """Append a message to the WAL. Returns sequence number."""
        with self._lock:
            self._sequence += 1
            seq = self._sequence
            entry = {
                "seq": seq,
                "msg_id": msg_id,
                "timestamp": time.time(),
                "data": msg_data,
            }
            try:
                with open(self._log_path, "a") as f:
                    f.write(json.dumps(entry, default=str) + "\n")
            except Exception as e:
                logger.error(f"WAL: append failed: {e}")
            return seq

    def ack(self, msg_id: str):
        """Acknowledge that a message has been fully processed."""
        with self._lock:
            self._acked.add(msg_id)
            # Batch save: every 10 acks
            if len(self._acked) % 10 == 0:
                self._save_acked()

    def get_unacked(self) -> list[dict[str, Any]]:
        """Get all messages that haven't been acknowledged (for replay)."""
        unacked = []
        if not self._log_path.exists():
            return unacked
        try:
            with open(self._log_path) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        if entry.get("msg_id") not in self._acked:
                            unacked.append(entry)
                    except json.JSONDecodeError:
                        continue
        except Exception as e:
            logger.error(f"WAL: replay read failed: {e}")
        return unacked

    def flush(self):
        """Force save acked state."""
        with self._lock:
            self._save_acked()

    def compact(self):
        """Remove acked entries from the WAL file to save space."""
        with self._lock:
            if not self._log_path.exists():
                return
            try:
                kept = []
                with open(self._log_path) as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entry = json.loads(line)
                            if entry.get("msg_id") not in self._acked:
                                kept.append(line)
                        except json.JSONDecodeError:
                            continue

                tmp = self._log_path.with_suffix(".compact")
                with open(tmp, "w") as f:
                    for line in kept:
                        f.write(line + "\n")
                tmp.replace(self._log_path)

                old_count = len(self._acked)
                self._acked.clear()
                self._save_acked()
                logger.info(f"WAL: compacted, removed {old_count} acked entries, {len(kept)} remain")
            except Exception as e:
                logger.error(f"WAL: compact failed: {e}")

    @property
    def stats(self) -> dict[str, int]:
        return {
            "sequence": self._sequence,
            "acked": len(self._acked),
        }


class CheckpointStore:
    """Checkpoint serialization for long-running tasks.

    Saves task state at tool-call boundaries so execution can resume
    after crash.
    """

    def __init__(self, checkpoint_dir: Path):
        self._dir = checkpoint_dir
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, session_key: str) -> Path:
        safe = session_key.replace(":", "_").replace("/", "_")
        return self._dir / f"{safe}.checkpoint.json"

    def save(
        self,
        session_key: str,
        history: list[dict[str, Any]],
        iteration: int,
        model: str,
        metadata: dict[str, Any] | None = None,
    ):
        """Save a checkpoint at current state."""
        data = {
            "session_key": session_key,
            "history": history,
            "iteration": iteration,
            "model": model,
            "metadata": metadata or {},
            "saved_at": time.time(),
        }
        path = self._path(session_key)
        try:
            tmp = path.with_suffix(".tmp")
            with open(tmp, "w") as f:
                json.dump(data, f, default=str)
            tmp.replace(path)
        except Exception as e:
            logger.error(f"Checkpoint save failed for {session_key}: {e}")

    def load(self, session_key: str) -> dict[str, Any] | None:
        """Load a checkpoint if it exists."""
        path = self._path(session_key)
        if not path.exists():
            return None
        try:
            with open(path) as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Checkpoint load failed for {session_key}: {e}")
            return None

    def remove(self, session_key: str):
        """Remove checkpoint after successful completion."""
        path = self._path(session_key)
        if path.exists():
            path.unlink()

    def list_checkpoints(self) -> list[str]:
        """List all session keys with active checkpoints."""
        return [
            p.stem.replace("_", ":").replace(".checkpoint", "")
            for p in self._dir.glob("*.checkpoint.json")
        ]
