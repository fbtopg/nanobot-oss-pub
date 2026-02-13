"""Tests for database module."""

import pytest
from pathlib import Path

from nanobot.config import Settings
from nanobot.db.connection import Database


class TestDatabase:
    """Test cases for Database."""

    @pytest.fixture
    async def db(self, tmp_path: Path) -> Database:
        """Create a temporary database."""
        settings = Settings(DATABASE_PATH=tmp_path / "test.db")
        database = Database(settings)
        await database.initialize()
        yield database
        await database.close()

    @pytest.mark.asyncio
    async def test_database_initialization(self, tmp_path: Path) -> None:
        """Test database initialization creates tables."""
        settings = Settings(DATABASE_PATH=tmp_path / "test.db")
        database = Database(settings)
        await database.initialize()

        # Check that we can query tables
        result = await database.fetch_one(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='conversations'"
        )
        assert result is not None
        assert result["name"] == "conversations"

        await database.close()

    @pytest.mark.asyncio
    async def test_execute_and_fetch(self, tmp_path: Path) -> None:
        """Test execute and fetch operations."""
        db_path = tmp_path / "test.db"
        settings = Settings(DATABASE_PATH=db_path)
        database = Database(settings)
        await database.initialize()

        # Insert a conversation
        await database.execute(
            "INSERT INTO conversations (user_id, chat_id) VALUES (?, ?)",
            (123, 456)
        )
        await database._pool.commit()

        # Fetch it back
        result = await database.fetch_one(
            "SELECT * FROM conversations WHERE user_id = ?",
            (123,)
        )
        assert result is not None
        assert result["user_id"] == 123
        assert result["chat_id"] == 456

        await database.close()
