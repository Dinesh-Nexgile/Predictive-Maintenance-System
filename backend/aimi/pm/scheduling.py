"""Read-only PM-F06 comparisons and the planner's saved schedule evaluations."""

import json
from datetime import timedelta
from typing import Literal
from uuid import uuid4

from fastapi import Request

from aimi.core import history, permissions
from aimi.core.clock import iso, parse_instant
from aimi.core.identity import CREATE, Cursor, Limit, _read, requires
from aimi.core.wire import Input, Output, Page

from . import planning, resources
from .calendar import local
from .equipment_api import now, routes, transact
from .readiness import limits

router = routes("Schedule evaluation")
CONFIRM = "pm.schedule.confirm"
MINUTE = 60_000


class Evaluate(Input):
    pass


Status = Literal["pass", "conflict", "unconfirmed"]


class ConstraintCheck(Input):
    name: str
    status: Status
    start_at: str
    end_at: str
    observed: bool | int | float | str | None
    required: bool | int | float | str | None
    reason: str
    dimension: str | None = None
    date: str | None = None
    code: str | None = None
    latest_order_date: str | None = None
    lead_time_reliable: bool | None = None


class Candidate(Input):
    id: str
    source: Literal["window", "downtime"]
    start_at: str
    end_at: str
    window_end_at: str
    added_min: float
    margin: int | None
    status: Status
    can_book: bool
    exception_allowed: bool
    conflicts: list[str]
    unconfirmed: list[str]
    checks: list[ConstraintCheck]


class ScheduleView(Output):
    id: str
    asset_id: str
    job_id: str
    recommendation_id: str
    evaluated_at: str
    result: Literal["recommended", "provisional", "unresolved"]
    selected_id: str | None
    reason: str
    candidates: list[Candidate]


def added_minutes(start, end, outages):
    """Uncovered part of [start, end) after unioning overlapping planned stops."""
    cursor = start
    total = 0
    for left, right in sorted(outages):
        if left >= end:
            break
        total += max(0, left - cursor)
        cursor = max(cursor, right)
    return (total + max(0, end - cursor)) / MINUTE


def _check(name, observed, required, passes, failure, **fields):
    if required is None:
        status = "unconfirmed"
        reason = name.replace("_", " ").title() + " needs confirmation."
    elif passes:
        status = "pass"
        reason = name.replace("_", " ").title() + " met."
    else:
        status = "conflict"
        reason = failure
    return dict(
        name=name, status=status, observed=observed, required=required, reason=reason, **fields
    )


def _timing(start, end, zone, boundary):
    day = local(start, zone).date().isoformat()
    prepared, act_by, finish = boundary
    return [
        _check(
            "preparation",
            iso(start),
            iso(prepared) if prepared is not None else None,
            prepared is not None and start >= prepared,
            "Preparation incomplete.",
        ),
        _check("act_by", day, act_by, act_by is not None and day <= act_by, "Start after act-by."),
        _check(
            "finish",
            iso(end),
            iso(finish) if finish is not None else None,
            finish is not None and end <= finish,
            "Finish after conservative crossing.",
        ),
    ]


def _status(checks):
    conflicts = [r["reason"] for r in checks if r["status"] == "conflict"]
    unconfirmed = [r["reason"] for r in checks if r["status"] == "unconfirmed"]
    blocked = any(
        r["status"] == "conflict" and r["name"] in ("parts", "crew", "duration", "future")
        for r in checks
    )
    return {
        "status": "conflict" if conflicts else "unconfirmed" if unconfirmed else "pass",
        "can_book": not conflicts and not unconfirmed,
        "exception_allowed": bool(conflicts) and not unconfirmed and not blocked,
        "conflicts": conflicts,
        "unconfirmed": unconfirmed,
    }


def evaluate_candidate(window, duration, zone, deadlines, daily, supply, outages):
    """Pure comparison. What-if callers can replace any input without reserving supply."""
    start = window["start_at"]
    end = start + duration * MINUTE
    length = (window["end_at"] - start) / MINUTE
    checks = [
        _check("duration", length, duration, length >= duration, "Job exceeds window duration.")
    ]
    for boundary in deadlines:
        checks.extend(_timing(start, end, zone, boundary))
    checks.extend(daily)
    checks.extend(supply)
    margins = [
        r["observed"] - r["required"]
        for r in daily
        if r["name"] == "minimum" and r["observed"] is not None
    ]
    projected = [dict(row, start_at=iso(start), end_at=iso(end)) for row in checks]
    return dict(
        id=window["id"],
        source=window["source"],
        start_at=iso(start),
        end_at=iso(end),
        window_end_at=iso(window["end_at"]),
        added_min=added_minutes(start, end, outages),
        margin=min(margins, default=None),
        checks=projected,
        **_status(checks),
    )


def compare(candidates):
    """Rank only after separating conflicts from missing confirmations."""
    ordered = sorted(candidates, key=lambda r: (r["start_at"], r["source"], r["id"]))
    eligible = [r for r in ordered if r["status"] != "conflict"]
    if not eligible:
        return {
            "result": "unresolved",
            "selected_id": None,
            "candidates": ordered,
            "reason": "Every candidate conflicts."
            if ordered
            else "No service windows or planned downtime.",
        }
    selected = min(
        eligible,
        key=lambda r: (
            r["status"] != "pass",
            r["source"] != "downtime",
            r["added_min"],
            -(r["margin"] or 0),
            r["start_at"],
            r["id"],
        ),
    )
    feasible = selected["status"] == "pass"
    reason = "Existing downtime takes priority, then least added downtime, largest availability margin and earliest start."
    if not feasible:
        reason = "Provisional. " + " ".join(selected["unconfirmed"])
    return {
        "result": "recommended" if feasible else "provisional",
        "selected_id": selected["id"],
        "candidates": ordered,
        "reason": reason,
    }


def _boundary(c, row):
    forecast = c.exec_driver_sql(
        """SELECT act_by_date,uncertainty_json FROM pm_forecast
        WHERE component_id=? ORDER BY version_no DESC LIMIT 1""",
        (row.component_id,),
    ).first()
    if not forecast:
        return None, None, None
    meta = json.loads(forecast.uncertainty_json)
    lead = meta.get("lead_time_days")
    finish = meta.get("conservative_finish_at")
    dates = [
        forecast.act_by_date,
        meta.get("formula_act_by_date"),
        meta.get("first_overdue_act_by_date"),
    ]
    return (
        row.decided_at + lead * 86_400_000 if lead is not None else None,
        min(filter(None, dates), default=None),
        parse_instant(finish) if finish else None,
    )


def windows(c, asset_id):
    sql = """SELECT id,start_at,end_at,'window' AS source FROM pm_service_window WHERE asset_id=?
        UNION ALL SELECT id,start_at,end_at,'downtime' FROM pm_downtime WHERE asset_id=?
        ORDER BY start_at,id"""
    return [dict(row) for row in c.exec_driver_sql(sql, (asset_id, asset_id)).mappings()]


def _peak(commitments):
    # Half-open intervals. Returning assets can satisfy another commitment at the same instant.
    changes = [
        change
        for r in commitments
        for change in ((r.start_at, r.required_assets), (r.end_at, -r.required_assets))
    ]
    current = peak = 0
    for _, change in sorted(changes):
        current += change
        peak = max(peak, current)
    return peak


def _daily(c, jobs, start, end, scope):
    from .capacity import constraints

    row = jobs[0]
    day = local(start, row.timezone).date()
    last = local(end - 1, row.timezone).date()
    excluded = [r.id for r in jobs]
    checks = []
    while day <= last:
        left, right = limits(day, row.timezone)
        demands = constraints(c, row.asset_id, day, exclude_jobs=excluded, proposed=[row.asset_id])
        available = None
        for facts in demands:
            dimension = facts["dimension"]
            if dimension in ("group", "asset_group", "asset_group_id"):
                available = facts["available"]
            minimum = facts["minimum"]
            if minimum is None:
                continue
            check = _check(
                "minimum",
                facts["available"],
                minimum,
                facts["available"] >= minimum,
                "Projected availability below minimum on " + day.isoformat() + ".",
                date=day.isoformat(),
                dimension=dimension,
            )
            # Shared minimums still bind. Suppress their identity, counts and margin.
            if (
                scope
                and dimension not in ("group", "asset_group", "asset_group_id")
                and _outside(c, row.asset_id, dimension, scope)
            ):
                if check["status"] == "conflict":
                    checks.append(
                        {
                            "name": "minimum",
                            "status": "conflict",
                            "observed": None,
                            "required": None,
                            "reason": permissions.OUTSIDE,
                        }
                    )
            else:
                checks.append(check)
        commitments = c.exec_driver_sql(
            """SELECT * FROM pm_commitment WHERE asset_group_id=?
              AND start_at<? AND end_at>?""",
            (row.asset_group_id, right, left),
        ).all()
        bound = any(
            r.asset_id == row.asset_id and r.start_at < end and r.end_at > start
            for r in commitments
        )
        checks.append(
            _check(
                "asset_commitment",
                bound,
                False,
                not bound,
                "Asset already committed.",
                date=day.isoformat(),
            )
        )
        required = _peak([r for r in commitments if r.asset_id != row.asset_id])
        if required:
            checks.append(
                _check(
                    "group_commitment",
                    available,
                    required,
                    available is not None and available >= required,
                    "Insufficient assets for group commitments.",
                    date=day.isoformat(),
                )
            )
        day += timedelta(days=1)
    return checks


def _outside(c, aid, dimension, scope):
    column = {
        "site": "site_id",
        "fleet": "fleet_id",
        "type": "equipment_type_id",
        "equipment_type": "equipment_type_id",
    }.get(dimension, dimension)
    if column not in planning.DIMENSIONS:
        return True
    return bool(
        c.exec_driver_sql(
            f"""SELECT 1 FROM pm_asset
        WHERE {column}=(SELECT {column} FROM pm_asset WHERE id=?)
        AND asset_group_id NOT IN (SELECT value FROM json_each(?)) LIMIT 1""",
            (aid, scope.group_json),
        ).first()
    )


def evaluate(c, jobs, scope, *, options=None, reviewing=False):
    """Adapt current immutable decisions and forecasts into input snapshots. Read-only."""
    row = jobs[0]
    duration = max(r.duration_min for r in jobs)
    candidates = windows(c, row.asset_id)
    outages = [(r["start_at"], r["end_at"]) for r in candidates if r["source"] == "downtime"]
    deadlines = [_boundary(c, r) for r in jobs]
    at = now(c)
    results = []
    for window in options if options is not None else candidates:
        start = window["start_at"]
        end = start + duration * MINUTE
        daily = _daily(c, jobs, start, end, scope)
        if not reviewing and start < at:
            daily.append(
                _check("future", iso(start), iso(at), False, "Window has already started.")
            )
        supply, _, _ = resources.coverage(c, jobs, start, scope)
        results.append(
            evaluate_candidate(window, duration, row.timezone, deadlines, daily, supply, outages)
        )
    return compare(results)


def save(c, row, ctx, scope, *, make_id=uuid4):
    result = evaluate(c, [row], scope)
    key = str(make_id())
    at = now(c)
    data = dict(
        id=key,
        job_id=row.id,
        asset_id=row.asset_id,
        recommendation_id=row.latest_id,
        evaluated_at=iso(at),
        **result,
    )
    c.exec_driver_sql(
        "INSERT INTO pm_schedule_evaluation VALUES(?,?,?,?,?)",
        (key, row.id, at, result["result"], json.dumps(data)),
    )
    history.record(
        c,
        ctx,
        "schedule.evaluate",
        "schedule",
        key,
        group=row.asset_group_id,
        after={
            "job_id": row.id,
            "asset_id": row.asset_id,
            "result": result["result"],
            "selected_id": result["selected_id"],
        },
    )
    return dict(data_origin="synthetic", **data)


@router.post(
    "/jobs/{jid}/schedule-evaluations",
    dependencies=CREATE,
    status_code=201,
    response_model_exclude_unset=True,
)
@requires(CONFIRM)
def evaluate_job(jid: str, body: Evaluate, request: Request) -> ScheduleView:
    def apply(c, ctx):
        scope = permissions.require(c, ctx.uid, CONFIRM)
        row = resources.job(c, jid, scope)
        resources.planned(row, current=False)
        return save(c, row, ctx, scope)

    return transact(
        request,
        body.model_dump(),
        apply,
        created=True,
        preflight=lambda c, s: resources.job(c, jid, s),
    )


@router.get("/schedule-evaluations")
@requires("pm.asset.read")
def evaluations(
    request: Request,
    result: Literal["recommended", "provisional", "unresolved"] | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[ScheduleView]:
    def select(c, user, scope):
        rows = c.exec_driver_sql(
            f"""SELECT e.candidates_json FROM pm_schedule_evaluation e
            JOIN pm_job j ON j.id=e.job_id JOIN pm_asset a ON a.id=j.asset_id
            WHERE {resources.SCOPE} AND j.status='planned' AND (? IS NULL OR e.result=?)
            AND e.id=(SELECT x.id FROM pm_schedule_evaluation x WHERE x.job_id=e.job_id
                      ORDER BY x.evaluated_at DESC,x.rowid DESC LIMIT 1)
            AND NOT EXISTS(SELECT 1 FROM pm_booking b WHERE b.job_id=j.id)
            ORDER BY e.evaluated_at DESC,e.id""",
            (scope.group_json, result, result),
        )
        output = []
        for (record,) in rows:
            item = json.loads(record)
            if (
                _outside(c, item["asset_id"], "site", scope)
                or _outside(c, item["asset_id"], "fleet", scope)
                or _outside(c, item["asset_id"], "type", scope)
            ):
                # A saved full-scope comparison may now be read by a narrower role.
                for candidate in item["candidates"]:
                    candidate["margin"] = None
                    for check in candidate["checks"]:
                        if check["name"] in ("parts", "crew", "minimum"):
                            check.update(observed=None, required=None, reason=permissions.OUTSIDE)
                    candidate.update(_status(candidate["checks"]))
                item.update(reason="Review the scoped constraints before confirming.")
            output.append(item)
        return planning.page(output, limit, cursor)

    return _read(request, select)
