"""P1 role migration and permission-specific SQL query boundaries."""

import json
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy.engine import Connection

from . import history
from .errors import Problem

READ = {"pm.asset.read", "pm.history.read", "pm.model.read"}
INGEST = {"pm.reading.ingest", "pm.availability.record"}
GLOBAL = {"PLATFORM_ADMIN", "SECURITY_AUDITOR"}
MATRIX = {
    "PLATFORM_ADMIN": {
        "core.user.manage",
        "core.role.manage",
        "core.config.manage",
        "pm.master.manage",
        "pm.model.read",
        "pm.model.activate",
        "pm.feed.reset",
    },
    "SECURITY_AUDITOR": {"core.audit.read"},
    "PM_LEADER": READ,
    "PM_REVIEWER": READ,
    "PM_TECHNICIAN": READ | {"pm.job.execute"},
    "PM_PLANNER": READ
    | INGEST
    | {
        "pm.alert.manage",
        "pm.action.approve",
        "pm.schedule.confirm",
        "pm.planning.manage",
        "pm.cost.adjust",
        "pm.plan.edit",
        "pm.finding.manage",
        "pm.review.record",
        "pm.feed.control",
    },
    "INGEST_SERVICE": INGEST | {"pm.feed.run"},
}
SEED_REVISION = "P1-v3.2"
OUTSIDE = "A constraint outside your scope applies."


def kind(role: str) -> str:
    return "global" if role in GLOBAL else "asset_group"


def _permission_delta(c: Connection):
    expected = {(r, p) for r, items in MATRIX.items() for p in items}
    current = {
        tuple(x)
        for x in c.exec_driver_sql("SELECT role_code,permission_code FROM core_role_permission")
    }
    role_types = dict(c.exec_driver_sql("SELECT code,scope_kind FROM core_role").all())
    changed = {r for r in MATRIX if role_types.get(r) != kind(r)}
    changed.update(r for r, _ in expected ^ current)
    return changed, current, expected


def permissions_need_refresh(c: Connection) -> bool:
    return bool(_permission_delta(c)[0])


def seed_permissions(c: Connection) -> bool:
    """Called under the migration or seed lock. Retain assignment and audit history."""
    changed, current, expected = _permission_delta(c)
    if not changed:
        return False
    ctx = history.system()
    for role in sorted(changed.intersection(MATRIX)):
        c.exec_driver_sql(
            """INSERT INTO core_role (code,name,scope_kind) VALUES (?,?,?)
               ON CONFLICT(code) DO UPDATE SET scope_kind=excluded.scope_kind""",
            (role, role.replace("_", " ").title(), kind(role)),
        )
    for role, permission in sorted(current - expected):
        c.exec_driver_sql(
            "DELETE FROM core_role_permission WHERE role_code=? AND permission_code=?",
            (role, permission),
        )
    for role, permission in sorted(expected - current):
        c.exec_driver_sql(
            "INSERT OR IGNORE INTO core_permission VALUES (?,?)",
            (permission, permission.replace(".", " ")),
        )
        c.exec_driver_sql("INSERT INTO core_role_permission VALUES (?,?)", (role, permission))
    c.exec_driver_sql(
        """UPDATE core_session SET revoked_at=? WHERE revoked_at IS NULL AND user_id IN
           (SELECT user_id FROM core_role_assignment
              WHERE revoked_at IS NULL AND role_code IN (SELECT value FROM json_each(?)))""",
        (ctx.at, json.dumps(sorted(changed))),
    )
    history.record(
        c,
        ctx,
        "role.seed",
        "permission",
        SEED_REVISION,
        before={"removed": sorted(current - expected)},
        after={"added": sorted(expected - current), "roles": sorted(changed)},
    )
    return True


def roles_for(c: Connection, uid: str) -> tuple[str, ...]:
    return tuple(
        c.exec_driver_sql(
            """SELECT DISTINCT role_code FROM core_role_assignment
           WHERE revoked_at IS NULL AND user_id=? ORDER BY role_code""",
            (uid,),
        ).scalars()
    )


def scopes_for(c: Connection, uid: str) -> dict[str, list[str]]:
    result: dict[str, set[str]] = {}
    rows = c.exec_driver_sql(
        """SELECT a.role_code,r.scope_kind,p.permission_code,a.asset_group_id
           FROM core_role_assignment a
           JOIN core_user u ON u.id=a.user_id AND u.status='active'
           JOIN core_role r ON r.code=a.role_code
           JOIN core_role_permission p ON p.role_code=r.code
           WHERE a.user_id=? AND a.revoked_at IS NULL""",
        (uid,),
    )
    for role, scope_kind, permission, group in rows:
        # Fail closed on legacy, malformed or extra unreviewed grants.
        if permission not in MATRIX.get(role, ()) or scope_kind != kind(role):
            continue
        if (scope_kind == "global") != (group is None):
            continue
        groups = result.setdefault(permission, set())
        if group is not None:
            groups.add(group)
    return {permission: sorted(groups) for permission, groups in result.items()}


@dataclass(frozen=True)
class AccessScope:
    user_id: str
    permission: str
    groups: frozenset[str]

    @property
    def group_json(self) -> str:
        return json.dumps(sorted(self.groups))

    def require_all(self, groups) -> None:
        affected = set(groups)
        if not affected or not self.groups.issuperset(affected):
            raise Problem(403, "PERMISSION_DENIED")


def require(c: Connection, user_id: str, permission: str) -> AccessScope:
    grants = scopes_for(c, user_id)
    if permission not in grants:
        raise Problem(403, "PERMISSION_DENIED")
    return AccessScope(user_id, permission, frozenset(grants[permission]))


def require_run(c: Connection, uid: str, groups, *, reset: bool = False) -> AccessScope:
    """Only administrative reset bypasses the planner's complete-run check."""
    if reset and "pm.feed.reset" in scopes_for(c, uid):
        return require(c, uid, "pm.feed.reset")
    scope = require(c, uid, "pm.feed.control")
    scope.require_all(groups)
    return scope


# Use this inner selection for every downstream aggregate and join.
SCOPED_ASSETS = """SELECT id,asset_group_id FROM pm_asset
                    WHERE asset_group_id IN (SELECT value FROM json_each(?))"""


def asset_ids(c: Connection, scope: AccessScope) -> list[str]:
    if scope.permission != "pm.asset.read":
        raise Problem(403, "PERMISSION_DENIED")
    return list(c.exec_driver_sql(SCOPED_ASSETS + " ORDER BY id", (scope.group_json,)).scalars())


def require_asset(c: Connection, scope: AccessScope, asset_id: str) -> str:
    group = c.exec_driver_sql(
        SCOPED_ASSETS + " AND id=?", (scope.group_json, asset_id)
    ).scalar_one_or_none()
    if group is None:
        raise Problem(404, "NOT_FOUND")
    return asset_id


def require_assignment(c: Connection, scope: AccessScope, job_id: str) -> None:
    if scope.permission != "pm.job.execute":
        raise Problem(403, "PERMISSION_DENIED")
    job = c.exec_driver_sql(
        f"""SELECT j.technician_user_id FROM pm_job j
            JOIN ({SCOPED_ASSETS}) a ON a.id=j.asset_id WHERE j.id=?""",
        (scope.group_json, job_id),
    ).first()
    if job is None:
        raise Problem(404, "NOT_FOUND")
    if job[0] != scope.user_id:
        raise Problem(403, "NOT_ASSIGNED")


def outside_constraint(applies: bool) -> str | None:
    return OUTSIDE if applies else None


def _role_change(c: Connection, ctx: history.Actor, uid: str, *, initial: bool = False) -> None:
    from .auth import revoke

    # Initial assignments are part of creating version 1 of a new user.
    # Always revoke, including grants made outside the HTTP handlers.
    revoke(c, uid, ctx.at)
    if not initial:
        c.exec_driver_sql("UPDATE core_user SET version=version+1 WHERE id=?", (uid,))


def grant(
    c: Connection, ctx: history.Actor, uid: str, role: str, group: str | None, *, initial=False
) -> str:
    stored_kind = c.exec_driver_sql(
        "SELECT scope_kind FROM core_role WHERE code=?", (role,)
    ).scalar()
    if role not in MATRIX or stored_kind != kind(role) or (role in GLOBAL) != (group is None):
        raise Problem(
            422,
            "VALIDATION_FAILED",
            "Choose the scope required by this role.",
            errors=[{"field": "asset_group_id", "message": "Check the role and group."}],
        )
    if (
        group is not None
        and not c.exec_driver_sql("SELECT 1 FROM pm_asset_group WHERE id=?", (group,)).scalar()
    ):
        raise Problem(404, "NOT_FOUND")
    if c.exec_driver_sql(
        """SELECT 1 FROM core_role_assignment WHERE user_id=? AND role_code=?
           AND asset_group_id IS ? AND revoked_at IS NULL""",
        (uid, role, group),
    ).scalar():
        raise Problem(409, "INVALID_TRANSITION", "This role is already assigned.")
    key = str(uuid4())
    c.exec_driver_sql(
        """INSERT INTO core_role_assignment
           (id,user_id,role_code,asset_group_id,granted_by,granted_at) VALUES (?,?,?,?,?,?)""",
        (key, uid, role, group, ctx.uid, ctx.at),
    )
    _role_change(c, ctx, uid, initial=initial)
    history.record(
        c,
        ctx,
        "role.grant",
        "assignment",
        key,
        after={"role_code": role, "asset_group_id": group, "user_id": uid},
    )
    return key


def revoke_assignment(c: Connection, ctx: history.Actor, assignment_id: str, reason: str) -> str:
    reason = history.required_reason(reason)
    row = (
        c.exec_driver_sql(
            """SELECT user_id,role_code,asset_group_id FROM core_role_assignment
           WHERE id=? AND revoked_at IS NULL""",
            (assignment_id,),
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise Problem(404, "NOT_FOUND")
    c.exec_driver_sql(
        """UPDATE core_role_assignment SET revoked_at=?,revoked_by=?,revoke_reason=?
           WHERE id=?""",
        (ctx.at, ctx.uid, reason, assignment_id),
    )
    _role_change(c, ctx, row["user_id"])
    history.record(
        c,
        ctx,
        "role.revoke",
        "assignment",
        assignment_id,
        before=dict(row),
        after={"revoked": True},
        reason=reason,
    )
    return row["user_id"]
