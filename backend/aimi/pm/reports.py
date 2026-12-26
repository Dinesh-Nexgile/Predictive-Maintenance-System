"""Authorized frozen exports. Snapshot reads and rendering never hold a write lock."""

import base64
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Request, Response
from fastapi.responses import StreamingResponse
from pydantic import Field, model_validator

from aimi.core import backup, commands, db, history, permissions
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, _check, _read, requires
from aimi.core.wire import Input, Instant, Output
from aimi.worker.queue import Handler, current_run, enqueue

from .equipment_api import now, routes

router = routes("Scoped reports")
Kind = Literal[
    "health",
    "sensors",
    "anomalies",
    "rul",
    "recommendations",
    "schedule",
    "completion",
    "readiness",
    "downtime",
    "savings",
    "model",
    "history",
    "summary",
]
Format = Literal["pdf", "csv"]
Key = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^\S+$")]
MEDIA = {"pdf": "application/pdf", "csv": "text/csv; charset=utf-8"}
TASK = "pm.report"


class ReportRequest(Input):
    kind: Kind
    format: Format
    scope_ids: list[Key] = Field(min_length=1, max_length=1000)
    from_at: Instant
    to_at: Instant
    as_of: Instant
    source_report_id: Key | None = None

    @model_validator(mode="after")
    def validate_request(self):
        if (
            len(set(self.scope_ids)) != len(self.scope_ids)
            or not self.from_at <= self.to_at <= self.as_of
        ):
            raise ValueError("Select distinct groups and an ordered period ending by the cutoff.")
        self.scope_ids.sort()
        return self


class ReportState(Output):
    report_id: str
    run_id: str
    kind: Kind
    format: Format
    state: Literal["queued", "ready", "failed"]
    as_of: str
    digest: str | None = None
    size: int | None = None
    error_code: str | None = None


def _authorize(c, scope, kind, ids):
    scope.require_all(ids)
    if kind == "history":
        permissions.require(c, scope.user_id, "pm.history.read").require_all(ids)


def _selection(body):
    return body.model_dump(exclude={"source_report_id", "format", "kind", "as_of"})


def _freeze(c, user, scope, body):
    from .report_data import snapshot

    _authorize(c, scope, body.kind, body.scope_ids)
    run = current_run(c)
    if not run:
        raise Problem(409, "INVALID_TRANSITION")
    if body.as_of > now(c):
        raise Problem(422, "VALIDATION_FAILED", "The cutoff cannot exceed the synthetic clock.")
    if body.source_report_id:
        source = c.exec_driver_sql(
            """SELECT * FROM demo_report WHERE id=? AND requester_id=?""",
            (body.source_report_id, user.user_id),
        ).first()
        if not source:
            raise Problem(404, "NOT_FOUND")
        if (
            source.run_id != run
            or source.kind != body.kind
            or source.format == body.format
            or source.as_of != body.as_of
            or json.loads(source.scope_json) != _selection(body)
        ):
            raise Problem(
                409,
                "VERSION_CONFLICT",
                "Select the other format for the same report scope and period.",
            )
        frozen = source.snapshot_json
    else:
        frozen = json.dumps(
            snapshot(c, run, body), ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
    return user.user_id, run, frozen


@router.post("/reports", dependencies=CREATE, status_code=202)
@requires("pm.asset.read")
def create_report(request: Request, body: ReportRequest) -> ReportState:
    from .report_render import version

    uid, run, frozen = _read(request, lambda c, u, s: _freeze(c, u, s, body))
    pin = hashlib.sha256(frozen.encode()).hexdigest()
    renderer = version(body.format)

    def apply(c):
        user, scope = _check(request, c, "pm.asset.read")
        if user.user_id != uid:
            raise Problem(403, "PERMISSION_DENIED")
        _authorize(c, scope, body.kind, body.scope_ids)
        if current_run(c) != run:
            raise Problem(409, "VERSION_CONFLICT")

        def create():
            actor = history.actor(request)
            rid = str(uuid4())
            c.exec_driver_sql(
                """INSERT INTO demo_report
            (id,run_id,requester_id,kind,format,as_of,scope_json,snapshot_json,renderer,created_at,state)
            VALUES(?,?,?,?,?,?,?,?,?,?,'queued')""",
                (
                    rid,
                    run,
                    uid,
                    body.kind,
                    body.format,
                    body.as_of,
                    json.dumps(_selection(body)),
                    frozen,
                    renderer,
                    actor.at,
                ),
            )
            enqueue(c, TASK, {"id": rid, "pin": pin}, version=1, run_id=run, dedupe_key=rid)
            for group in body.scope_ids:
                history.record(
                    c,
                    actor,
                    "report.request",
                    "report",
                    rid,
                    group=group,
                    after={
                        "kind": body.kind,
                        "format": body.format,
                        "as_of": iso(body.as_of),
                        "from_at": iso(body.from_at),
                        "to_at": iso(body.to_at),
                        "snapshot_sha256": pin,
                    },
                )
            return ReportState(
                report_id=rid,
                run_id=run,
                state="queued",
                kind=body.kind,
                format=body.format,
                as_of=iso(body.as_of),
            ).model_dump()

        return commands.execute(
            c,
            request,
            uid,
            body.model_dump(exclude_unset=True),
            create,
            status=202,
            namespace_run_id=run,
        )

    return db.write(request.app.state.db_path, apply)


def report_handler(path):
    def revision(c, task):
        return int(
            bool(
                c.exec_driver_sql(
                    "SELECT 1 FROM demo_report WHERE id=? AND state='queued'", (task["id"],)
                ).first()
            )
        )

    def render(task):
        from .report_render import render_file, version

        with db.connect(path) as c:
            row = c.exec_driver_sql(
                "SELECT snapshot_json,format,renderer FROM demo_report WHERE id=? AND state='queued'",
                (task["id"],),
            ).first()
        try:
            if (
                not row
                or row.renderer != version(row.format)
                or hashlib.sha256(row.snapshot_json.encode()).hexdigest() != task["pin"]
            ):
                return None
            content = render_file(json.loads(row.snapshot_json), row.format)
            return content, hashlib.sha256(content).hexdigest()
        except Exception:  # noqa: BLE001 - never persist renderer exceptions, data or paths
            return None

    def publish(c, task, result):
        if not result:
            c.exec_driver_sql(
                "UPDATE demo_report SET state='failed',error_code='RENDER_FAILED' WHERE id=?",
                (task["id"],),
            )
        else:
            c.exec_driver_sql(
                "UPDATE demo_report SET state='ready',file_bytes=?,digest=? WHERE id=?",
                (*result, task["id"]),
            )

    return Handler(revision, render, publish)


def _archived(path, archive, sql, args):
    # Accept generated archive identifiers only. Never accept a client-supplied path.
    if not re.fullmatch(r"aimi-[0-9]{20}-[a-f0-9]{32}", archive):
        raise Problem(404, "NOT_FOUND")
    root = Path(path).parent / "archive"
    source = root / f"{archive}.db"
    if (
        root.is_symlink()
        or root.is_junction()
        or source.is_symlink()
        or source.with_suffix(".json").is_symlink()
    ):
        raise Problem(404, "NOT_FOUND")
    try:
        backup.verify_archive(source)
        with backup._snapshot(source) as sealed:
            sealed.row_factory = sqlite3.Row
            return sealed.execute(sql, args).fetchone()
    except OSError, ValueError, sqlite3.DatabaseError, KeyError:
        raise Problem(404, "NOT_FOUND") from None


def _fetch(request, rid, archive, *, download=False):
    fields = ",file_bytes" if download else ""
    sql = f"""SELECT id,run_id,kind,format,state,as_of,digest,scope_json,length(file_bytes) AS size
        {fields} FROM demo_report WHERE id=? AND requester_id=?"""
    if archive is not None:
        # Archive integrity checks can span a grant change. Do the expensive
        # read between two live checks, outside the authorization transaction.
        uid = _read(request, lambda c, user, scope: user.user_id)
        archived = _archived(
            request.app.state.db_path, archive, sql + " AND state='ready'", (rid, uid)
        )

    def read(c, user, scope):
        if archive is not None:
            row = archived if uid == user.user_id else None
        else:
            row = c.exec_driver_sql(sql, (rid, user.user_id)).mappings().first()
        if not row:
            raise Problem(404, "NOT_FOUND")
        selection = json.loads(row["scope_json"])
        ids = selection.get("scope_ids") if isinstance(selection, dict) else selection
        if not isinstance(ids, list) or not all(isinstance(v, str) for v in ids):
            raise Problem(404, "NOT_FOUND")
        _authorize(c, scope, row["kind"], ids)
        status = row["state"]
        if (
            status == "queued"
            and c.exec_driver_sql(
                """SELECT 1 FROM core_task WHERE kind=? AND status='failed'
             AND json_extract(payload_json,'$.input.id')=?""",
                (TASK, rid),
            ).first()
        ):
            status = "failed"
        if download:
            if status != "ready":
                raise Problem(409, "INVALID_TRANSITION", "The file is not ready.")
            data = row["file_bytes"]
            sha = hashlib.sha256(data)
            if sha.hexdigest() != row["digest"]:
                raise Problem(409, "INVALID_TRANSITION", "The saved file failed verification.")
            ext = row["format"]
            # Verify the entire immutable BLOB before sending the first byte.
            # Iteration happens after the read transaction has closed.
            block = 64 * 1024
            return StreamingResponse(
                content=(data[i : i + block] for i in range(0, len(data), block)),
                media_type=MEDIA[ext],
                headers={
                    "Content-Length": str(len(data)),
                    "Content-Disposition": f'attachment; filename="synthetic-{row["kind"]}.{ext}"',
                    "X-Data-Origin": "synthetic",
                    "X-Content-SHA256": sha.hexdigest(),
                    "Content-Digest": "sha-256=:" + base64.b64encode(sha.digest()).decode() + ":",
                    "Cache-Control": "private, no-store",
                },
            )
        return ReportState(
            report_id=rid,
            run_id=row["run_id"],
            kind=row["kind"],
            format=row["format"],
            as_of=iso(row["as_of"]),
            state=status,
            digest=row["digest"] if status == "ready" else None,
            size=row["size"] if status == "ready" else None,
            error_code="RENDER_FAILED" if status == "failed" else None,
        )

    return _read(request, read)


@router.get("/reports/{id}")
@requires("pm.asset.read")
def report_status(request: Request, id: str, archive: str | None = None) -> ReportState:
    return _fetch(request, id, archive)


@router.get(
    "/reports/{id}/file",
    response_class=Response,
    responses={
        200: {
            "content": {
                t: {"schema": {"type": "string", "format": "binary"}}
                for t in ("application/pdf", "text/csv")
            },
            "headers": {
                key: {"schema": {"type": "string"}}
                for key in (
                    "Content-Disposition",
                    "X-Data-Origin",
                    "X-Content-SHA256",
                    "Content-Digest",
                    "Content-Length",
                )
            },
        }
    },
)
@requires("pm.asset.read")
def report_file(request: Request, id: str, archive: str | None = None) -> Response:
    return _fetch(request, id, archive, download=True)
