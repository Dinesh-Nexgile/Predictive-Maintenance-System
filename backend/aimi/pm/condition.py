"""Reproducible assessments and projections over published equipment evidence."""

import json
from uuid import uuid4

from aimi.worker.queue import Handler

from .assessment import (
    RANK,
    Component,
    Signal,
    WarningEvidence,
    asset_condition,
    classify,
    component_condition,
    freshness,
    limit_minutes,
)
from .equipment_api import now as cutoff

PROFILE_JOIN = """LEFT JOIN demo_profile d ON d.id=COALESCE(
   (SELECT json_extract(j.value,'$.profile_id') FROM demo_run r,json_each(r.manifest_json,'$.profiles') j
    WHERE json_extract(j.value,'$.type_id')=t.id),
   (SELECT id FROM demo_profile WHERE type_id=t.id ORDER BY revision DESC LIMIT 1))"""


def input_version(c, data):
    return c.exec_driver_sql(
        "SELECT coalesce(max(seq),1) FROM core_audit_event WHERE object_type='asset' AND object_id=?",
        (data["asset_id"],),
    ).scalar()


def handler():
    return Handler(
        input_version,
        lambda data: data["asset_id"],
        lambda c, data, aid: rebuild(c, cutoff(c), asset_ids=[aid]),
    )


def configuration(c):
    rules = {
        (r.signal_type_id, r.asset_class): r.max_age_min
        for r in c.exec_driver_sql("SELECT * FROM pm_freshness_rule")
    }
    bands = {
        (r.component_type_id, r.signal_type_id, r.operating_condition_id): (
            r.expected_low,
            r.expected_high,
            r.threshold,
            r.direction,
        )
        for r in c.exec_driver_sql("""
        SELECT p.*,t.threshold,t.direction FROM pm_expected_profile p
        LEFT JOIN pm_maintenance_threshold t USING(component_type_id,signal_type_id,operating_condition_id,version_no)
        WHERE p.version_no=COALESCE(
          (SELECT json_extract(j.value,'$.revision') FROM demo_run r,json_each(r.manifest_json,'$.profiles') j
           WHERE json_extract(j.value,'$.type_id')=p.component_type_id),p.version_no)
        ORDER BY p.version_no""")
    }
    return rules, bands


def components(c, aid, now):
    return c.exec_driver_sql(
        f"""SELECT m.*,t.code AS profile,d.domain,d.revision,
       (SELECT method FROM pm_model_result WHERE component_id=m.id AND assessed_at<=?
        ORDER BY assessed_at DESC,rowid DESC LIMIT 1) AS method
       FROM pm_component m JOIN pm_component_type t ON t.id=m.component_type_id
       {PROFILE_JOIN}
       WHERE m.asset_id=? ORDER BY m.name,m.id""",
        (now, aid),
    ).all()


def latest(c, m, now):
    return c.exec_driver_sql(
        """SELECT s.id,s.signal_type_id,t.code,t.name,t.unit,s.is_required,
       o.observed_at,o.received_at,o.operating_condition_id,o.value,o.context_json
       FROM pm_component_signal s JOIN pm_signal_type t ON t.id=s.signal_type_id
       LEFT JOIN pm_observation o ON o.id=(SELECT id FROM pm_observation
           WHERE component_signal_id=s.id AND observed_at BETWEEN ? AND ?
             AND received_at<=? ORDER BY observed_at DESC LIMIT 1)
       WHERE s.component_id=? ORDER BY t.code,s.id""",
        (m.trend_start_at if m.trend_start_at is not None else -62135596800000, now, now, m.id),
    ).all()


def evaluate(c, m, now, asset_class, config, warnings):
    rules, bands = config
    rows = latest(c, m, now)
    previous = c.exec_driver_sql(
        """SELECT * FROM pm_assessment WHERE component_id=?
       AND assessed_at<=? ORDER BY assessed_at DESC,rowid DESC LIMIT 1""",
        (m.id, now),
    ).first()
    old = json.loads(previous.signals_json) if previous else {}
    if not isinstance(old, dict):
        old = {}
    contexts = {r.id: json.loads(r.context_json or "{}") for r in rows}
    epoch = max((ctx.get("epoch", 1) for ctx in contexts.values()), default=1)
    evidence = []
    signals = []
    adverse = []
    deviations = []
    observations = []
    if (
        previous
        and old.get("epoch", 1) == epoch
        and old.get("start") == m.trend_start_at
        and previous.condition in {"watch", "critical"}
    ):
        adverse.append(
            (
                RANK[previous.condition],
                old.get("deviation", 0.0),
                old.get("evidence_at")
                if old.get("evidence_at") is not None
                else previous.assessed_at,
                previous.condition,
            )
        )
    for row in rows:
        context = contexts[row.id]
        current = context.get("epoch", 1) == epoch
        observed = row.observed_at if current else None
        band = bands.get((m.component_type_id, row.signal_type_id, row.operating_condition_id))
        limit = limit_minutes(rules, row.signal_type_id, asset_class)
        state = freshness(now, observed, limit, band is not None)
        condition, deviation = classify(row.value, band) if observed is not None else (None, 0.0)
        evidence.append(Signal(bool(row.is_required), state, condition))
        if state == "current":
            deviations.append(deviation)
            observations.append(observed)
        elif state == "stale" and condition == "critical":
            adverse.append((RANK[condition], deviation, observed, condition))
        signals.append(
            {
                "id": row.id,
                "code": row.code,
                "name": row.name,
                "unit": row.unit,
                "observed_at": observed,
                "received_at": row.received_at if current else None,
                "value": row.value if current else None,
                "context": context if current else {},
                "freshness": state,
                "reason": {
                    "missing": "Missing observation",
                    "stale": "Freshness limit exceeded",
                    "unsupported": "No matching operating profile",
                }.get(state),
                "assessable": state == "current",
            }
        )
    # A read or a rebuild has no authority to clear confirmed warnings. A detector
    # supplies an explicit empty collection when all evidence has cleared.
    if warnings is None:
        warnings = []
        if old.get("start") == m.trend_start_at and old.get("epoch") == epoch:
            warnings = [
                WarningEvidence(m.id, epoch, at, method, level, amount)
                for method, level, at, amount in old.get("warnings", [])
            ]
    confirmed = [
        w
        for w in warnings
        if w.component_id == m.id
        and w.epoch == epoch
        and w.observed_at <= now
        and (m.trend_start_at is None or w.observed_at >= m.trend_start_at)
    ]
    prior = max(adverse, default=(0, 0.0, None, None))
    condition, basis, incomplete = component_condition(evidence, prior[3], confirmed)
    deviation = max(deviations + [w.deviation for w in confirmed], default=0.0)
    at = max(observations + [w.observed_at for w in confirmed], default=None)
    if basis == "last_known":
        deviation, at = prior[1:3]
    snapshot = {
        "signals": signals,
        "epoch": epoch,
        "start": m.trend_start_at,
        "evidence_at": at,
        "deviation": deviation,
        "warnings": sorted([w.method, w.condition, w.observed_at, w.deviation] for w in confirmed),
    }
    changed = (
        not previous
        or old != snapshot
        or (condition, basis, incomplete)
        != (previous.condition, previous.basis, previous.is_incomplete)
    )
    return {
        "id": m.id,
        "name": m.name,
        "profile": m.profile if m.revision else None,
        "revision": m.revision,
        "domain": m.domain,
        "method": m.method,
        "condition": condition,
        "basis": basis,
        "is_incomplete": incomplete,
        "assessed_at": now if changed else previous.assessed_at,
        "signals": signals,
        "snapshot": snapshot,
        "changed": changed,
        "required": bool(m.is_required),
    }


def calculate(c, asset, now, config, warnings=None):
    items = [
        evaluate(c, m, now, asset.asset_class, config, warnings)
        for m in components(c, asset.id, now)
    ]
    state, incomplete, driver = asset_condition(
        [
            Component(
                item["id"],
                item["required"],
                item["condition"],
                item["is_incomplete"],
                item["snapshot"]["deviation"],
            )
            for item in items
        ]
    )
    status = c.exec_driver_sql(
        """SELECT status,observed_at FROM pm_availability_record
        WHERE asset_id=? AND observed_at<=? AND received_at<=?
        ORDER BY observed_at DESC,received_at DESC,rowid DESC LIMIT 1""",
        (asset.id, now, now),
    ).first()
    projection = {
        "condition": state,
        "driving_component_id": driver,
        "is_incomplete": incomplete,
        "assessed_at": max((item["assessed_at"] for item in items), default=None),
        "availability": status.status if status else "unknown",
        "availability_observed_at": status.observed_at if status else None,
    }
    return projection, items


def rebuild(
    c, now: int, *, check=False, asset_ids=None, warnings: tuple[WarningEvidence, ...] | None = None
):
    """Return mismatching assets. --check is strictly read-only even when history is missing."""
    changed = []
    config = configuration(c)
    sql = "SELECT id,asset_class FROM pm_asset"
    args = ()
    if asset_ids is not None:
        sql += " WHERE id IN (SELECT value FROM json_each(?))"
        args = (json.dumps(sorted(asset_ids)),)
    for asset in c.exec_driver_sql(sql + " ORDER BY id", args):
        projection, items = calculate(c, asset, now, config, warnings)
        current = (
            c.exec_driver_sql("SELECT * FROM pm_asset_state WHERE asset_id=?", (asset.id,))
            .mappings()
            .first()
        )
        pending = [item for item in items if item["changed"]]
        if not pending and current == dict(asset_id=asset.id, **projection):
            continue
        changed.append(asset.id)
        if check:
            continue
        for item in pending:
            c.exec_driver_sql(
                "INSERT INTO pm_assessment VALUES (?,?,?,?,?,?,?)",
                (
                    str(uuid4()),
                    item["id"],
                    now,
                    item["condition"],
                    item["basis"],
                    item["is_incomplete"],
                    json.dumps(item["snapshot"], allow_nan=False),
                ),
            )
        c.exec_driver_sql(
            """INSERT INTO pm_asset_state VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(asset_id) DO UPDATE SET condition=excluded.condition,
           driving_component_id=excluded.driving_component_id,is_incomplete=excluded.is_incomplete,
           assessed_at=excluded.assessed_at,availability=excluded.availability,
           availability_observed_at=excluded.availability_observed_at""",
            (asset.id, *projection.values()),
        )
    return changed
