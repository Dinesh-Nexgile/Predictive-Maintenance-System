"""Only allow-listed fields from the application enter the local per-process log."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

import structlog

from .clock import iso, now_ms

logger = logging.getLogger("aimi")
logger.addHandler(logging.NullHandler())
logger.propagate = False
render = structlog.processors.JSONRenderer()


def configure(directory: Path, service: str):
    directory.mkdir(parents=True, exist_ok=True)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    logger.addHandler(
        RotatingFileHandler(
            directory / f"{service}.jsonl", maxBytes=2_000_000, backupCount=4, encoding="utf8"
        )
    )
    logger.setLevel(logging.INFO)


def event(
    event: str,
    *,
    correlation_id=None,
    user_id=None,
    route=None,
    duration_ms=None,
    result=None,
    level="info",
):
    record = {
        "time": iso(now_ms()),
        "level": level,
        "event": event,
        "correlation_id": correlation_id,
        "user_id": user_id,
        "route": route,
        "duration_ms": duration_ms,
        "result": result,
    }
    logger.log(getattr(logging, level.upper(), logging.INFO), render(None, level, record))
