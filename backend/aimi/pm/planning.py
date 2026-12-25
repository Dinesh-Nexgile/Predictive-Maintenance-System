"""Planner-maintained constraints and supply. Only declared model fields enter SQL."""

from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Request, Response
from pydantic import Field, StringConstraints, ValidationError
from sqlalchemy.exc import IntegrityError

from aimi.core import commands, history, permissions
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, EDIT, Cursor, Limit, _read, requires
from aimi.core.wire import Input, Instant, LocalDate, Output, Page

from .equipment_api import now, routes, transact

router = routes("Planning inputs")
MANAGE = "pm.planning.manage"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Key = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^\S+$")]
Amount = Annotated[int, Field(ge=0, le=2**31 - 1)]
Count = Annotated[int, Field(ge=1, le=2**31 - 1)]


class Interval(Input):
    start_at: Instant
    end_at: Instant


class Window(Interval):
    asset_id: Key
    note: Text | None = None


class Downtime(Interval):
    asset_id: Key
    reason: Text


class Commitment(Interval):
    name: Text
    asset_group_id: Key
    asset_id: Key | None = None
    required_assets: Count


class Minimum(Input):
    asset_group_id: Key | None = None
    site_id: Key | None = None
    fleet_id: Key | None = None
    equipment_type_id: Key | None = None
    min_available: Amount
    from_date: LocalDate
    to_date: LocalDate | None = None


class Skill(Input):
    code: Text
    name: Text


class Part(Skill):
    lead_time_days: Amount | None = None
    lead_time_reliable: bool = False


class Stock(Input):
    site_id: Key
    part_id: Key
    on_hand: Amount


class Delivery(Input):
    site_id: Key
    part_id: Key
    quantity: Count
    expected_date: LocalDate
    received_at: Instant | None = None


class Crew(Input):
    site_id: Key
    skill_id: Key
    capacity_date: LocalDate
    capacity_min: Amount


class NamedRecord(Output):
    id: str
    version: int


class WindowView(Window, NamedRecord):
    pass


class DowntimeView(Downtime, NamedRecord):
    pass


class CommitmentView(Commitment, NamedRecord):
    pass


class MinimumView(Minimum, NamedRecord):
    pass


class PartView(Part, NamedRecord):
    pass


class SkillView(Skill, NamedRecord):
    pass


class DeliveryView(Delivery, NamedRecord):
    pass


class StockView(Stock, Output):
    as_of_at: Instant
    version: int


class CrewView(Crew, Output):
    version: int


PlanningView = WindowView | DowntimeView | CommitmentView | MinimumView
SupplyView = SkillView | PartView | StockView | DeliveryView | CrewView


class Versioned(Input):
    expected_version: Count | None = None


def match(request, body, version):
    commands.match(request, version)
    if body.expected_version is not None and body.expected_version != version:
        raise Problem(409, "VERSION_CONFLICT", current_version=version)


class PlanningEdit(Versioned):
    id: Key
    start_at: Instant | None = None
    end_at: Instant | None = None
    from_date: LocalDate | None = None
    to_date: LocalDate | None = None
    note: Text | None = None
    reason: Text | None = None
    name: Text | None = None
    min_available: Amount | None = None
    required_assets: Count | None = None


class ResourceEdit(Versioned):
    id: Key | None = None
    site_id: Key | None = None
    skill_id: Key | None = None
    part_id: Key | None = None
    capacity_date: LocalDate | None = None
    name: Text | None = None
    lead_time_days: Amount | None = None
    lead_time_reliable: bool | None = None
    on_hand: Amount | None = None
    capacity_min: Amount | None = None
    quantity: Count | None = None
    expected_date: LocalDate | None = None
    received_at: Instant | None = None


PlanningKind = Literal["windows", "downtime", "minimums", "commitments"]
SupplyKind = Literal["parts", "skills", "stock", "deliveries", "crew"]
TABLES = {
    "windows": ("pm_service_window", Window),
    "downtime": ("pm_downtime", Downtime),
    "minimums": ("pm_minimum_requirement", Minimum),
    "commitments": ("pm_commitment", Commitment),
    "parts": ("pm_part", Part),
    "skills": ("pm_skill", Skill),
    "stock": ("pm_part_stock", Stock),
    "deliveries": ("pm_part_delivery", Delivery),
    "crew": ("pm_crew_capacity", Crew),
}
KEYS = {"stock": ("site_id", "part_id"), "crew": ("site_id", "skill_id", "capacity_date")}
DIMENSIONS = ("asset_group_id", "site_id", "fleet_id", "equipment_type_id")


def invalid(field, message="Invalid or missing value."):
    raise Problem(422, "VALIDATION_FAILED", errors=[{"field": field, "message": message}])


def _key(resource, data):
    if resource not in KEYS:
        return data["id"]
    return commands.digest([data[k] for k in KEYS[resource]])


def _targets(c):
    """Group membership of each possible scope, including shared sites."""
    result = {}
    for row in c.exec_driver_sql(
        "SELECT id,site_id,asset_group_id,fleet_id,equipment_type_id FROM pm_asset"
    ).mappings():
        for column, value in row.items():
            if value is not None:
                result.setdefault((column, value), set()).add(row["asset_group_id"])
    return result


def _groups(data, targets):
    if data.get("asset_id"):
        return targets.get(("id", data["asset_id"]), set())
    for column in DIMENSIONS:
        if data.get(column):
            return targets.get((column, data[column]), set())
    # The catalogue has no site owner. Require complete scope to change common metadata.
    return {value for column, value in targets if column == "asset_group_id"}


def _view(c, resource, row):
    result = {k: iso(v) if k.endswith("_at") and v is not None else v for k, v in row.items()}
    if resource == "parts":
        result["lead_time_reliable"] = bool(result["lead_time_reliable"])
    if "version" not in row:
        result["version"] = c.exec_driver_sql(
            """SELECT 1+count(*) FROM core_audit_event WHERE object_type=? AND object_id=?
            AND action='planning.update'""",
            (resource, row["id"]),
        ).scalar()
    return result


def page(rows, limit, cursor, *, key=lambda r: r["id"]):
    """Use the stable id of the last delivered row, never a positional offset."""
    total = len(rows)
    if cursor:
        index = next((i for i, row in enumerate(rows) if key(row) == cursor), None)
        if index is None:
            raise Problem(404, "NOT_FOUND")
        rows = rows[index + 1 :]
    return {
        "total": total,
        "items": rows[:limit],
        "next_cursor": key(rows[limit - 1]) if len(rows) > limit else None,
    }


def listing(c, scope, resource, limit, cursor):
    table, _ = TABLES[resource]
    targets = _targets(c)
    order = ",".join(KEYS.get(resource, ("id",)))
    rows = []
    for row in c.exec_driver_sql(f"SELECT * FROM {table} ORDER BY {order}").mappings():
        groups = _groups(row, targets)
        if groups and (groups <= scope.groups or resource in ("parts", "skills")):
            rows.append(_view(c, resource, row))
    return page(rows, limit, cursor, key=lambda row: _key(resource, row))


def _validate(c, model, at):
    if isinstance(model, Interval) and model.end_at <= model.start_at:
        invalid("end_at", "End must be after start.")
    if isinstance(model, Minimum):
        if sum(getattr(model, k) is not None for k in DIMENSIONS) != 1:
            invalid("asset_group_id", "Choose exactly one minimum scope.")
        if model.to_date and model.to_date < model.from_date:
            invalid("to_date", "End must be on or after the first day.")
    if isinstance(model, Commitment) and model.asset_id:
        if model.required_assets != 1:
            invalid("required_assets", "A named asset can only cover one commitment place.")
        if not c.exec_driver_sql(
            "SELECT 1 FROM pm_asset WHERE id=? AND asset_group_id=?",
            (model.asset_id, model.asset_group_id),
        ).first():
            invalid("asset_id", "Choose an asset from the selected group.")
    if isinstance(model, Part) and model.lead_time_reliable and model.lead_time_days is None:
        invalid("lead_time_days", "Enter the reliable lead time.")
    if isinstance(model, Delivery) and model.received_at is not None and model.received_at > at:
        invalid("received_at", "Receipt cannot be in the future.")
    for key, table in (("part_id", "pm_part"), ("skill_id", "pm_skill")):
        if (
            hasattr(model, key)
            and not c.exec_driver_sql(
                f"SELECT 1 FROM {table} WHERE id=?", (getattr(model, key),)
            ).first()
        ):
            raise Problem(404, "NOT_FOUND")


def _receipt(c, model, at, ctx, groups):
    """Move a receipt into on-hand exactly once. Allocations still identify its source."""
    where = "WHERE site_id=? AND part_id=?"
    keys = (model.site_id, model.part_id)
    before = c.exec_driver_sql("SELECT * FROM pm_part_stock " + where, keys).mappings().first()
    c.exec_driver_sql(
        """INSERT INTO pm_part_stock(site_id,part_id,on_hand,as_of_at) VALUES(?,?,?,?)
        ON CONFLICT(site_id,part_id) DO UPDATE SET on_hand=on_hand+excluded.on_hand,
        as_of_at=excluded.as_of_at,version=version+1""",
        (*keys, model.quantity, at),
    )
    row = c.exec_driver_sql("SELECT * FROM pm_part_stock " + where, keys).mappings().one()
    for group in groups:
        history.record(
            c,
            ctx,
            "stock.receive",
            "stock",
            _key("stock", row),
            group=group,
            before=_view(c, "stock", before) if before else None,
            after=_view(c, "stock", row),
        )


def write(resource, body, request, response, *, edit=False):
    from .bookings import review

    table, model = TABLES[resource]
    data = body.model_dump(exclude_unset=True)
    keys = KEYS.get(resource, ("id",))
    where = " AND ".join(f"{column}=?" for column in keys)
    values = tuple(data.get(k) for k in keys)
    previous = None
    groups = set()

    def check(c, scope):
        nonlocal previous, groups
        if edit:
            if None in values:
                invalid(keys[values.index(None)])
            previous = (
                c.exec_driver_sql(f"SELECT * FROM {table} WHERE {where}", values).mappings().first()
            )
            if previous is None:
                raise Problem(404, "NOT_FOUND")
        elif type(body) is not model:
            invalid("body", "Use the fields for this resource.")
        groups = _groups(previous or data, _targets(c))
        if not groups or not groups <= scope.groups:
            raise Problem(404, "NOT_FOUND")
        if data.get("asset_id"):
            permissions.require_asset(c, scope, data["asset_id"])
        if data.get("asset_group_id") and data["asset_group_id"] not in scope.groups:
            raise Problem(404, "NOT_FOUND")

    def apply(c, ctx):
        at = now(c)
        before = _view(c, resource, previous) if previous else None
        if edit:
            match(request, body, before["version"])
            changes = {k: v for k, v in data.items() if k not in keys and k != "expected_version"}
            if not changes or any(
                k in changes for k in ("site_id", "part_id", "skill_id", "capacity_date", "id")
            ):
                invalid("body", "Supply changes to this record, keeping its owner and key.")
            if before.get("received_at") is not None:
                raise Problem(409, "INVALID_TRANSITION", "Receipt has already been recorded.")
            try:
                record = model.model_validate(
                    {**{k: before[k] for k in model.model_fields}, **changes}
                )
            except ValidationError as exc:
                invalid(exc.errors()[0]["loc"][0])
        else:
            record = body
        _validate(c, record, at)
        fields = {k: getattr(record, k) for k in model.model_fields}
        if resource == "stock":
            fields["as_of_at"] = at
        if not edit and resource not in KEYS:
            fields["id"] = str(uuid4())
        key = _key(resource, previous or fields)
        try:
            if edit:
                updates = ",".join(f"{column}=?" for column in fields)
                if "version" in previous:
                    updates += ",version=version+1"
                c.exec_driver_sql(
                    f"UPDATE {table} SET {updates} WHERE {where}", (*fields.values(), *values)
                )
            else:
                slots = ",".join("?" for k in fields)
                c.exec_driver_sql(
                    f"INSERT INTO {table} ({','.join(fields)}) VALUES({slots})",
                    tuple(fields.values()),
                )
        except IntegrityError:
            raise Problem(
                409, "INVALID_TRANSITION", "A record with that key already exists."
            ) from None
        if isinstance(record, Delivery) and record.received_at is not None:
            _receipt(c, record, at, ctx, groups)
        row = (
            c.exec_driver_sql(
                f"SELECT * FROM {table} WHERE {where}",
                values if edit else tuple(fields[k] for k in keys),
            )
            .mappings()
            .one()
        )
        after = _view(c, resource, row)
        if edit:
            after["version"] = before["version"] + 1
        for group in [None] if resource in ("parts", "skills") else groups:
            history.record(
                c,
                ctx,
                "planning.update" if edit else "planning.create",
                resource,
                key,
                group=group,
                before=before,
                after=after,
            )
        review(c, ctx, resource)
        return {"data_origin": "synthetic", **after}

    result = transact(request, {"input": data}, apply, created=not edit, preflight=check)
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.get("/planning/{resource}")
@requires(MANAGE)
def inputs(
    request: Request, resource: PlanningKind, limit: Limit = 50, cursor: Cursor = None
) -> Page[PlanningView]:
    return _read(request, lambda c, user, scope: listing(c, scope, resource, limit, cursor))


@router.post("/planning/{resource}", dependencies=CREATE, status_code=201)
@requires(MANAGE)
def create_input(
    request: Request,
    response: Response,
    resource: PlanningKind,
    body: Window | Downtime | Minimum | Commitment,
) -> PlanningView:
    return write(resource, body, request, response)


@router.patch("/planning/{resource}", dependencies=EDIT)
@requires(MANAGE)
def edit_input(
    request: Request, response: Response, resource: PlanningKind, body: PlanningEdit
) -> PlanningView:
    return write(resource, body, request, response, edit=True)
