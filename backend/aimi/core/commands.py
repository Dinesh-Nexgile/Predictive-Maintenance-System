"""Replay helpers run inside the caller's authorized, short write transaction."""

import hashlib
import json
from collections.abc import Callable

from fastapi import Request
from sqlalchemy import Connection

from .clock import now_ms
from .errors import Problem

DAY_MS = 86_400_000


def digest(data) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def match(request: Request, current_version: int) -> None:
    if request.headers.get("if-match") != f'"{current_version}"':
        raise Problem(409, "VERSION_CONFLICT", current_version=current_version)


def execute(
    conn: Connection,
    request: Request,
    user_id: str,
    payload_dict: dict,
    action: Callable[[], dict],
    *,
    status: int = 200,
    run_id: str | None = None,
    namespace_run_id: str | None = None,
    expected_version: int | None = None,
    permanent_lookup=None,
) -> dict:
    """The action includes If-Match checks, writes, audit and change notifications.

    Resolve authorization and scope in this transaction *before* calling. A permanent
    lookup must check its own content digest for the immutable batch/action ledger.
    """
    route = request.url.path.rstrip("/")
    key = request.headers.get("idempotency-key")
    is_pm = route.startswith("/api/v1/pm/")
    if is_pm and not key or key is not None and (not key.strip() or len(key) > 200):
        raise Problem(422, "VALIDATION_FAILED", "Provide a valid Idempotency-Key.")
    if not user_id:
        raise Problem(401, "SESSION_EXPIRED")
    current = None
    if namespace_run_id is not None and (
        run_id is not None
        or namespace_run_id
        != conn.exec_driver_sql("SELECT id FROM demo_run WHERE singleton=1").scalar()
    ):
        raise Problem(409, "VERSION_CONFLICT")
    if run_id is not None:
        current = conn.exec_driver_sql("SELECT id, version FROM demo_run WHERE singleton=1").first()
        if (
            not current
            or current.id != run_id
            or type(expected_version) is not int
            or expected_version < 1
        ):
            raise Problem(409, "VERSION_CONFLICT")
    elif expected_version is not None:
        raise Problem(422, "VALIDATION_FAILED")
    now = now_ms()
    if key:
        namespace = digest(
            [user_id, request.method, route, run_id or namespace_run_id or "bootstrap", key]
        )
        fingerprint = digest(
            [
                payload_dict,
                sorted(request.query_params.multi_items()),
                expected_version,
                request.headers.get("if-match"),
            ]
        )
        old = conn.exec_driver_sql(
            "SELECT * FROM core_idempotency WHERE user_id=? AND key=?", (user_id, namespace)
        ).first()
        if old and old.created_at > now - DAY_MS:
            if old.request_hash != fingerprint:
                raise Problem(409, "IDEMPOTENCY_MISMATCH")
            request.state.replay_status = old.response_status
            request.state.command_status = old.response_status
            return json.loads(old.response_json)
        if old:
            conn.exec_driver_sql(
                "DELETE FROM core_idempotency WHERE user_id=? AND key=?", (user_id, namespace)
            )
        if permanent_lookup:
            committed = permanent_lookup(conn, fingerprint)
            if committed is not None:
                return committed
    if current and current.version != expected_version:
        raise Problem(409, "VERSION_CONFLICT", current_version=current.version)
    # In-process supervised clients can fence a dispatch and atomically checkpoint
    # the result. This hook cannot grant permissions or bypass normal validation.
    state = getattr(getattr(request, "scope", {}).get("app"), "state", None)
    guard = getattr(state, "command_guard", None) if is_pm else None
    committed = guard(conn, request, user_id, key) if guard else None
    result = action()
    if committed:
        committed(result)
    request.state.command_status = status
    if key:
        conn.exec_driver_sql(
            "INSERT INTO core_idempotency(user_id,key,request_hash,response_status,response_json,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (user_id, namespace, fingerprint, status, json.dumps(result, allow_nan=False), now),
        )
    return result
