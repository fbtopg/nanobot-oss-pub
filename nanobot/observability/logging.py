"""Structured JSON logging for production observability."""
import sys
import json
from loguru import logger


def setup_structured_logging(json_mode: bool = False, log_file: str = None):
    """
    Configure logging for observability.

    Args:
        json_mode: If True, output structured JSON logs (for log aggregation).
        log_file: If set, also write logs to this file with rotation.
    """
    # Remove default handler
    logger.remove()

    if json_mode:
        # JSON format for production / log aggregation
        def json_sink(message):
            record = message.record
            log_entry = {
                "timestamp": record["time"].isoformat(),
                "level": record["level"].name,
                "message": record["message"],
                "module": record["module"],
                "function": record["function"],
                "line": record["line"],
            }
            if record["exception"]:
                log_entry["exception"] = str(record["exception"])
            print(json.dumps(log_entry), flush=True)

        logger.add(json_sink, level="DEBUG")
    else:
        # Human-readable for development
        logger.add(
            sys.stderr,
            format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
                   "<level>{level: <8}</level> | "
                   "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
                   "<level>{message}</level>",
            level="DEBUG",
        )

    # File logging with rotation (always on)
    if log_file:
        logger.add(
            log_file,
            rotation="10 MB",
            retention="7 days",
            compression="gz",
            level="DEBUG",
            format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{function}:{line} - {message}",
        )
        logger.info(f"📝 File logging to {log_file}")
