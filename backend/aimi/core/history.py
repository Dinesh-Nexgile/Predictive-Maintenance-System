"""Append-only decisions, same-transaction change notices and scoped audit reads."""

import json
from dataclasses import dataclass
from uuid import uuid4

from fastapi import Request
from sqlalchemy.engine import Connection

from .clock import iso, now_ms, synthetic_ms
from .errors import Problem
from .identity_models import AuditPage, AuditView


@dataclass(frozen=True)
class Actor:
    uid: str | None
    roles: tuple[str, ...]
    at: int
    correlation_id: str
    address: str | None
    initiated_by: str | None = None


def actor(request: Request, at: int | None = None) -> Actor:
    return Actor(
        getattr(request.state, "user_id", None),
        getattr(request.state, "roles", ()),
        now_ms() if at is None else at,
        request.state.correlation_id,
        request.client.host if request.client else None,
        getattr(request.state, "initiated_by", None),
    )


def system() -> Actor:
    return Actor(None, ("system",), now_ms(), str(uuid4()), None)


def required_reason(value: str | None) -> str:
    if not value or not value.strip():
        raise Problem(
            422, "REASON_REQUIRED", errors=[{"field": "reason", "message": "Provide a reason."}]
        )
    return value.strip()


def log_security(request: Request, action: str) -> None:
    from .logs import event

    event(
        action,
        correlation_id=request.state.correlation_id,
        user_id=getattr(request.state, "user_id", None),
        route=request.scope["route"].path,
        result=action,
    )


def _snapshot(ctx: Actor, data: dict) -> str:
    # Audit callers pass explicit, public projections. Fail closed on accidental
    # requests, raw database rows, or embedded secrets.
    def validate(value):
        if isinstance(value, dict):
            for name, item in value.items():
                normalized = name.lower()
                if normalized != "must_change_password" and any(
                    key in normalized for key in ("password", "csrf", "secret", "cookie", "token")
                ):
                    raise ValueError("Credential field in audit projection.")
                validate(item)
        elif isinstance(value, (tuple, list)):
            for item in value:
                validate(item)

    validate(data)
    return json.dumps(
        {**data, "actor_roles": list(ctx.roles), "initiated_by": ctx.initiated_by},
        allow_nan=False,
        sort_keys=True,
        ensure_ascii=False,
    )


def record(
    c: Connection,
    ctx: Actor,
    action: str,
    object_type: str,
    object_id: str,
    *,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
    require_reason: bool = False,
    group: str | None = None,
    notify: bool = True,
) -> None:
    """Never open a second transaction. Call once per separately projected group."""
    if require_reason or action in {"role.revoke", "setting.update", "model.activate"}:
        reason = required_reason(reason)
    c.exec_driver_sql(
        """INSERT INTO core_audit_event
           (occurred_at,synthetic_at,actor_user_id,action,object_type,object_id,asset_group_id,
            reason,previous_json,new_json,correlation_id,client_address)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            ctx.at,
            synthetic_ms(c),
            ctx.uid,
            action,
            object_type,
            object_id,
            group,
            reason,
            _snapshot(ctx, before) if before is not None else None,
            _snapshot(ctx, after or {}),
            ctx.correlation_id,
            ctx.address,
        ),
    )
    if notify:
        c.exec_driver_sql(
            "INSERT INTO core_change_event (occurred_at,topic,object_id,asset_group_id) VALUES (?,?,?,?)",
            (ctx.at, object_type, object_id, group),
        )


def record_groups(
    c: Connection,
    ctx: Actor,
    scope,
    action: str,
    kind: str,
    key: str,
    projections: dict[str, tuple[dict, dict]],
    **options,
) -> None:
    """Never duplicate a combined, cross-group payload into scoped history."""
    scope.require_all(projections)
    for group, (previous, new) in projections.items():
        record(c, ctx, action, kind, key, group=group, before=previous, after=new, **options)


def search(
    c: Connection,
    scope,
    *,
    actor: str | None,
    action: str | None,
    limit: int,
    cursor: str | None,
    asset: str | None = None,
    job: str | None = None,
    related_objects: dict | None = None,
    decisions_only: bool = False,
) -> AuditPage:
    if scope.permission == "pm.history.read":
        clauses = ["e.asset_group_id IN (SELECT value FROM json_each(?))"]
        values = [scope.group_json]
    elif scope.permission == "core.audit.read":
        clauses, values = ["1"], []
    else:
        raise Problem(403, "PERMISSION_DENIED")
    if decisions_only:
        clauses.append("""e.object_type NOT IN ('feed', 'scenario', 'report')
            AND e.action NOT IN ('assessment.publish', 'forecast.issue', 'equipment.import',
                'recommendation.issue', 'alert.reassessed')""")
    if actor:
        clauses.append("(e.actor_user_id=? OR u.username=?)")
        values.extend([actor, actor])
    if action:
        clauses.append("instr(lower(e.action),lower(?))>0")
        values.append(action)
    for name, value in (("asset", asset), ("job", job)):
        if value:
            clauses.append(f"""((e.object_type=? AND e.object_id=?)
                OR json_extract(e.new_json,'$.{name}_id')=?
                OR json_extract(e.previous_json,'$.{name}_id')=?
                OR EXISTS (SELECT 1 FROM json_each(?) related
                    WHERE json_extract(related.value, '$[0]') = e.object_type
                      AND json_extract(related.value, '$[1]') = e.object_id))""")
            objects = (related_objects or {}).get(name, [])
            values.extend([name, value, value, value, json.dumps(objects)])
    source = " FROM core_audit_event e LEFT JOIN core_user u ON e.actor_user_id=u.id WHERE "
    source += " AND ".join(clauses)
    total = c.exec_driver_sql("SELECT count(*)" + source, tuple(values)).scalar_one()
    if cursor is not None:
        if (
            len(cursor) > 19
            or not cursor.isascii()
            or not cursor.isdigit()
            or not 0 < int(cursor) < 2**63
        ):
            raise Problem(422, "VALIDATION_FAILED", "Invalid history cursor.")
        source += " AND e.seq<?"
        values.append(int(cursor))
    rows = (
        c.exec_driver_sql(
            "SELECT e.*,u.username AS actor" + source + " ORDER BY e.seq DESC LIMIT ?",
            (*values, limit + 1),
        )
        .mappings()
        .all()
    )
    items = []
    for row in rows[:limit]:
        data = dict(row)
        for old, new in (("previous_json", "previous"), ("new_json", "new")):
            value = json.loads(data.pop(old) or "null")
            data[new] = value if value is None or isinstance(value, dict) else {"value": value}
        for key in ("occurred_at", "synthetic_at"):
            if data[key] is not None:
                data[key] = iso(data[key])
        items.append(AuditView(**data))
    return AuditPage(
        items=items, total=total, next_cursor=str(items[-1].seq) if len(rows) > limit else None
    )
