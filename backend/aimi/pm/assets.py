import json
from typing import Annotated, Literal

from fastapi import Query, Request

from aimi.core.clock import iso, parse_instant
from aimi.core.errors import Problem
from aimi.core.identity import Cursor, Filter, Limit, _read, requires

from . import condition
from .assessment import freshness, limit_minutes
from .assets_models import AssetPage, AssetView, EquipmentCatalogue, HistoryView
from .equipment_api import now as cutoff
from .equipment_api import routes

router = routes("Equipment")

PERMITTED = """FROM pm_asset a
 JOIN pm_asset_group g ON g.id=a.asset_group_id
 JOIN pm_site s ON s.id=a.site_id
 JOIN pm_equipment_type e ON e.id=a.equipment_type_id
 WHERE a.asset_group_id IN (SELECT value FROM json_each(?))"""
COLUMNS = """SELECT a.*,g.code AS gcode,g.name AS gname,s.code AS scode,s.name AS sname,
 e.code AS ecode,e.name AS ename """
HOUR = 3_600_000


def _iso(value):
    return iso(value) if value is not None else None


def age(now, at):
    return (now - at) / 60_000 if at is not None else None


def _view(c, asset, now, config):
    status = c.exec_driver_sql(
        """SELECT status FROM core_task
        WHERE run_id IS (SELECT id FROM demo_run) AND (kind IN ('pm.batch','pm.sweep') OR
          (kind='pm.reassess_component' AND json_extract(payload_json,'$.input.asset_id')=?))
        ORDER BY rowid DESC LIMIT 1""",
        (asset.id,),
    ).scalar()
    notice = {
        "failed": "Reassessment failed",
        "queued": "Reassessment pending",
        "running": "Reassessment pending",
    }.get(status)
    projection, components = condition.calculate(c, asset, now, config)
    if notice:
        # Same-time, delayed inputs may be visible already. Use the actual
        # committed snapshot rather than recomputing it from newly-arrived data.
        saved = (
            c.exec_driver_sql("SELECT * FROM pm_asset_state WHERE asset_id=?", (asset.id,))
            .mappings()
            .first()
        )
        if saved:
            projection = {k: v for k, v in saved.items() if k != "asset_id"}
            projection["is_incomplete"] = bool(projection["is_incomplete"])
            for item in components:
                row = c.exec_driver_sql(
                    """SELECT * FROM pm_assessment WHERE component_id=?
                    ORDER BY assessed_at DESC,rowid DESC LIMIT 1""",
                    (item["id"],),
                ).first()
                snapshot = json.loads(row.signals_json) if row else {}
                if isinstance(snapshot, dict) and "signals" in snapshot:
                    item.update(
                        condition=row.condition,
                        basis=row.basis,
                        is_incomplete=bool(row.is_incomplete),
                        assessed_at=row.assessed_at,
                        snapshot=snapshot,
                        signals=snapshot["signals"],
                    )
    basis = "current"
    evidence_at = None
    for item in components:
        snapshot = item.pop("snapshot")
        item.pop("changed")
        item.pop("required")
        item["age_min"] = age(now, snapshot["evidence_at"])
        item["assessed_at"] = _iso(item["assessed_at"])
        for signal in item["signals"]:
            signal["age_min"] = age(now, signal["observed_at"])
            for key in ("observed_at", "received_at"):
                signal[key] = _iso(signal[key])
        if item["id"] == projection["driving_component_id"]:
            basis = item["basis"]
            evidence_at = snapshot["evidence_at"]
    for key in ("assessed_at", "availability_observed_at"):
        projection[key] = _iso(projection[key])
    return dict(
        id=asset.id,
        reassessment_status=notice,
        name=asset.name,
        tag=asset.tag,
        asset_class=asset.asset_class,
        group={"id": asset.asset_group_id, "name": asset.gname, "code": asset.gcode},
        site={"id": asset.site_id, "name": asset.sname, "code": asset.scode},
        equipment_type={"id": asset.equipment_type_id, "name": asset.ename, "code": asset.ecode},
        components=components,
        basis=basis,
        age_min=age(now, evidence_at),
        **projection,
    )


@router.get("/assets")
@requires("pm.asset.read")
def assets(
    request: Request,
    tag: Filter = None,
    group: Filter = None,
    site: Filter = None,
    equipment_type: Filter = None,
    domain: Filter = None,
    parent: Filter = None,
    component: Filter = None,
    profile: Filter = None,
    revision: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
    method: Filter = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> AssetPage:
    def select(c, user, scope):
        now = cutoff(c)
        values = [scope.group_json]
        clause = PERMITTED
        options = {}
        for name, alias in (("groups", "g"), ("sites", "s"), ("equipment_types", "e")):
            options[name] = [
                dict(row)
                for row in c.exec_driver_sql(
                    f"SELECT DISTINCT {alias}.id,{alias}.code,{alias}.name "
                    + PERMITTED
                    + f" ORDER BY {alias}.code",
                    tuple(values),
                ).mappings()
            ]
        for prefix, value in (("g", group), ("s", site), ("e", equipment_type)):
            if value:
                clause += f" AND ({prefix}.id=? OR {prefix}.code=?)"
                values.extend([value, value])
        if parent:
            clause += " AND (a.id=? OR a.tag=?)"
            values.extend([parent, parent])
        if tag:
            clause += " AND instr(lower(a.tag),lower(?))>0"
            values.append(tag)
        if any((component, domain, profile, revision, method)):
            clause += f""" AND EXISTS (SELECT 1 FROM pm_component m
              JOIN pm_component_type t ON t.id=m.component_type_id
              {condition.PROFILE_JOIN}
              WHERE m.asset_id=a.id"""
            if component:
                clause += " AND (m.id=? OR instr(lower(m.name),lower(?))>0)"
                values.extend([component, component])
            if profile:
                clause += " AND (d.id=? OR (d.id IS NOT NULL AND t.code=?))"
                values.extend([profile, profile])
            for column, value in (("d.domain", domain), ("d.revision", revision)):
                if value:
                    clause += f" AND {column}=?"
                    values.append(value)
            if method:
                clause += """ AND (SELECT CASE
                        WHEN json_extract(explanation_json,'$.origin')='unavailable' THEN NULL
                        ELSE method END FROM pm_model_result
                        WHERE component_id=m.id AND assessed_at<=?
                        ORDER BY assessed_at DESC,rowid DESC LIMIT 1)=?"""
                values.extend([now, method])
            clause += ")"
        total = c.exec_driver_sql("SELECT count(*) " + clause, tuple(values)).scalar()
        if cursor:
            prior = c.exec_driver_sql(
                "SELECT a.tag " + PERMITTED + " AND a.id=?", (scope.group_json, cursor)
            ).scalar()
            if prior is None:
                raise Problem(404, "NOT_FOUND")
            clause += " AND a.tag>?"
            values.append(prior)
        page = c.exec_driver_sql(
            COLUMNS + clause + " ORDER BY a.tag LIMIT ?", (*values, limit + 1)
        ).all()
        config = condition.configuration(c)
        return dict(
            items=[_view(c, a, now, config) for a in page[:limit]],
            total=total,
            next_cursor=page[limit - 1].id if len(page) > limit else None,
            **options,
        )

    return _read(request, select)


@router.get("/assets/{aid}")
@requires("pm.asset.read")
def detail(aid: str, request: Request) -> AssetView:
    def select(c, user, scope):
        asset = c.exec_driver_sql(
            COLUMNS + PERMITTED + " AND a.id=?", (scope.group_json, aid)
        ).first()
        if not asset:
            raise Problem(404, "NOT_FOUND")
        return _view(c, asset, cutoff(c), condition.configuration(c))

    return _read(request, select)


@router.get("/equipment-catalogue")
@requires("pm.asset.read")
def equipment_catalogue(
    request: Request, domain: Literal["land", "factory", "air", "marine"]
) -> EquipmentCatalogue:
    from .catalogue import reference
    from .fixtures import CATALOGUE_FIXTURES, fixture_equipment, fixture_preview

    def select(*_):
        data = reference()
        datasets = []
        for fixture in CATALOGUE_FIXTURES:
            equipment = [
                entry
                for entry in fixture_equipment(data, fixture)
                if entry[2][0]["domain"] == domain
            ]
            if not equipment:
                continue
            sample_at, readings = fixture_preview(fixture, equipment)
            items = []
            for tag, platform, assigned in equipment:
                components = [
                    {
                        "profile": profile["code"],
                        "name": profile["component"],
                        "revision": profile["revision"],
                        "signals": [
                            {
                                **{k: channel[k] for k in ("code", "name", "unit")},
                                "value": readings[(tag + ":" + profile["code"], channel["code"])],
                            }
                            for channel in profile["signals"]
                        ],
                    }
                    for profile in assigned
                ]
                items.append({"tag": tag, "name": platform, "components": components})
            datasets.append({"fixture": fixture, "sample_at": iso(sample_at), "items": items})
        return EquipmentCatalogue(fixtures=datasets)

    return _read(request, select)


def reduce_series(rows):
    """At most 1,666 temporal buckets. Ties retain the earliest extremum and final sample."""
    if len(rows) <= 5000:
        return rows
    first = rows[0].observed_at
    span = rows[-1].observed_at - first + 1
    buckets = {}
    for row in rows:
        bucket = (row.observed_at - first) * 1666 // span
        low, high, _ = buckets.get(bucket, (row, row, row))
        buckets[bucket] = (
            row if row.value < low.value else low,
            row if row.value > high.value else high,
            row,
        )
    kept = {r.observed_at: r for bucket in buckets.values() for r in bucket}
    return [kept[key] for key in sorted(kept)]


def _series(c, m, s, start, end, now, config):
    rules, bands = config
    rows = c.exec_driver_sql(
        """SELECT observed_at,received_at,value,operating_condition_id,context_json
       FROM pm_observation WHERE component_signal_id=? AND observed_at BETWEEN ? AND ?
       AND received_at<=? ORDER BY observed_at""",
        (s.id, start, end, now),
    ).all()
    limit = limit_minutes(rules, s.signal_type_id, m.asset_class)
    points = []
    for row in reduce_series(rows):
        band = bands.get((m.component_type_id, s.signal_type_id, row.operating_condition_id))
        state = freshness(max(row.received_at, now), row.observed_at, limit, band is not None)
        points.append(
            {
                "value": row.value,
                "observed_at": iso(row.observed_at),
                "received_at": iso(row.received_at),
                "context": json.loads(row.context_json or "{}"),
                "expected_low": band[0] if band else None,
                "expected_high": band[1] if band else None,
                "reason": None if band else "No matching operating profile",
                "freshness": state,
            }
        )
    # Detect gaps before decimation. One null marker per contiguous outage avoids inventing samples.
    previous = start - HOUR
    for at in [r.observed_at for r in rows] + [min(end, now) + HOUR]:
        if at - previous >= 2 * HOUR:
            points.append(
                {
                    "value": None,
                    "observed_at": iso(previous + HOUR),
                    "received_at": None,
                    "context": {},
                    "expected_low": None,
                    "expected_high": None,
                    "reason": "Missing observation",
                    "freshness": "missing",
                }
            )
        previous = at
    points.sort(key=lambda p: p["observed_at"])
    return {
        "id": s.id,
        "code": s.code,
        "name": s.name,
        "unit": s.unit,
        "interval_min": 60,
        "reduced": len(rows) > 5000,
        "points": points,
    }


@router.get("/components/{cid}/history")
@requires("pm.asset.read")
def history(
    cid: str,
    request: Request,
    from_: Annotated[str | None, Query(alias="from")] = None,
    to: Filter = None,
) -> HistoryView:
    def select(c, user, scope):
        m = c.exec_driver_sql(
            """SELECT m.*,a.asset_class FROM pm_component m
            JOIN pm_asset a ON a.id=m.asset_id WHERE m.id=?
            AND a.asset_group_id IN (SELECT value FROM json_each(?))""",
            (cid, scope.group_json),
        ).first()
        if not m:
            raise Problem(404, "NOT_FOUND")
        now = cutoff(c)
        try:
            end = parse_instant(to) if to is not None else now
            start = (
                parse_instant(from_) if from_ is not None else max(-62135596800000, end - 24 * HOUR)
            )
            if start > end:
                raise ValueError
        except ValueError:
            raise Problem(
                422, "VALIDATION_FAILED", "Supply an ordered interval with UTC offsets."
            ) from None
        config = condition.configuration(c)
        series = [
            _series(c, m, s, start, end, now, config)
            for s in c.exec_driver_sql(
                """
            SELECT s.id,s.signal_type_id,t.code,t.name,t.unit FROM pm_component_signal s
            JOIN pm_signal_type t ON t.id=s.signal_type_id WHERE s.component_id=? ORDER BY t.code""",
                (cid,),
            )
        ]
        events = [
            {"at": iso(row.at), "kind": row.kind, "label": row.label}
            for row in c.exec_driver_sql(
                """
            SELECT first_identified_at AS at,'alert' AS kind,urgency AS label FROM pm_alert
               WHERE component_id=? AND asset_id=? AND visible_at<=? AND first_identified_at BETWEEN ? AND ?
            UNION ALL
            SELECT j.completed_at,CASE WHEN o.failure_mode_id IS NULL OR lower(o.name) LIKE '%inspect%'
                THEN 'inspection' ELSE 'repair' END,o.name FROM pm_job j
            JOIN pm_action_decision d ON d.id=j.action_decision_id
            JOIN pm_action_option o ON o.id=d.action_option_id
            WHERE j.component_id=? AND j.asset_id=? AND j.status='completed' AND j.completed_at BETWEEN ? AND ?
            ORDER BY at,kind,label""",
                (cid, m.asset_id, now, start, min(end, now), cid, m.asset_id, start, min(end, now)),
            )
        ]
        return {"component_id": cid, "series": series, "events": events}

    return _read(request, select)
