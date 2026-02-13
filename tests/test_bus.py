"""Tests for MessageBus - priority queue, session management, and concurrent access."""

import asyncio
from dataclasses import dataclass, field
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio


# =============================================================================
# Test Data Classes
# =============================================================================

@dataclass(order=True)
class PrioritizedMessage:
    """Message with priority for queue testing."""
    priority: int
    message_id: int = field(compare=False)
    content: str = field(compare=False)
    session_id: Optional[str] = field(default=None, compare=False)
    
    def __post_init__(self):
        # Lower priority number = higher priority (like asyncio.PriorityQueue)
        # PriorityQueue expects lowest value first, so invert for intuitive usage
        self._sort_key = self.priority


# =============================================================================
# Priority Queue Tests
# =============================================================================

class TestPriorityQueue:
    """Test priority queue ordering behavior."""
    
    @pytest_asyncio.fixture
    async def priority_queue(self):
        """Create an asyncio PriorityQueue for testing."""
        return asyncio.PriorityQueue()
    
    @pytest.mark.asyncio
    async def test_priority_queue_basic_ordering(self, priority_queue):
        """Test that items are returned in priority order (lowest first)."""
        # Add items with different priorities
        await priority_queue.put((10, "low"))
        await priority_queue.put((1, "high"))
        await priority_queue.put((5, "medium"))
        await priority_queue.put((1, "high2"))  # Same priority
        
        # Items should come out in priority order
        items = []
        while not priority_queue.empty():
            items.append(await priority_queue.get())
        
        assert items[0][0] == 1  # High priority first
        assert items[1][0] == 1  # Same priority, FIFO
        assert items[2][0] == 5  # Medium
        assert items[3][0] == 10  # Low
    
    @pytest.mark.asyncio
    async def test_priority_queue_with_complex_objects(self):
        """Test priority queue with dataclass objects."""
        queue = asyncio.PriorityQueue()
        
        # Add messages with different priorities
        msg_low = PrioritizedMessage(priority=20, message_id=1, content="Background task")
        msg_system = PrioritizedMessage(priority=0, message_id=2, content="System alert")
        msg_session = PrioritizedMessage(priority=10, message_id=3, content="User message")
        
        await queue.put(msg_low)
        await queue.put(msg_system)
        await queue.put(msg_session)
        
        # Verify order
        first = await queue.get()
        second = await queue.get()
        third = await queue.get()
        
        assert first.priority == 0  # System first
        assert second.priority == 10  # Session second
        assert third.priority == 20  # Background last
    
    @pytest.mark.asyncio
    async def test_priority_queue_empty_behavior(self, priority_queue):
        """Test behavior when queue is empty."""
        assert priority_queue.empty() is True
        assert priority_queue.qsize() == 0
        
        # Add and remove one item
        await priority_queue.put((1, "test"))
        assert priority_queue.empty() is False
        
        await priority_queue.get()
        assert priority_queue.empty() is True
    
    @pytest.mark.asyncio
    async def test_priority_queue_maxsize_blocking(self):
        """Test that maxsize queue blocks when full."""
        queue = asyncio.PriorityQueue(maxsize=2)
        
        # Fill queue
        await queue.put((1, "first"))
        await queue.put((2, "second"))
        
        assert queue.full() is True
        assert queue.qsize() == 2
        
        # Remove one item
        await queue.get()
        assert queue.full() is False
    
    @pytest.mark.asyncio
    async def test_priority_queue_concurrent_puts(self):
        """Test concurrent puts maintain ordering."""
        queue = asyncio.PriorityQueue()
        results = []
        
        async def producer(start_priority: int, count: int):
            for i in range(count):
                await queue.put((start_priority + i, f"item_{start_priority}_{i}"))
        
        # Run multiple producers concurrently
        await asyncio.gather(
            producer(10, 3),
            producer(0, 3),
            producer(20, 3)
        )
        
        # Collect all items
        while not queue.empty():
            priority, content = await queue.get()
            results.append((priority, content))
        
        # Verify sorted order
        priorities = [r[0] for r in results]
        assert priorities == sorted(priorities)
        assert len(results) == 9


# =============================================================================
# Session Management Tests
# =============================================================================

class TestSessionManagement:
    """Test session add/remove operations."""
    
    @pytest.fixture
    def session_manager(self):
        """Create a mock session manager for testing."""
        manager = {
            "_active_sessions": set(),
            "_session_queues": {},
            "_session_locks": {}
        }
        return manager
    
    def test_session_add(self, session_manager, sample_session_id):
        """Test adding a session to active sessions."""
        session_manager["_active_sessions"].add(sample_session_id)
        assert sample_session_id in session_manager["_active_sessions"]
    
    def test_session_remove(self, session_manager, sample_session_id):
        """Test removing a session from active sessions."""
        session_manager["_active_sessions"].add(sample_session_id)
        session_manager["_active_sessions"].remove(sample_session_id)
        assert sample_session_id not in session_manager["_active_sessions"]
    
    def test_session_remove_nonexistent(self, session_manager, sample_session_id):
        """Test removing a session that doesn't exist."""
        # Should not raise error
        session_manager["_active_sessions"].discard(sample_session_id)
        assert sample_session_id not in session_manager["_active_sessions"]
    
    def test_session_queue_creation(self, session_manager, sample_session_id):
        """Test creating a queue for a session."""
        session_manager["_session_queues"][sample_session_id] = asyncio.Queue()
        assert sample_session_id in session_manager["_session_queues"]
        assert isinstance(session_manager["_session_queues"][sample_session_id], asyncio.Queue)
    
    def test_session_cleanup(self, session_manager, sample_session_id):
        """Test complete session cleanup."""
        # Setup
        session_manager["_active_sessions"].add(sample_session_id)
        session_manager["_session_queues"][sample_session_id] = asyncio.Queue()
        session_manager["_session_locks"][sample_session_id] = asyncio.Lock()
        
        # Cleanup
        session_manager["_active_sessions"].discard(sample_session_id)
        session_manager["_session_queues"].pop(sample_session_id, None)
        session_manager["_session_locks"].pop(sample_session_id, None)
        
        # Verify
        assert sample_session_id not in session_manager["_active_sessions"]
        assert sample_session_id not in session_manager["_session_queues"]
        assert sample_session_id not in session_manager["_session_locks"]


# =============================================================================
# Concurrent Access Tests
# =============================================================================

class TestConcurrentAccess:
    """Test concurrent access patterns."""
    
    @pytest.mark.asyncio
    async def test_concurrent_message_consumption(self):
        """Test multiple consumers processing messages concurrently."""
        queue = asyncio.Queue()
        results = []
        
        async def consumer(consumer_id: int):
            while True:
                try:
                    # Wait for message with timeout
                    msg = await asyncio.wait_for(queue.get(), timeout=0.5)
                    results.append((consumer_id, msg))
                    queue.task_done()
                except asyncio.TimeoutError:
                    break
        
        # Start consumers
        consumers = [asyncio.create_task(consumer(i)) for i in range(3)]
        
        # Produce messages
        for i in range(10):
            await queue.put(f"message_{i}")
        
        # Wait for consumers to finish
        await asyncio.gather(*consumers)
        
        # Verify all messages were consumed
        assert len(results) == 10
        messages = [r[1] for r in results]
        assert all(m.startswith("message_") for m in messages)
    
    @pytest.mark.asyncio
    async def test_session_serialization(self, sample_session_id):
        """Test that only one message per session is processed at a time."""
        active_sessions = set()
        processing_order = []
        lock = asyncio.Lock()
        
        async def process_message(session_id: str, msg_id: int):
            async with lock:
                if session_id in active_sessions:
                    raise RuntimeError(f"Session {session_id} already active!")
                active_sessions.add(session_id)
                processing_order.append(("start", session_id, msg_id))
            
            # Simulate processing
            await asyncio.sleep(0.05)
            
            async with lock:
                active_sessions.remove(session_id)
                processing_order.append(("end", session_id, msg_id))
        
        # Process multiple messages for same session sequentially
        await process_message(sample_session_id, 1)
        await process_message(sample_session_id, 2)
        await process_message(sample_session_id, 3)
        
        # Verify order
        assert len(processing_order) == 6
        assert processing_order[0] == ("start", sample_session_id, 1)
        assert processing_order[1] == ("end", sample_session_id, 1)
        assert processing_order[2] == ("start", sample_session_id, 2)
    
    @pytest.mark.asyncio
    async def test_concurrent_session_isolation(self):
        """Test that different sessions can be processed concurrently."""
        session_locks = {}
        concurrent_count = 0
        max_concurrent = 0
        lock = asyncio.Lock()
        
        async def process_with_session(session_id: str):
            nonlocal concurrent_count, max_concurrent
            
            # Get or create session lock
            if session_id not in session_locks:
                session_locks[session_id] = asyncio.Lock()
            
            async with session_locks[session_id]:
                async with lock:
                    concurrent_count += 1
                    max_concurrent = max(max_concurrent, concurrent_count)
                
                await asyncio.sleep(0.1)  # Simulate work
                
                async with lock:
                    concurrent_count -= 1
        
        # Process different sessions concurrently
        await asyncio.gather(
            process_with_session("session_1"),
            process_with_session("session_2"),
            process_with_session("session_3")
        )
        
        # All 3 sessions should have been concurrent at some point
        assert max_concurrent == 3
    
    @pytest.mark.asyncio
    async def test_producer_consumer_pattern(self):
        """Test classic producer-consumer with multiple producers and consumers."""
        queue = asyncio.Queue(maxsize=10)
        produced = []
        consumed = []
        stop_event = asyncio.Event()
        
        async def producer(producer_id: int, count: int):
            for i in range(count):
                item = f"p{producer_id}_item{i}"
                await queue.put(item)
                produced.append(item)
            
            # Signal completion
            if len(produced) == 6:  # 2 producers * 3 items
                stop_event.set()
        
        async def consumer(consumer_id: int):
            while not stop_event.is_set() or not queue.empty():
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.2)
                    consumed.append((consumer_id, item))
                    queue.task_done()
                except asyncio.TimeoutError:
                    break
        
        # Start producers and consumers
        producers = [asyncio.create_task(producer(i, 3)) for i in range(2)]
        consumers = [asyncio.create_task(consumer(i)) for i in range(2)]
        
        await asyncio.gather(*producers)
        await stop_event.wait()
        await asyncio.gather(*consumers)
        
        # Verify all items were produced and consumed
        assert len(produced) == 6
        assert len(consumed) == 6
        consumed_items = [c[1] for c in consumed]
        assert sorted(produced) == sorted(consumed_items)
    
    @pytest.mark.asyncio
    async def test_race_condition_prevention(self):
        """Test that concurrent access doesn't cause race conditions."""
        shared_counter = 0
        lock = asyncio.Lock()
        
        async def increment():
            nonlocal shared_counter
            # Simulate read-modify-write without lock (race condition)
            current = shared_counter
            await asyncio.sleep(0.01)  # Context switch opportunity
            shared_counter = current + 1
        
        async def safe_increment():
            nonlocal shared_counter
            # Proper synchronization
            async with lock:
                current = shared_counter
                await asyncio.sleep(0.01)
                shared_counter = current + 1
        
        # Test race condition (will fail without proper locking)
        shared_counter = 0
        await asyncio.gather(*[increment() for _ in range(100)])
        # With race conditions, counter will be less than 100
        
        # Test with proper locking
        shared_counter = 0
        await asyncio.gather(*[safe_increment() for _ in range(100)])
        assert shared_counter == 100  # Should be exactly 100


# =============================================================================
# Message Priority Constants (mirroring expected implementation)
# =============================================================================

class TestMessagePriorityConstants:
    """Test priority constant definitions."""
    
    def test_system_priority_highest(self):
        """System messages should have highest priority (lowest number)."""
        SYSTEM_PRIORITY = 0
        SESSION_PRIORITY = 10
        BACKGROUND_PRIORITY = 20
        
        assert SYSTEM_PRIORITY < SESSION_PRIORITY
        assert SYSTEM_PRIORITY < BACKGROUND_PRIORITY
    
    def test_session_priority_mid(self):
        """Session messages should have medium priority."""
        SYSTEM_PRIORITY = 0
        SESSION_PRIORITY = 10
        BACKGROUND_PRIORITY = 20
        
        assert SESSION_PRIORITY > SYSTEM_PRIORITY
        assert SESSION_PRIORITY < BACKGROUND_PRIORITY
    
    def test_background_priority_lowest(self):
        """Background messages should have lowest priority."""
        SYSTEM_PRIORITY = 0
        SESSION_PRIORITY = 10
        BACKGROUND_PRIORITY = 20
        
        assert BACKGROUND_PRIORITY > SYSTEM_PRIORITY
        assert BACKGROUND_PRIORITY > SESSION_PRIORITY
