"""Logging configuration for nanobot."""

import logging
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nanobot.config import Settings


def setup_logging(settings: "Settings") -> None:
    """Configure logging based on settings.

    Args:
        settings: Application settings.
    """
    # Determine handlers
    handlers: list[logging.Handler] = []

    if settings.LOG_FILE:
        file_handler = logging.FileHandler(settings.LOG_FILE)
        handlers.append(file_handler)
    else:
        handlers.append(logging.StreamHandler(sys.stdout))

    # Configure format
    if settings.LOG_STRUCTURED or settings.LOG_FORMAT == "json":
        fmt = "%(asctime)s %(levelname)s %(name)s %(message)s"
    else:
        fmt = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

    # Configure root logger
    logging.basicConfig(
        level=settings.LOG_LEVEL.value,
        format=fmt,
        handlers=handlers,
        force=True,
    )

    # Reduce noise from third-party libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.INFO)
