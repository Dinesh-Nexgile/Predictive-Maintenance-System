"""Durable, fenced work. A handler owns its input version query and atomic effects."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sqlalchemy import Connection

from aimi.core import db, logs
from aimi.core.clock import now_ms
from aimi.core.commands import DAY_MS
from aimi.core.errors import Problem

MAX_ATTEMPTS = 3
LEASE_MS = 60_000


@dataclass(frozen=True)
class Handler:
    version: Callable[[Connection, dict], int]
    compute: Callable[[dict], Any]
    publish: Callable[[Connection, dict, Any], None]


@dataclass(frozen=True)
class Claim:
    id: str
    kind: str
    token: str
    run_id: str | None
    attempt: int
    version: int
    data: dict


def current_run(conn):
    return conn.exec_driver_sql("SELECT id FROM demo_run WHERE singleton=1").scalar()


def _payload(raw):
    try:
        obj = json.loads(raw)
    except ValueError, RecursionError:
        return None
    if (
        isinstance(obj, dict)
        and isinstance(obj.get("input"), dict)
        and type(obj.get("version")) is int
        and obj["version"] >= 1
    ):
        return obj
    return None


def enqueue(
    conn, kind: str, data: dict, *, version: int, run_id: str | None, dedupe_key=None, now=None
) -> str:
    """Enqueue in the transaction producing the input revision."""
    if run_id != current_run(conn) or type(version) is not int or version < 1:
        raise Problem(409, "VERSION_CONFLICT")
    if not isinstance(data, dict):
        raise TypeError("Task input must be an object")
    now = now_ms() if now is None else now
    payload = json.dumps({"version": version, "input": data}, allow_nan=False)
    if dedupe_key is not None:
        dedupe_key = json.dumps([run_id, kind, dedupe_key])
        active = conn.exec_driver_sql(
            "SELECT id FROM core_task WHERE status='running' AND dedupe_key=? "
            "AND json_type(payload_json,'$.version')='integer' "
            "AND json_type(payload_json,'$.input')='object' "
            "AND json_extract(payload_json,'$.version')>=? LIMIT 1",
            (dedupe_key, version),
        ).first()
        if active:
            return active.id
        row = conn.exec_driver_sql(
            "SELECT id,payload_json FROM core_task WHERE status='queued' AND dedupe_key=?",
            (dedupe_key,),
        ).first()
        if row:
            previous = _payload(row.payload_json)
            if not previous or version > previous["version"]:
                conn.exec_driver_sql(
                    "UPDATE core_task SET payload_json=?,attempts=0,not_before_at=?,error=NULL "
                    "WHERE id=?",
                    (payload, now, row.id),
                )
            return row.id
    task_id = str(uuid4())
    conn.exec_driver_sql(
        "INSERT INTO core_task(id,kind,payload_json,dedupe_key,not_before_at,created_at,run_id) "
        "VALUES(?,?,?,?,?,?,?)",
        (task_id, kind, payload, dedupe_key, now, now, run_id),
    )
    return task_id


def _failed(conn, task_id, when, cause):
    conn.exec_driver_sql(
        "UPDATE core_task SET status='failed',error=?,finished_at=?,lease_until_at=NULL WHERE id=?",
        (cause, when, task_id),
    )


def claim(conn, when: int, lease_ms=LEASE_MS, *, rejected=None) -> Claim | None:
    if type(lease_ms) is not int or lease_ms <= 0:
        raise ValueError("A lease needs a positive duration")
    if rejected is not None:
        rejected.clear()
    row = conn.exec_driver_sql(
        """SELECT * FROM core_task WHERE (status='queued' AND not_before_at<=?)
           OR (status='running' AND (lease_until_at IS NULL OR lease_until_at<=?))
           ORDER BY not_before_at,created_at,id LIMIT 1""",
        (when, when),
    ).first()
    if row is None:
        return None
    if row.attempts >= MAX_ATTEMPTS or row.run_id != current_run(conn):
        cause = "LEASE_EXHAUSTED" if row.attempts >= MAX_ATTEMPTS else "STALE_RUN"
        _failed(conn, row.id, when, cause)
        if rejected is not None:
            rejected.append((row.id, cause))
        return None
    payload = _payload(row.payload_json)
    if payload is None or row.attempts < 0:
        _failed(conn, row.id, when, "INVALID_TASK")
        if rejected is not None:
            rejected.append((row.id, "INVALID_TASK"))
        return None
    token = payload["lease"] = str(uuid4())
    conn.exec_driver_sql(
        "UPDATE core_task SET status='running',payload_json=?,lease_until_at=?,"
        "attempts=attempts+1 WHERE id=?",
        (json.dumps(payload), when + lease_ms, row.id),
    )
    return Claim(
        row.id, row.kind, token, row.run_id, row.attempts + 1, payload["version"], payload["input"]
    )


def _owned(conn, job: Claim, now):
    row = conn.exec_driver_sql(
        "SELECT * FROM core_task WHERE id=? AND status='running' "
        "AND lease_until_at>? AND attempts=?",
        (job.id, now, job.attempt),
    ).first()
    if (
        not row
        or row.kind != job.kind
        or job.run_id != row.run_id
        or row.run_id != current_run(conn)
    ):
        return None
    stored = _payload(row.payload_json)
    if stored and stored.get("lease") == job.token and stored["version"] == job.version:
        return row
    return None


def finish(conn, job: Claim, handler: Handler, result, now: int) -> bool:
    row = _owned(conn, job, now)
    if not row:
        return False
    # A frozen Claim still contains a mutable dict. Never publish a result
    # for an object changed by a compute handler or a concurrent edit.
    if (
        json.loads(row.payload_json)["input"] != job.data
        or handler.version(conn, job.data) != job.version
    ):
        _failed(conn, job.id, now, "STALE_INPUT")
        return False
    handler.publish(conn, job.data, result)
    conn.exec_driver_sql(
        "UPDATE core_task SET status='succeeded',finished_at=?,lease_until_at=NULL,error=NULL "
        "WHERE id=?",
        (now, job.id),
    )
    return True


def retry(conn, job: Claim, when: int, cause: str) -> str:
    row = _owned(conn, job, when)
    if not row:
        return "expired"
    successor = conn.exec_driver_sql(
        "SELECT 1 FROM core_task WHERE status='queued' AND dedupe_key=?", (row.dedupe_key,)
    ).first()
    if job.attempt >= MAX_ATTEMPTS or successor:
        _failed(conn, job.id, when, cause)
        return "failed"
    conn.exec_driver_sql(
        "UPDATE core_task SET status='queued',error=?,lease_until_at=NULL,"
        "not_before_at=? WHERE id=?",
        (cause, when + 1000 * 2 ** (job.attempt - 1), job.id),
    )
    return "queued"


def cleanup(conn, now):
    conn.exec_driver_sql("DELETE FROM core_idempotency WHERE created_at<=?", (now - DAY_MS,))
    conn.exec_driver_sql("DELETE FROM core_change_event WHERE occurred_at<=?", (now - DAY_MS,))


def assessment_status(conn, run_id, component_id):
    """A failed check never overwrites the previous assessment or its timestamp."""
    status = conn.exec_driver_sql(
        """SELECT status FROM core_task WHERE run_id=? AND kind='reassessment'
        AND json_extract(payload_json,'$.input.component_id')=?
        AND status IN ('failed','succeeded')
        ORDER BY CAST(json_extract(payload_json,'$.version') AS INTEGER) DESC,
                 rowid DESC LIMIT 1""",
        (run_id, component_id),
    ).scalar()
    return "Reassessment failed" if status == "failed" else None


class Worker:
    def __init__(self, path, clock=now_ms):
        self.path = path
        self.clock = clock
        self.handlers: dict[str, Handler] = {}

    def register(self, kind: str, handler: Handler):
        if kind in self.handlers:
            raise ValueError("Duplicate handler")
        self.handlers[kind] = handler

    def once(self):
        rejected = []
        job = db.write(self.path, lambda conn: claim(conn, self.clock(), rejected=rejected))
        for task_id, cause in rejected:
            logs.event("task.failed", correlation_id=task_id, result=cause, level="error")
        if job is None:
            return False
        try:
            handler = self.handlers[job.kind]
            result = handler.compute(job.data)
            ok = db.write(self.path, lambda conn: finish(conn, job, handler, result, self.clock()))
        except Exception as exc:  # noqa: BLE001 - isolate failed jobs without killing the loop
            category = type(exc).__name__
            outcome = db.write(self.path, lambda conn: retry(conn, job, self.clock(), category))
            logs.event("task." + outcome, correlation_id=job.id, result=category, level="error")
        else:
            logs.event("task.commit" if ok else "task.stale", correlation_id=job.id, result=ok)
        return True
