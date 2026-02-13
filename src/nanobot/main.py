"""Main entry point for the nanobot service."""

import asyncio
import logging
from contextlib import AsyncExitStack

from nanobot.config import LogLevel, Settings
from nanobot.logging import setup_logging


async def main(config_path: str | None = None, debug: bool = False) -> None:
    """Run the nanobot service.

    Args:
        config_path: Optional path to a configuration file.
        debug: Override settings to enable debug mode.
    """
    # Load settings
    settings = Settings(_env_file=config_path if config_path else ".env")

    # Override debug if requested
    if debug:
        settings.DEBUG = True
        settings.LOG_LEVEL = LogLevel.DEBUG

    # Setup logging
    setup_logging(settings)
    logger = logging.getLogger(__name__)

    logger.info(
        "Starting nanobot v%s",
        __import__("nanobot").__version__,
    )
    logger.debug("Configuration loaded: %s", settings.model_dump_json(indent=2))

    # Create database directory if needed
    settings.DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    async with AsyncExitStack() as stack:
        # Initialize database
        from nanobot.db.connection import Database

        db = Database(settings)
        await db.initialize()
        logger.info("Database initialized at %s", settings.DATABASE_PATH)

        # Start Telegram interface
        if settings.TELEGRAM_BOT_TOKEN:
            from nanobot.interfaces.telegram import TelegramInterface

            telegram = TelegramInterface(settings, db)
            await stack.enter_async_context(telegram)
            logger.info("Telegram interface started")
        else:
            logger.warning(
                "No TELEGRAM_BOT_TOKEN set, Telegram interface disabled"
            )

        # Start Web interface
        if settings.ENABLE_WEB:
            from nanobot.interfaces.web import WebInterface

            web = WebInterface(settings, db)
            await stack.enter_async_context(web)
            logger.info("Web interface started on %s:%d", settings.WEB_HOST, settings.WEB_PORT)

        # Run until interrupted
        logger.info("nanobot is running. Press Ctrl+C to stop.")
        try:
            while True:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            logger.info("Shutdown requested...")

    logger.info("nanobot stopped.")
