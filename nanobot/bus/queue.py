"""Lane-aware async message queue for decoupled channel-agent communication.

Changes from original:
- Lane-based routing: session, system, background
- Priority ordering across lanes (system > session > background)
- Per-session serialization (only one message per session dequeued at a time)
- Session release mechanism for concurrency control
- Execution mode support (collect/steer/followup/interrupt)
- Steer/interrupt injection into active sessions
"""

import asyncio
from collections import defaultdict
from typing import Any, Callable, Awaitable

import pathlib
from loguru import logger

from nanobot.bus.events import InboundMessage, OutboundMessage, MessageMode, LaneType


class _LaneQueue:
    """Internal queue for a single lane."""
    __slots__ = ("name", "queue", "max_concurrent", "active_count")

    def __init__(self, name: str, max_concurrent: int = 1):
        self.name = name
        self.queue: asyncio.Queue[InboundMessage] = asyncio.Queue()
        self.max_concurrent = max_concurrent
        self.active_count = 0

    @property
    def has_capacity(self) -> bool:
        return self.active_count < self.max_concurrent

    @property
    def pending(self) -> int:
        return self.queue.qsize()


class MessageBus:
    """
    Lane-aware message bus that decouples chat channels from the agent core.

    Lanes:
      - session:<key>  — one per conversation, serialized (1 concurrent)
      - system         — cron, maintenance, subagent results (priority)
      - background     — low-priority background work

    Messages are consumed in priority order:
      system (0) > session (10) > background (20)
    """

    # Lane concurrency defaults
    SESSION_CONCURRENCY = 1      # Strict serialization per session
    SYSTEM_CONCURRENCY = 4       # Allow some system parallelism
    BACKGROUND_CONCURRENCY = 2   # Limited background processing

    def __init__(self, wal_dir: pathlib.Path | None = None):
        # Write-ahead log (optional)
        self._wal = None
        if wal_dir:
            try:
                from nanobot.bus.wal import WriteAheadLog
                self._wal = WriteAheadLog(wal_dir)
                logger.info(f"📝 WAL enabled at {wal_dir}")
            except Exception as e:
                logger.warning(f"WAL not available: {e}")

        # Lane storage
        self._session_lanes: dict[str, _LaneQueue] = {}
        self._system_lane = _LaneQueue("system", self.SYSTEM_CONCURRENCY)
        self._background_lane = _LaneQueue("background", self.BACKGROUND_CONCURRENCY)

        # Session tracking
        self._active_sessions: set[str] = set()

        # Steer/interrupt injection points
        self._steer_pending: dict[str, str] = {}      # session_key -> steer message
        self._interrupt_pending: set[str] = set()      # session_keys to interrupt

        # Notification: wakes up the consumer when new messages arrive
        self._notify = asyncio.Event()

        # Outbound (unchanged from original)
        self.outbound: asyncio.Queue[OutboundMessage] = asyncio.Queue()
        self._outbound_subscribers: dict[str, list[Callable[[OutboundMessage], Awaitable[None]]]] = {}
        self._running = False

        # Stats
        self._total_inbound = 0
        self._total_outbound = 0
        self._mode_counts: dict[str, int] = defaultdict(int)

    # ── Inbound ──────────────────────────────────────────────

    def _classify_lane(self, msg: InboundMessage) -> str:
        """Determine which lane a message belongs to."""
        # Explicit lane override
        if msg.lane:
            return msg.lane

        # System sources
        if msg.channel == "system" or msg.sender_id == "subagent":
            return LaneType.SYSTEM
        if msg.channel == "cron":
            return LaneType.SYSTEM

        # Everything else is a session message
        return LaneType.SESSION

    async def publish_inbound(self, msg: InboundMessage) -> None:
        """Publish a message from a channel to the agent."""
        lane_type = self._classify_lane(msg)
        mode = msg.mode or MessageMode.COLLECT
        session_key = msg.session_key
        self._total_inbound += 1
        self._mode_counts[mode] += 1

        # WAL: persist before processing
        msg_id = f"{msg.channel}:{msg.chat_id}:{self._total_inbound}"
        if self._wal:
            self._wal.append(msg_id, {
                "channel": msg.channel, "sender_id": msg.sender_id,
                "chat_id": msg.chat_id, "content": msg.content,
                "mode": mode, "metadata": msg.metadata,
            })
        msg.metadata["_wal_id"] = msg_id

        # Handle steer mode: don't queue, inject into active session
        if mode == MessageMode.STEER:
            if session_key in self._active_sessions:
                self._steer_pending[session_key] = msg.content
                logger.info(f"🔄 Bus: steer injected into {session_key}")
                return
            else:
                # No active session, treat as collect
                logger.debug(f"Bus: steer for inactive session {session_key}, treating as collect")
                mode = MessageMode.COLLECT

        # Handle interrupt mode: mark for interruption, then queue new message
        if mode == MessageMode.INTERRUPT:
            if session_key in self._active_sessions:
                self._interrupt_pending.add(session_key)
                logger.info(f"⛔ Bus: interrupt requested for {session_key}")
            # Queue the new message regardless
            mode = MessageMode.COLLECT

        # Handle followup mode: same as collect but with a tag
        if mode == MessageMode.FOLLOWUP:
            msg.metadata["is_followup"] = True
            mode = MessageMode.COLLECT

        # Route to appropriate lane
        if lane_type == LaneType.SYSTEM:
            msg.priority = 0  # Highest priority
            await self._system_lane.queue.put(msg)
        elif lane_type == LaneType.BACKGROUND:
            msg.priority = 20
            await self._background_lane.queue.put(msg)
        else:
            msg.priority = 10
            if session_key not in self._session_lanes:
                self._session_lanes[session_key] = _LaneQueue(
                    session_key, self.SESSION_CONCURRENCY
                )
            await self._session_lanes[session_key].queue.put(msg)

        # Wake up consumer
        self._notify.set()

    async def consume_inbound(self) -> InboundMessage:
        """Consume next message with priority: system > session > background.

        Session messages are only returned if their session is not currently active
        (enforces per-session serialization).
        """
        while True:
            # Priority 1: System messages
            if not self._system_lane.queue.empty():
                msg = self._system_lane.queue.get_nowait()
                return msg

            # Priority 2: Session messages (round-robin, respecting serialization)
            for key in list(self._session_lanes.keys()):
                lane = self._session_lanes[key]
                if not lane.queue.empty() and key not in self._active_sessions:
                    msg = lane.queue.get_nowait()
                    self._active_sessions.add(key)
                    return msg

            # Priority 3: Background messages
            if not self._background_lane.queue.empty():
                msg = self._background_lane.queue.get_nowait()
                return msg

            # Nothing available — wait for notification
            self._notify.clear()
            try:
                await asyncio.wait_for(self._notify.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

    def release_session(self, session_key: str, wal_id: str = "") -> None:
        """Release a session lane after processing completes.

        This allows the next queued message for this session to be consumed.
        """
        self._active_sessions.discard(session_key)
        if wal_id and self._wal:
            self._wal.ack(wal_id)
        # Clean up empty session lanes
        lane = self._session_lanes.get(session_key)
        if lane and lane.queue.empty():
            del self._session_lanes[session_key]
        # Wake up consumer in case messages were waiting
        self._notify.set()

    # ── Steer/Interrupt ──────────────────────────────────────

    def pop_steer(self, session_key: str) -> str | None:
        """Pop a pending steer message for a session (called by agent loop)."""
        return self._steer_pending.pop(session_key, None)

    def pop_interrupt(self, session_key: str) -> bool:
        """Check and consume an interrupt flag for a session."""
        if session_key in self._interrupt_pending:
            self._interrupt_pending.discard(session_key)
            return True
        return False

    def has_steer(self, session_key: str) -> bool:
        return session_key in self._steer_pending

    def has_interrupt(self, session_key: str) -> bool:
        return session_key in self._interrupt_pending

    # ── Outbound (unchanged API) ─────────────────────────────

    async def publish_outbound(self, msg: OutboundMessage) -> None:
        """Publish a response from the agent to channels."""
        self._total_outbound += 1
        await self.outbound.put(msg)

    async def consume_outbound(self) -> OutboundMessage:
        """Consume the next outbound message."""
        return await self.outbound.get()

    def subscribe_outbound(
        self,
        channel: str,
        callback: Callable[[OutboundMessage], Awaitable[None]],
    ) -> None:
        """Subscribe to outbound messages for a specific channel."""
        if channel not in self._outbound_subscribers:
            self._outbound_subscribers[channel] = []
        self._outbound_subscribers[channel].append(callback)

    async def dispatch_outbound(self) -> None:
        """Dispatch outbound messages to subscribed channels."""
        self._running = True
        while self._running:
            try:
                msg = await asyncio.wait_for(self.outbound.get(), timeout=1.0)
                subscribers = self._outbound_subscribers.get(msg.channel, [])
                for callback in subscribers:
                    try:
                        await callback(msg)
                    except Exception as e:
                        logger.error(f"Error dispatching to {msg.channel}: {e}")
            except asyncio.TimeoutError:
                continue

    def stop(self) -> None:
        """Stop the dispatcher loop."""
        self._running = False

    # ── Metrics ──────────────────────────────────────────────

    @property
    def inbound_size(self) -> int:
        """Total pending inbound messages across all lanes."""
        total = self._system_lane.pending + self._background_lane.pending
        total += sum(l.pending for l in self._session_lanes.values())
        return total

    @property
    def outbound_size(self) -> int:
        """Number of pending outbound messages."""
        return self.outbound.qsize()

    @property
    def active_session_count(self) -> int:
        return len(self._active_sessions)

    @property
    def session_lane_count(self) -> int:
        return len(self._session_lanes)

    async def replay_unacked(self) -> int:
        """Replay unacked messages from WAL on startup."""
        if not self._wal:
            return 0
        unacked = self._wal.get_unacked()
        if not unacked:
            return 0
        from nanobot.bus.events import InboundMessage
        count = 0
        for entry in unacked:
            data = entry.get("data", {})
            try:
                msg = InboundMessage(
                    channel=data.get("channel", "system"),
                    sender_id=data.get("sender_id", "replay"),
                    chat_id=data.get("chat_id", ""),
                    content=data.get("content", ""),
                    mode=data.get("mode", "collect"),
                    metadata={**data.get("metadata", {}), "_wal_id": entry.get("msg_id", "")},
                )
                await self.publish_inbound(msg)
                count += 1
            except Exception as e:
                logger.error(f"WAL replay failed for entry: {e}")
        logger.info(f"📝 WAL: replayed {count} unacked messages")
        return count

    def get_lane_stats(self) -> dict[str, Any]:
        """Detailed lane statistics."""
        return {
            "system": {
                "pending": self._system_lane.pending,
            },
            "background": {
                "pending": self._background_lane.pending,
            },
            "sessions": {
                "total_lanes": len(self._session_lanes),
                "active": len(self._active_sessions),
                "pending_by_session": {
                    k: l.pending for k, l in self._session_lanes.items() if l.pending > 0
                },
            },
            "steer_pending": len(self._steer_pending),
            "interrupt_pending": len(self._interrupt_pending),
            "total_inbound": self._total_inbound,
            "total_outbound": self._total_outbound,
            "mode_counts": dict(self._mode_counts),
            "wal": self._wal.stats if self._wal else None,
        }
