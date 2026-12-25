import sqlite3
from pathlib import Path
from typing import Literal

from .clock import iso, now_ms
from .db import connect
from .errors import Problem
from .wire import Output


class Health(Output):
    db: Literal["ok"] = "ok"
    schema_version: int
    sqlite_version: str
    worker: Literal["ready", "offline"]
    feed: Literal["paused", "ready", "offline"]
    oldest_wait_ms: int | None
    synthetic_at: str | None
    failed_tasks: int
    model_status: Literal["statistical_fallback", "verified", "degraded"] = "statistical_fallback"


def alive(home: Path, service: str, now: int) -> bool:
    try:
        return 0 <= now - int((home / f"{service}.pulse").stat().st_mtime * 1000) < 15000
    except OSError:
        return False


def inspect_health(path: Path) -> Health:
    if not path.is_file():
        raise Problem(503, "DATABASE_BUSY", "The local database is unavailable.")
    with connect(path) as conn:
        version = conn.exec_driver_sql("PRAGMA user_version").scalar()
        if version != 3:
            raise Problem(503, "DATABASE_BUSY", "Check database compatibility.")
        oldest, failed = conn.exec_driver_sql(
            "SELECT MIN(created_at) FILTER(WHERE status='queued'), "
            "COUNT(*) FILTER(WHERE status='failed') FROM core_task"
        ).one()
        feed = conn.exec_driver_sql("SELECT state,batch_to_at FROM core_feed WHERE id=1").first()
        state = feed.state if feed else None
    now = now_ms()
    return Health(
        schema_version=version,
        sqlite_version=sqlite3.sqlite_version,
        synthetic_at=iso(feed.batch_to_at) if feed else None,
        worker="ready" if alive(path.parent, "worker", now) else "offline",
        feed=("paused" if state == "paused" else "ready")
        if alive(path.parent, "feed", now)
        else "offline",
        oldest_wait_ms=max(0, now - oldest) if oldest is not None else None,
        failed_tasks=failed,
    )
