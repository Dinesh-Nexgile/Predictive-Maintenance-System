"""Wire-level manifest shared by the offline client and reservation validator."""

import hashlib
import json
from datetime import UTC, datetime, timedelta

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def instant(ms):
    return (
        (EPOCH + timedelta(milliseconds=ms))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def milliseconds(value):
    return (datetime.fromisoformat(value) - EPOCH) // timedelta(milliseconds=1)


def payload_digest(variant_digest, rows, gaps, statuses):
    message = json.dumps(
        [variant_digest, rows, gaps, statuses],
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(message.encode()).hexdigest()


def wire_rows(records):
    return [{**r, "observed_at": instant(r["observed_at"])} for r in records]
