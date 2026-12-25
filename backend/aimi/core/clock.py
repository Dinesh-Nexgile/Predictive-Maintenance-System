"""Time boundaries. Sessions and leases must never use the batch clock."""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
INSTANT = re.compile(
    r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", re.ASCII
)


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def iso(ms: int) -> str:
    return (
        (EPOCH + timedelta(milliseconds=ms))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def parse_instant(value: str) -> int:
    if not isinstance(value, str) or not INSTANT.fullmatch(value):
        raise ValueError("Use an ISO instant with a UTC offset.")
    try:
        instant = datetime.fromisoformat(value).astimezone(UTC)
    except OverflowError:
        raise ValueError("The UTC instant is outside the supported date range.") from None
    return (instant - EPOCH) // timedelta(milliseconds=1)


def synthetic_ms(conn) -> int | None:
    return conn.exec_driver_sql("SELECT batch_to_at FROM core_feed WHERE id = 1").scalar()


@dataclass(frozen=True)
class Clocks:
    synthetic: Callable[[], int | None]
    real: Callable[[], int] = now_ms
