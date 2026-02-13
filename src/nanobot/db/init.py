"""Database initialization helper."""

import asyncio

from nanobot.config import Settings
from nanobot.db.connection import Database


async def init_database() -> None:
    """Initialize the database (CLI helper)."""
    settings = Settings()
    async with Database(settings) as db:
        # Database is initialized on context enter
        pass


if __name__ == "__main__":
    asyncio.run(init_database())
