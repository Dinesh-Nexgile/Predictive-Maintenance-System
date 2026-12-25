"""Master records. Resource and column names are taken only from the public allowlist."""

import json
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Request, Response
from sqlalchemy.exc import IntegrityError

from aimi.core import commands, history
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, EDIT, Cursor, Limit, _read, requires

from . import runs
from .assets_models import MasterCreate, MasterEdit, MasterPage, MasterRow
from .equipment_api import routes, transact

router = routes("Equipment master")
RESOURCES = {
    "sites": "pm_site",
    "fleets": "pm_fleet",
    "equipment_types": "pm_equipment_type",
    "groups": "pm_asset_group",
    "reporting_groups": "pm_reporting_group",
    "assets": "pm_asset",
    "component_types": "pm_component_type",
    "components": "pm_component",
    "signal_types": "pm_signal_type",
    "signals": "pm_component_signal",
    "conditions": "pm_operating_condition",
    "rules": "pm_freshness_rule",
    "expected_bands": "pm_expected_profile",
    "thresholds": "pm_maintenance_threshold",
}
PRIVATE = {"id", "version", "data_origin", "installed_at", "trend_start_at", "last_contact_at"}


def table(resource):
    if resource not in RESOURCES:
        raise Problem(404, "NOT_FOUND")
    return RESOURCES[resource]


def resolve(c, resource: str, code: str) -> str:
    target = table(resource)
    column = "tag" if resource == "assets" else "code"
    if resource in {"components", "signals", "rules", "expected_bands", "thresholds"}:
        raise Problem(404, "NOT_FOUND")
    result = c.exec_driver_sql(f"SELECT id FROM {target} WHERE {column}=?", (code,)).scalar()
    if result is None:
        raise Problem(404, "NOT_FOUND")
    return result


def _fields(c, target):
    resources = {v: k for k, v in RESOURCES.items()}
    refs = {r[3]: resources[r[2]] for r in c.exec_driver_sql(f"PRAGMA foreign_key_list({target})")}
    fields = []
    for column in c.exec_driver_sql(f"PRAGMA table_info({target})"):
        _, name, kind, required, default, _ = column
        if name in PRIVATE:
            continue
        wire = "reference" if name in refs else "json" if name.endswith("_json") else kind.lower()
        fields.append(
            {
                "name": name,
                "type": wire,
                "required": bool(required and default is None),
                "resource": refs.get(name),
                "choices": ["above", "below"] if name == "direction" else [],
            }
        )
    return fields


def _in_use(c, target, key):
    # SQLite maintains the complete inbound FK list. Never infer that an unrecognized
    # dependent (e.g. a future workflow) makes a destructive edit safe.
    sql = """SELECT DISTINCT m.name,f."from" FROM sqlite_schema m,pragma_foreign_key_list(m.name) f
             WHERE m.type='table' AND f."table"=?
             AND m.name NOT IN ('core_audit_event','core_change_event')"""
    for source, column in c.exec_driver_sql(sql, (target,)):
        if c.exec_driver_sql(
            f'SELECT 1 FROM "{source}" WHERE "{column}"=? LIMIT 1', (key,)
        ).first():
            return True
    return False


def _frozen(c, resource, row):
    if resource in {"expected_bands", "thresholds"}:
        return bool(
            c.exec_driver_sql(
                """SELECT 1 FROM demo_profile WHERE type_id=?
            AND revision=? UNION ALL SELECT 1 FROM pm_component m
            JOIN pm_component_signal s ON s.component_id=m.id
            JOIN pm_observation o ON o.component_signal_id=s.id
            WHERE m.component_type_id=? AND s.signal_type_id=? LIMIT 1""",
                (
                    row["component_type_id"],
                    row.get("version_no", 1),
                    row["component_type_id"],
                    row["signal_type_id"],
                ),
            ).first()
        )
    if resource == "rules":
        return bool(
            c.exec_driver_sql(
                """SELECT 1 FROM pm_component_signal s
            JOIN pm_component m ON m.id=s.component_id JOIN pm_asset a ON a.id=m.asset_id
            JOIN demo_profile d ON d.type_id=m.component_type_id
            WHERE (? IS NULL OR s.signal_type_id=?) AND (? IS NULL OR a.asset_class=?) LIMIT 1""",
                (row.get("signal_type_id"),) * 2 + (row.get("asset_class"),) * 2,
            ).first()
        )
    if resource == "components":
        return bool(
            c.exec_driver_sql(
                """SELECT 1 FROM demo_profile WHERE type_id=?
                UNION ALL SELECT 1 FROM demo_run r, json_each(r.manifest_json,'$.components') component
                WHERE json_extract(component.value,'$.asset_id')=? LIMIT 1""",
                (row["component_type_id"], row["asset_id"]),
            ).first()
        )
    if resource == "signals":
        return bool(
            c.exec_driver_sql(
                """SELECT 1 FROM pm_component m JOIN demo_profile d
            ON d.type_id=m.component_type_id WHERE m.id=?""",
                (row["component_id"],),
            ).first()
        )
    return False


def _row(c, resource, row):
    key = row["id"]
    version = (
        row.get("version")
        or c.exec_driver_sql(
            """SELECT 1+count(*) FROM core_audit_event
        WHERE object_type=? AND object_id=? AND action='master.update'""",
            (resource, key),
        ).scalar()
    )
    values = {
        k: json.loads(v) if k.endswith("_json") else v for k, v in row.items() if k not in PRIVATE
    }
    frozen = _frozen(c, resource, row) or _in_use(c, table(resource), key)
    return {
        "data_origin": "synthetic",
        "id": key,
        "version": version,
        "values": values,
        "frozen": frozen,
    }


def _invalid(field):
    raise Problem(
        422, "VALIDATION_FAILED", errors=[{"field": field, "message": "Invalid or missing value."}]
    )


def _validate(c, resource, values, supplied):
    columns = {f["name"]: f for f in _fields(c, table(resource))}
    if supplied.keys() - columns.keys():
        _invalid("values")
    for name, field in columns.items():
        value = values.get(name)
        kind = field["type"]
        if value is None:
            if field["required"]:
                _invalid(name)
            continue
        if kind in ("text", "reference"):
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 256
                or "\x00" in value
            ):
                _invalid(name)
            if (
                kind == "reference"
                and not c.exec_driver_sql(
                    f"SELECT 1 FROM {table(field['resource'])} WHERE id=?", (value,)
                ).first()
            ):
                _invalid(name)
        elif kind == "integer":
            if (
                type(value) is not int
                or not -(2**63) <= value < 2**63
                or (name == "version_no" and value < 1)
            ):
                _invalid(name)
        elif kind == "real":
            if type(value) not in (int, float) or not -1e100 <= value <= 1e100:
                _invalid(name)
        elif kind == "json" and (
            not isinstance(value, dict)
            or not value
            or any(
                any(
                    word in key.lower()
                    for word in ("password", "token", "cookie", "secret", "csrf")
                )
                or not key
                or type(v) not in (str, float, int, bool)
                for key, v in value.items()
            )
        ):
            _invalid(name)
    if resource == "sites":
        try:
            ZoneInfo(values["timezone"])
        except ZoneInfoNotFoundError, ValueError:
            _invalid("timezone")
    if resource == "assets":
        site = c.exec_driver_sql(
            "SELECT site_id FROM pm_reporting_group WHERE id=?", (values["reporting_group_id"],)
        ).scalar()
        if site != values["site_id"]:
            _invalid("reporting_group_id")
    if resource in ("thresholds", "expected_bands"):
        key = (
            values["component_type_id"],
            values["signal_type_id"],
            values["operating_condition_id"],
            values.get("version_no", 1),
        )
        where = " WHERE component_type_id=? AND signal_type_id=? AND operating_condition_id=? AND version_no=?"
        band = (
            values
            if resource == "expected_bands"
            else c.exec_driver_sql("SELECT * FROM pm_expected_profile" + where, key)
            .mappings()
            .first()
        )
        threshold = (
            values
            if resource == "thresholds"
            else c.exec_driver_sql("SELECT * FROM pm_maintenance_threshold" + where, key)
            .mappings()
            .first()
        )
        if not band or band["expected_high"] <= band["expected_low"]:
            _invalid("expected_high")
        if threshold and not (
            threshold["threshold"] > band["expected_high"]
            if threshold["direction"] == "above"
            else threshold["threshold"] < band["expected_low"]
        ):
            _invalid("threshold")
    if resource == "rules" and (
        values.get("max_age_min", 0) <= 0
        or not (values.get("asset_class") or values.get("signal_type_id"))
    ):
        _invalid("max_age_min")
    if _frozen(c, resource, values):
        raise Problem(409, "INVALID_TRANSITION", "Publish a new configuration revision.")


def _parent(c, resource, key, values):
    if resource == "assets":
        return key, values["asset_group_id"]
    if resource == "components":
        aid = values["asset_id"]
    elif resource == "signals":
        aid = c.exec_driver_sql(
            "SELECT asset_id FROM pm_component WHERE id=?", (values["component_id"],)
        ).scalar_one()
    else:
        return None
    group = c.exec_driver_sql("SELECT asset_group_id FROM pm_asset WHERE id=?", (aid,)).scalar_one()
    return aid, group


def _change(c, ctx, request, resource, body):
    target = table(resource)
    before = None
    update = isinstance(body, MasterEdit)
    key = body.id if update else str(uuid4())
    get = f"SELECT * FROM {target} WHERE id=?"
    if update:
        row = c.exec_driver_sql(get, (key,)).mappings().first()
        if not row:
            raise Problem(404, "NOT_FOUND")
        before = _row(c, resource, row)
        commands.match(request, before["version"])
        if before["frozen"]:
            raise Problem(
                409, "INVALID_TRANSITION", "Referenced or frozen records cannot be changed."
            )
    combined = {**(before["values"] if before else {}), **body.values}
    _validate(c, resource, combined, body.values)
    params = {k: json.dumps(v) if k.endswith("_json") else v for k, v in body.values.items()}
    try:
        if update:
            pairs = ",".join(f"{name}=?" for name in params)
            if resource == "assets":
                pairs += ",version=version+1"
            c.exec_driver_sql(f"UPDATE {target} SET {pairs} WHERE id=?", (*params.values(), key))
        else:
            c.exec_driver_sql(
                f"INSERT INTO {target}(id,{','.join(params)}) VALUES (?{',?' * len(params)})",
                (key, *params.values()),
            )
    except IntegrityError:
        raise Problem(
            422, "VALIDATION_FAILED", "Check uniqueness, references and allowed values."
        ) from None
    parent = _parent(c, resource, key, combined)
    previous = _parent(c, resource, key, before["values"]) if before else None
    group = parent[1] if parent else key if resource == "groups" else None
    history.record(
        c,
        ctx,
        "master.update" if update else "master.create",
        resource,
        key,
        group=group,
        before=before and before["values"],
        after=combined,
        notify=parent is None,
    )
    # Preserve the actual resource in the audit log. Operational screens
    # subscribe to the affected asset, including edits to a child record.
    if parent:
        runs.notice(c, "asset", parent[0], [parent[1]])
        if previous and previous != parent:
            # Refresh the former scope without exposing the new parent or group.
            runs.notice(c, "condition", previous[1], [previous[1]])
    return _row(c, resource, c.exec_driver_sql(get, (key,)).mappings().one())


@router.get("/master/{resource}")
@requires("pm.master.manage")
def master(resource: str, request: Request, limit: Limit = 50, cursor: Cursor = None) -> MasterPage:
    def select(c, user, scope):
        target = table(resource)
        items = (
            c.exec_driver_sql(
                f"SELECT * FROM {target} WHERE id>? ORDER BY id LIMIT ?", (cursor or "", limit + 1)
            )
            .mappings()
            .all()
        )
        return {
            "items": [_row(c, resource, r) for r in items[:limit]],
            "fields": _fields(c, target),
            "total": c.exec_driver_sql(f"SELECT count(*) FROM {target}").scalar(),
            "next_cursor": items[limit - 1]["id"] if len(items) > limit else None,
        }

    return _read(request, select)


def _write(resource, request, response, body):
    result = transact(
        request,
        body.model_dump(),
        lambda c, ctx: _change(c, ctx, request, resource, body),
        created=not isinstance(body, MasterEdit),
    )
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.post("/master/{resource}", dependencies=CREATE, status_code=201)
@requires("pm.master.manage")
def create_master(
    resource: str, body: MasterCreate, request: Request, response: Response
) -> MasterRow:
    return _write(resource, request, response, body)


@router.patch("/master/{resource}", dependencies=EDIT)
@requires("pm.master.manage")
def edit_master(resource: str, body: MasterEdit, request: Request, response: Response) -> MasterRow:
    return _write(resource, request, response, body)
