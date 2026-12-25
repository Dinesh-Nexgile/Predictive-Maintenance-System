"""Load capacity evidence once per scope. Never expose cross-group counts to callers."""

import json
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import Query, Request

from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import _read, requires
from aimi.core.wire import LocalDate, Output

from . import calendar, costs, readiness
from .equipment_api import now, routes

router = routes("Fleet readiness")
By = Literal["group", "site", "fleet", "type"]
COL = {
    "group": "asset_group_id",
    "site": "site_id",
    "fleet": "fleet_id",
    "type": "equipment_type_id",
}


def parents(c, at, clause, args):
    # Limit both clocks. The producer may already have staged later observations.
    return [
        dict(row)
        for row in c.exec_driver_sql(
            f"""SELECT a.id,a.tag,a.asset_group_id,a.site_id,a.fleet_id,a.equipment_type_id,
        g.name AS group_name,s.timezone,s.name AS site_name,f.name AS fleet_name,t.name AS type_name,
        coalesce(v.status,'unknown') AS availability,v.observed_at AS availability_observed_at,
        coalesce(b.condition,'unassessed') AS condition,b.assessed_at,
        (SELECT max(d.end_at) FROM pm_downtime d WHERE d.asset_id=a.id AND d.start_at<=? AND d.end_at>?) AS return_at
        FROM pm_asset a JOIN pm_asset_group g ON a.asset_group_id=g.id
        JOIN pm_site s ON s.id=a.site_id LEFT JOIN pm_fleet f ON f.id=a.fleet_id
        JOIN pm_equipment_type t ON t.id=a.equipment_type_id
        LEFT JOIN pm_asset_state b ON b.asset_id=a.id
        LEFT JOIN pm_availability_record v ON v.id=(SELECT id FROM pm_availability_record
        WHERE asset_id=a.id AND observed_at<=? AND received_at<=?
        ORDER BY observed_at DESC,received_at DESC,rowid DESC LIMIT 1)
        WHERE a.in_scope=1 AND {clause} ORDER BY a.tag""",
            (at, at, at, at, *args),
        ).mappings()
    ]


def sources(c, assets, exclude_jobs=()):
    ids = json.dumps([a["id"] for a in assets])
    groups = json.dumps(sorted({a["asset_group_id"] for a in assets}))
    intervals = [
        dict(row)
        for row in c.exec_driver_sql(
            """SELECT asset_id,start_at,end_at,NULL AS job_id FROM pm_downtime
        WHERE asset_id IN (SELECT value FROM json_each(?))
        UNION ALL SELECT j.asset_id,b.start_at,b.end_at,b.job_id FROM pm_booking b JOIN pm_job j ON j.id=b.job_id
        WHERE j.asset_id IN (SELECT value FROM json_each(?)) AND j.status<>'completed'
        AND j.id NOT IN (SELECT value FROM json_each(?))""",
            (ids, ids, json.dumps(list(exclude_jobs))),
        ).mappings()
    ]
    commitments = [
        dict(row)
        for row in c.exec_driver_sql(
            """SELECT * FROM pm_commitment
        WHERE asset_group_id IN (SELECT value FROM json_each(?))""",
            (groups,),
        ).mappings()
    ]
    return intervals, commitments


def minima(c, by, key):
    return c.exec_driver_sql(
        f"""SELECT from_date,to_date,min_available FROM pm_minimum_requirement
        WHERE {COL[by]}=? ORDER BY from_date""",
        (key,),
    ).all()


def minimum(rows, day):
    return max(
        (
            r.min_available
            for r in rows
            if r.from_date <= day and (not r.to_date or r.to_date >= day)
        ),
        default=None,
    )


def constraints(c, asset_id, day, *, exclude_jobs=(), proposed=(), cutoff=None):
    at = now(c) if cutoff is None else cutoff
    asset = c.exec_driver_sql("SELECT * FROM pm_asset WHERE id=?", (asset_id,)).mappings().one()
    result = []
    for dimension, column in COL.items():
        key = asset[column]
        floor = minimum(minima(c, dimension, key), day.isoformat())
        if dimension != "group" and floor is None:
            continue
        members = parents(c, at, f"a.{column}=?", (key,))
        data = readiness.daily(
            members,
            day,
            *sources(c, members, exclude_jobs),
            floor,
            proposed=proposed,
            evaluated=asset_id,
        )
        result.append({**data, "dimension": dimension})
    return result


def impact(c, asset_id, at):
    zone = c.exec_driver_sql(
        "SELECT s.timezone FROM pm_asset a JOIN pm_site s ON s.id=a.site_id WHERE a.id=?",
        (asset_id,),
    ).scalar_one()
    values = constraints(c, asset_id, calendar.local(at, zone).date(), cutoff=at)
    group = values[0]
    loss = max((v["loss_effect"] for v in values if v["loss_effect"] is not None), default=None)
    return loss, {
        "date": group["date"],
        "available": group["available"],
        "minimum": group["minimum"],
        "margin": group["margin"],
        "after_loss": group["available"] - int(asset_id in group["available_ids"]),
        "hidden_constraint": loss != group["loss_effect"],
    }


class FleetView(Output):
    by: By
    filter_id: str | None
    as_of: str
    items: list[dict]


def _details(c, assets, at):
    from .subsystems import latest

    index = {a["id"]: a for a in assets}
    for a in assets:
        a.update(early_date=None, has_work=False, subsystems=[], forecasts=[])
    for row in c.exec_driver_sql(
        """SELECT m.asset_id,m.id,t.code,f.id AS forecast_id,f.method,f.early_date,
         json_extract(f.uncertainty_json,'$.formula_early_date') AS formula_early,
         EXISTS(SELECT 1 FROM pm_booking b JOIN pm_job j ON j.id=b.job_id
             WHERE j.component_id=m.id AND j.status<>'completed') AS booked
         FROM pm_component m JOIN pm_component_type t ON t.id=m.component_type_id
         LEFT JOIN pm_forecast f ON f.id=(SELECT id FROM pm_forecast
             WHERE component_id=m.id AND issued_at<=? ORDER BY version_no DESC LIMIT 1)
         WHERE m.asset_id IN (SELECT value FROM json_each(?)) ORDER BY t.code""",
        (at, json.dumps(list(index))),
    ):
        a = index[row.asset_id]
        if row.code in ("N05", "A04"):
            a["subsystems"].append({"code": row.code, **latest(c, row.id, at)})
        a["has_work"] |= bool(row.booked)
        early = min(filter(None, [row.early_date, row.formula_early]), default=None)
        if early:
            a["forecasts"].append(
                {
                    "component_id": row.id,
                    "profile": row.code,
                    "date": early,
                    "method": "formula" if early == row.formula_early else row.method,
                    "booked": bool(row.booked),
                }
            )
            a["early_date"] = min(early, a["early_date"] or early)


def _observed(c, assets, period):
    """Clip completed work to the displayed local dates and union overlapping jobs."""
    index = {a["id"]: a for a in assets}
    stops = {key: [] for key in index}
    completed = []
    for row in c.exec_driver_sql(
        """SELECT j.asset_id, j.id AS job_id, k.downtime_start_at, k.downtime_end_at
           FROM pm_job_completion k JOIN pm_job j ON j.id=k.job_id
           WHERE j.asset_id IN (SELECT value FROM json_each(?))
           AND NOT EXISTS(SELECT 1 FROM pm_job_completion newer WHERE newer.supersedes_id=k.id)""",
        (json.dumps(list(index)),),
    ):
        zone = index[row.asset_id]["timezone"]
        start = max(row.downtime_start_at, readiness.midnight(period[0], zone))
        end = min(row.downtime_end_at, readiness.midnight(period[-1] + timedelta(days=1), zone))
        if start < end:
            stops[row.asset_id].append((start, end))
            completed.append(
                {"asset_id": row.asset_id, "job_id": row.job_id, "start_at": start, "end_at": end}
            )
    for key, parent in index.items():
        parent["observed_downtime_min"] = costs.union(stops[key])
    return completed


def _view(c, scope, by, key, period=None):
    at = now(c)
    assets = parents(
        c, at, "a.asset_group_id IN (SELECT value FROM json_each(?))", (scope.group_json,)
    )
    label = by + "_name"
    column = COL[by]
    groups = {a[column]: a[label] for a in assets}
    if by == "group":
        groups.update(
            dict(
                c.exec_driver_sql(
                    "SELECT id,name FROM pm_asset_group WHERE id IN (SELECT value FROM json_each(?))",
                    (scope.group_json,),
                ).all()
            )
        )
    if key is not None and key not in groups:
        raise Problem(404, "NOT_FOUND")
    _details(c, assets, at)
    completed = _observed(c, assets, period) if period else []
    result = []
    for ident, name in sorted(groups.items(), key=lambda p: (p[1] or "", p[0] or "")):
        if key is not None and key != ident:
            continue
        members = [a for a in assets if a[column] == ident]
        summary = readiness.current(members)
        visible = []
        for row in members:
            item = dict(row)
            for field in ("assessed_at", "availability_observed_at", "return_at"):
                item[field] = iso(row[field]) if row[field] is not None else None
            visible.append(item)
        # A site/fleet minimum is meaningful only for the complete population.
        partial = by != "group" and bool(
            c.exec_driver_sql(
                f"""SELECT 1 FROM pm_asset
            WHERE in_scope=1 AND {column}=? AND asset_group_id NOT IN (SELECT value FROM json_each(?)) LIMIT 1""",
                (ident, scope.group_json),
            ).scalar()
        )
        floors = [] if partial else minima(c, by, ident)
        evidence = [s for a in members for s in a["subsystems"]]
        systems = []
        for code in sorted({s["code"] for s in evidence}):
            values = {s["asset_id"]: s["status"] for s in evidence if s["code"] == code}
            systems.append(
                {
                    "profile": code,
                    "total": len(values),
                    **{
                        state: list(values.values()).count(state)
                        for state in ("available", "unavailable", "unknown")
                    },
                }
            )
        entry = {
            "id": ident,
            "name": name or "Unassigned",
            "assets": visible,
            "subsystems": systems,
            "partial_scope": partial,
            **summary,
        }
        if period:
            intervals, commitments = sources(c, members)
            intervals.extend(completed)
            entry["days"] = readiness.ranked(
                [
                    readiness.daily(
                        members, d, intervals, commitments, minimum(floors, d.isoformat())
                    )
                    for d in period
                ]
            )
        result.append(entry)
    return FleetView(by=by, filter_id=key, as_of=iso(at), items=result)


@router.get("/readiness")
@requires("pm.asset.read")
def summary(request: Request, by: By = "group", filter_id: str | None = None) -> FleetView:
    return _read(request, lambda c, u, s: _view(c, s, by, filter_id))


@router.get("/readiness/projection")
@requires("pm.asset.read")
def projection(
    request: Request,
    start: Annotated[LocalDate, Query(alias="from")],
    to: LocalDate,
    by: By = "group",
    filter_id: str | None = None,
) -> FleetView:
    first, last = date.fromisoformat(start), date.fromisoformat(to)
    if first > last or (last - first).days >= 366 or last == date.max or first == date.min:
        raise Problem(
            422,
            "VALIDATION_FAILED",
            "Choose 1 to 366 site-local days within the supported calendar.",
        )
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    return _read(request, lambda c, u, s: _view(c, s, by, filter_id, days))
