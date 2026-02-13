"""Database connection management."""

import logging
from typing import TYPE_CHECKING, Any

import aiosqlite

if TYPE_CHECKING:
    from nanobot.config import Settings

logger = logging.getLogger(__name__)


class Database:
    """Async SQLite database manager."""

    def __init__(self, settings: "Settings") -> None:
        """Initialize database connection.

        Args:
            settings: Application settings.
        """
        self.settings = settings
        self._pool: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        """Initialize database connection and schema."""
        # Ensure parent directory exists
        self.settings.DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

        # Open connection
        self._pool = await aiosqlite.connect(
            self.settings.DATABASE_PATH,
            check_same_thread=False,
        )

        # Enable WAL mode for better concurrency
        if self.settings.DATABASE_WAL_MODE:
            await self._pool.execute("PRAGMA journal_mode=WAL")
            await self._pool.execute("PRAGMA synchronous=NORMAL")

        # Create tables
        await self._create_schema()
        await self._pool.commit()

        logger.debug("Database initialized at %s", self.settings.DATABASE_PATH)

    async def _create_schema(self) -> None:
        """Create database schema."""
        # Conversations table
        await self._pool.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Messages table
        await self._pool.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                metadata TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            )
        """)

        # Tasks table
        await self._pool.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL,
                parent_task_id TEXT,
                result TEXT,
                error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP,
                FOREIGN KEY (parent_task_id) REFERENCES tasks(id) ON DELETE CASCADE
            )
        """)

        # Create indexes
        await self._pool.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_conversation_id
            ON messages(conversation_id)
        """)
        await self._pool.execute("""
            CREATE INDEX IF NOT EXISTS idx_tasks_user_id
            ON tasks(user_id)
        """)
        await self._pool.execute("""
            CREATE INDEX IF NOT EXISTS idx_tasks_parent_id
            ON tasks(parent_task_id)
        """)

    async def execute(
        self, sql: str, parameters: tuple[Any, ...] = ()
    ) -> aiosqlite.Cursor:
        """Execute SQL statement."""
        if self._pool is None:
            raise RuntimeError("Database not initialized")
        return await self._pool.execute(sql, parameters)

    async def execute_many(
        self, sql: str, parameters: list[tuple[Any, ...]]
    ) -> aiosqlite.Cursor:
        """Execute SQL statement with multiple parameter sets."""
        if self._pool is None:
            raise RuntimeError("Database not initialized")
        return await self._pool.executemany(sql, parameters)

    async def fetch_one(
        self, sql: str, parameters: tuple[Any, ...] = ()
    ) -> dict[str, Any] | None:
        """Fetch a single row."""
        if self._pool is None:
            raise RuntimeError("Database not initialized")
        async with self._pool.execute(sql, parameters) as cursor:
            row = await cursor.fetchone()
            if row is None:
                return None
            columns = [description[0] for description in cursor.description]
            return dict(zip(columns, row))

    async def fetch_all(
        self, sql: str, parameters: tuple[Any, ...] = ()
    ) -> list[dict[str, Any]]:
        """Fetch all rows."""
        if self._pool is None:
            raise RuntimeError("Database not initialized")
        async with self._pool.execute(sql, parameters) as cursor:
            rows = await cursor.fetchall()
            columns = [description[0] for description in cursor.description]
            return [dict(zip(columns, row)) for row in rows]

    async def close(self) -> None:
        """Close database connection."""
        if self._pool:
            await self._pool.close()
            self._pool = None
            logger.debug("Database connection closed")

    async def __aenter__(self) -> "Database":
        await self.initialize()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()
