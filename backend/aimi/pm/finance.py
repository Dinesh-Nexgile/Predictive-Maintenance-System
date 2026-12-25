"""Scoped, version-pinned cost inputs and observed versus projected comparisons."""

import json
from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Request
from pydantic import Field, model_validator

from aimi.core import history, permissions
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, _read, requires
from aimi.core.wire import Input, LocalDate, Output

from . import costs, readiness
from .equipment_api import now, routes, transact

router = routes("Maintenance costs")
Amount = Annotated[int, Field(ge=0, le=10**12)]
Minutes = Annotated[int, Field(ge=0, le=525600)]
Name = Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")]


class Projected(Input):
    labour_min: Minutes | None = None
    parts_minor: Amount | None = None
    other_minor: Amount | None = None


class Assumption(Projected):
    name: Name
    group_id: Name
    equipment_type_id: Name
    alternative: Literal["fixed_interval", "breakdown"]
    interval_days: int | None = Field(default=None, gt=0, le=36500)
    downtime_min: Minutes
    labour_rate_minor: Amount | None = None
    hourly_downtime_minor: Amount | None = None
    currency: Literal["INR"]
    projected: Projected = Field(default_factory=Projected)
    reason: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    prior_id: Name | None = None

    @model_validator(mode="after")
    def validate_period(self):
        if (self.alternative == "fixed_interval") != (self.interval_days is not None):
            raise ValueError("Only fixed intervals require a positive number of days")
        return self


class CostVersion(Assumption, Output):
    id: str
    created_at: str
    version_no: int


class CostRequest(Input):
    asset_ids: list[Name] = Field(min_length=1, max_length=200)
    assumption_set_id: Name
    from_date: LocalDate
    to_date: LocalDate
    save: bool = False


class CostResult(Output):
    id: str | None
    scope: dict
    assumptions: CostVersion
    as_of: str
    result: dict


class CostLibrary(Output):
    items: list[CostVersion]
    assets: list[dict]


class Comparisons(Output):
    items: list[CostResult]


def _members(c, scope):
    return [
        dict(r)
        for r in c.exec_driver_sql(
            """SELECT a.id,a.tag,a.equipment_type_id,a.asset_group_id AS group_id,
          g.name AS group_name,t.name AS equipment_type,s.timezone FROM pm_asset a
          JOIN pm_asset_group g ON a.asset_group_id=g.id JOIN pm_site s ON a.site_id=s.id
          JOIN pm_equipment_type t ON t.id=a.equipment_type_id WHERE a.in_scope=1
          AND a.asset_group_id IN (SELECT value FROM json_each(?)) ORDER BY a.tag""",
            (scope.group_json,),
        ).mappings()
    ]


def _version(row):
    extra = json.loads(row["other_json"])
    return CostVersion(
        **{
            **{k: v for k, v in row.items() if k not in ("created_by", "other_json")},
            **extra,
            "created_at": iso(row["created_at"]),
        }
    )


def _versions(c, scope):
    return [
        _version(r)
        for r in c.exec_driver_sql(
            """SELECT * FROM pm_cost_assumption_set
        WHERE json_extract(other_json,'$.group_id') IN (SELECT value FROM json_each(?))
        ORDER BY rowid DESC""",
            (scope.group_json,),
        ).mappings()
    ]


@router.get("/cost-assumptions")
@requires("pm.asset.read")
def assumptions(request: Request) -> CostLibrary:
    return _read(request, lambda c, u, s: CostLibrary(items=_versions(c, s), assets=_members(c, s)))


@router.post("/cost-assumptions", dependencies=CREATE, status_code=201)
@requires("pm.cost.adjust")
def revise(body: Assumption, request: Request) -> CostVersion:
    def check(c, scope):
        if not any(
            a["group_id"] == body.group_id and a["equipment_type_id"] == body.equipment_type_id
            for a in _members(c, scope)
        ):
            raise Problem(404, "NOT_FOUND")

    def apply(c, ctx):
        # Version names are scoped internally. Equal names in unrelated groups
        # never compete for a global key or disclose another group's existence.
        name = json.dumps([body.group_id, body.name.strip()])
        old = (
            c.exec_driver_sql(
                "SELECT * FROM pm_cost_assumption_set WHERE name=? ORDER BY version_no DESC LIMIT 1",
                (name,),
            )
            .mappings()
            .first()
        )
        if (old["id"] if old else None) != body.prior_id:
            raise Problem(
                409, "VERSION_CONFLICT", current_version=old["version_no"] if old else None
            )
        if old and old["equipment_type_id"] != body.equipment_type_id:
            raise Problem(
                422, "VALIDATION_FAILED", "Choose a new name for a different equipment type."
            )
        extra = body.model_dump(
            include={"name", "other_minor", "group_id", "projected", "prior_id"}
        )
        extra["name"] = body.name.strip()
        key = str(uuid4())
        c.exec_driver_sql(
            """INSERT INTO pm_cost_assumption_set VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                key,
                name,
                old["version_no"] + 1 if old else 1,
                body.equipment_type_id,
                body.alternative,
                body.interval_days,
                body.downtime_min,
                body.labour_min,
                body.labour_rate_minor,
                body.parts_minor,
                body.hourly_downtime_minor,
                json.dumps(extra),
                body.currency,
                body.reason,
                ctx.uid,
                now(c),
            ),
        )
        result = _version(
            c.exec_driver_sql("SELECT * FROM pm_cost_assumption_set WHERE id=?", (key,))
            .mappings()
            .one()
        ).model_dump()
        history.record(
            c,
            ctx,
            "cost.assumption",
            "cost_assumption",
            key,
            group=body.group_id,
            before=_version(old).model_dump() if old else None,
            after=result,
            reason=body.reason,
        )
        return result

    return transact(request, body.model_dump(), apply, created=True, preflight=check)


def _work(c, bounds):
    ids = json.dumps(sorted(bounds))
    rows = c.exec_driver_sql(
        """SELECT j.id,j.asset_id,b.shared_stop_id,
        coalesce(k.downtime_start_at,j.started_at,b.start_at) AS start_at,
        coalesce(k.downtime_end_at,b.end_at) AS end_at,
        CASE WHEN k.id IS NULL THEN 'projected' ELSE 'recorded' END AS basis
        FROM pm_job j LEFT JOIN pm_booking b ON b.job_id=j.id
        LEFT JOIN pm_job_completion k ON k.job_id=j.id AND NOT EXISTS(
            SELECT 1 FROM pm_job_completion n WHERE n.supersedes_id=k.id)
        WHERE j.asset_id IN (SELECT value FROM json_each(?)) AND (b.id IS NOT NULL OR k.id IS NOT NULL)
        ORDER BY j.id""",
        (ids,),
    ).mappings()
    jobs = [dict(r) for r in rows]
    lines = [
        dict(r)
        for r in c.exec_driver_sql(
            """SELECT id,job_id,shared_stop_id,kind,labour_min,amount_minor,currency FROM pm_cost_line
        WHERE job_id IN (SELECT id FROM pm_job WHERE asset_id IN (SELECT value FROM json_each(?)))
        OR shared_stop_id IN (SELECT id FROM pm_shared_stop WHERE asset_id IN (SELECT value FROM json_each(?)))
        ORDER BY rowid""",
            (ids, ids),
        ).mappings()
    ]
    return jobs, lines


@router.get("/cost-comparisons")
@requires("pm.asset.read")
def saved(request: Request) -> Comparisons:
    def read(c, u, s):
        return Comparisons(
            items=[
                CostResult(**json.loads(r.result_json))
                for r in c.exec_driver_sql(
                    """SELECT result_json
            FROM pm_cost_comparison WHERE asset_group_id IN (SELECT value FROM json_each(?)) ORDER BY rowid DESC""",
                    (s.group_json,),
                )
            ]
        )

    return _read(request, read)


@router.post("/cost-comparisons", dependencies=CREATE)
@requires("pm.asset.read")
def comparison(body: CostRequest, request: Request) -> CostResult:
    first, last = date.fromisoformat(body.from_date), date.fromisoformat(body.to_date)
    days = (last - first).days + 1
    if (
        days < 1
        or days > 3660
        or last == date.max
        or first == date.min
        or len(set(body.asset_ids)) != len(body.asset_ids)
    ):
        raise Problem(
            422, "VALIDATION_FAILED", "Select distinct assets and a valid period up to ten years."
        )
    bounds = {}

    def check(c, scope):
        nonlocal version
        version = next((v for v in _versions(c, scope) if v.id == body.assumption_set_id), None)
        if not version:
            raise Problem(404, "NOT_FOUND")
        if body.save:
            permissions.require(c, scope.user_id, "pm.cost.adjust").require_all([version.group_id])
        assets = {a["id"]: a for a in _members(c, scope)}
        for key in body.asset_ids:
            if key not in assets:
                raise Problem(404, "NOT_FOUND")
            asset = assets[key]
            if (
                asset["group_id"] != version.group_id
                or asset["equipment_type_id"] != version.equipment_type_id
            ):
                raise Problem(
                    422,
                    "VALIDATION_FAILED",
                    "Choose assets matching the assumption group and equipment type.",
                )
            zone = asset["timezone"]
            bounds[key] = (
                readiness.midnight(first, zone),
                readiness.midnight(last + timedelta(days=1), zone),
            )

    version = None

    def apply(c, actor):
        jobs, lines = _work(c, bounds)
        try:
            result = costs.compare(bounds, jobs, lines, version.model_dump(), days)
        except ValueError:
            raise Problem(
                422, "VALIDATION_FAILED", "Check the comparison currency and service periods."
            ) from None
        ident = str(uuid4()) if body.save else None
        scope = body.model_dump(exclude={"save"})
        report = CostResult(
            id=ident, as_of=iso(now(c)), scope=scope, assumptions=version, result=result
        ).model_dump()
        if ident:
            c.exec_driver_sql(
                "INSERT INTO pm_cost_comparison VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    ident,
                    version.group_id,
                    version.id,
                    json.dumps(scope),
                    body.from_date,
                    body.to_date,
                    json.dumps(report),
                    actor.uid,
                    now(c),
                ),
            )
            history.record(
                c,
                actor,
                "cost.comparison",
                "cost_comparison",
                ident,
                group=version.group_id,
                after={**scope, "difference": result["difference"]},
            )
        return report

    return transact(request, body.model_dump(), apply, preflight=check)
