"""Immutable forecast revisions and accessible scheduling boundaries."""

import json
from uuid import uuid4

from aimi.core import commands, history
from aimi.core.clock import iso
from aimi.core.errors import Problem

from . import calendar
from .forecasting import valid


def plans(c, aid):
    return [
        dict(row, is_reliable=bool(row["is_reliable"]))
        for row in c.exec_driver_sql(
            """
        SELECT id,asset_id,from_date,to_date,daily_usage,is_reliable,version
        FROM pm_usage_plan WHERE asset_id=? ORDER BY from_date,id""",
            (aid,),
        ).mappings()
    ]


def _cause(old, prior, metadata, method, usage):
    if not old:
        return "first"
    if prior.get("epoch") != metadata["epoch"] or prior.get("start") != metadata["start"]:
        return "work_completed"
    if (
        prior.get("revision") != metadata["revision"]
        or prior.get("threshold_version") != metadata["threshold_version"]
    ):
        return "threshold"
    if json.loads(old.usage_assumption_json or "[]") != usage:
        return "usage"
    if old.method != method:
        return "method"
    return "condition"


def _obligation(prior, old, today):
    overdue = prior.get("first_overdue_act_by_date")
    if not old:
        return None
    dates = [
        day
        for day in (overdue, old.act_by_date, prior.get("formula_act_by_date"))
        if day and day < today
    ]
    return min(dates, default=None)


def _inputs(packet, decision):
    formula = packet["formula"]
    signal_id = decision.get("signal_id") or formula.get("signal_id")
    channel = next((ch for ch in packet["channels"] if ch["signal_id"] == signal_id), {})
    sample = channel["samples"][-1] if channel.get("samples") else {}
    meta = {
        k: sample.get(k)
        for k in ("threshold", "threshold_id", "threshold_version", "lead_time_days", "direction")
    }
    meta.update(
        signal_id=signal_id,
        unit=channel.get("unit"),
        epoch=packet["epoch"],
        revision=packet["revision"],
        start=packet.get("trend_start_at"),
        observed_limit=formula["observed_limit"],
        is_incomplete=formula["is_incomplete"],
    )
    if decision.get("demo_mode"):
        meta.update(
            demo_mode=decision["demo_mode"], demo_mode_version=decision["demo_mode_version"]
        )
    return meta


def _range(metadata, packet, decision, usage, zone, issued, hours):
    formula = packet["formula"]
    independent = formula["hours"]
    lead = metadata["lead_time_days"]
    mapped = calendar.schedule(issued, hours, usage, zone, lead)
    alternative = mapped
    if decision["method"] == "model":
        alternative = calendar.schedule(
            packet["observed_at"], independent, usage, zone, formula.get("lead_time_days")
        )
    finishes = [m["finish_at"] for m in (mapped, alternative) if m["finish_at"] is not None]
    tighter = alternative["finish_at"] is not None and (
        mapped["finish_at"] is None or alternative["finish_at"] < mapped["finish_at"]
    )
    metadata.update({k: v for k, v in mapped.items() if k.endswith("_reason")})
    metadata.update(
        formula_early=independent[0] if independent else None,
        formula_early_date=alternative["early_date"],
        formula_act_by_date=alternative["act_by_date"],
        conservative_finish_at=iso(min(finishes)) if finishes else None,
        unconfirmed=not finishes or not mapped["act_by_date"] or not metadata["threshold_id"],
        timing_review=metadata["observed_limit"]
        or tighter
        or decision.get("reason") == "earlier_statistical_deadline"
        or bool(hours and hours[0] == 0),
    )
    return mapped


def _evidence(packet, decision, metadata):
    ids = decision.get("evidence_ids") or packet["formula"]["evidence_ids"]
    keys = set(ids)
    timestamps = [
        s["observed_at"] for ch in packet["channels"] for s in ch["samples"] if s["id"] in keys
    ]
    metadata.update(
        evidence_ids=ids,
        evidence_from=iso(min(timestamps)) if timestamps else None,
        evidence_to=iso(max(timestamps)) if timestamps else None,
    )


def publish(c, packet, decision, usage, zone, *, make_id=uuid4):
    cid = packet["component_id"]
    at = packet["cutoff"]
    issued = decision.get("issued_at") or at
    issued_usage = decision.get("issued_usage")
    method = decision["method"]
    hours = decision.get("hours")
    if hours is not None and not valid(hours):
        raise ValueError("A decision requires a finite ordered hours triple.")
    if packet["formula"]["observed_limit"] and (not hours or hours[-1] != 0 or method != "formula"):
        raise ValueError("The observed limit is authoritative.")
    metadata = _inputs(packet, decision)
    old = c.exec_driver_sql(
        """SELECT * FROM pm_forecast WHERE component_id=?
                       ORDER BY version_no DESC LIMIT 1""",
        (cid,),
    ).first()
    prior = json.loads(old.uncertainty_json) if old else {}
    today = calendar.local(at, zone).date().isoformat()
    overdue = _obligation(prior, old, today)
    mapped = _range(metadata, packet, decision, usage, zone, issued, hours)
    overdue = min(
        (
            day
            for day in (overdue, mapped["act_by_date"], metadata["formula_act_by_date"])
            if day and day < today
        ),
        default=None,
    )
    if hours:
        reason = None
        review = "Inspect immediately" if metadata["observed_limit"] else None
    else:
        reasons = (packet["formula"]["reason"], decision.get("reason"))
        if decision.get("demo_mode") == "trained_models":
            reasons = reasons[::-1]
        reason = next((value for value in reasons if value), "Insufficient trend inputs")
        review = "Inspect the component and review current signal coverage."
    cause = _cause(old, prior, metadata, method, usage)
    metadata.update(
        uncertainty="Calibrated prediction range"
        if method == "model"
        else "Observed maintenance limit"
        if metadata["observed_limit"]
        else "Theil–Sen slope sensitivity range"
        if hours
        else "No range available",
        assumptions=", ".join(
            f"{p['from_date']} to {p['to_date']} at {p['daily_usage']:g} h/day"
            + ("" if p["is_reliable"] else " (unreliable)")
            for p in usage
        )
        or "No usage plan",
        first_overdue_act_by_date=overdue,
    )
    if method == "model" and decision.get("q") is not None:
        metadata["q"] = decision["q"]
    fingerprint = commands.digest(
        [
            metadata,
            usage,
            method,
            hours,
            reason,
            mapped,
            issued if hours else None,
            issued_usage if hours else None,
            (decision.get("evidence_ids") or packet["formula"]["evidence_ids"]) if hours else None,
        ]
    )
    if prior.get("fingerprint") == fingerprint:
        return old.id, False
    metadata.update(fingerprint=fingerprint, revised_at=iso(at))
    _evidence(packet, decision, metadata)
    key = str(make_id())
    version = old.version_no + 1 if old else 1
    c.exec_driver_sql(
        """INSERT INTO pm_forecast(id,component_id,version_no,issued_at,status,
        unavailable_reason,next_review_action,threshold_id,issued_usage,remaining_early,
        remaining_expected,remaining_late,early_date,expected_date,late_date,act_by_date,
        usage_assumption_json,uncertainty_json,change_cause,method,model_result_id)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            key,
            cid,
            version,
            issued,
            "available" if hours else "unavailable",
            reason,
            review,
            metadata["threshold_id"],
            issued_usage,
            *(hours or (None, None, None)),
            mapped["early_date"],
            mapped["expected_date"],
            mapped["late_date"],
            mapped["act_by_date"],
            json.dumps(usage),
            json.dumps(metadata, allow_nan=False),
            cause,
            method,
            decision["model_result_id"],
        ),
    )
    history.record(
        c,
        history.system(),
        "forecast.issue",
        "forecast",
        key,
        group=packet["asset_group_id"],
        after={
            "component_id": cid,
            "version": version,
            "cause": cause,
            "issued_at": iso(issued),
            "method": method,
            "result_id": decision["model_result_id"],
        },
    )
    return key, True


def _view(row, today, current):
    meta = json.loads(row["uncertainty_json"])
    for key in ("start", "fingerprint"):
        meta.pop(key, None)
    consumption = None
    if (
        current
        and current.usage_reading is not None
        and row["issued_usage"] is not None
        and current.epoch == meta["epoch"]
    ):
        consumption = max(0.0, current.usage_reading - row["issued_usage"])
    dates = [
        d
        for d in (
            row["act_by_date"],
            meta.get("formula_act_by_date"),
            meta.get("first_overdue_act_by_date"),
        )
        if d and d < today
    ]
    meta.update(
        consumed_usage=consumption,
        overdue=bool(dates),
        first_overdue_act_by_date=min(dates, default=None),
    )
    result = {
        k: v for k, v in row.items() if k not in ("usage_assumption_json", "uncertainty_json")
    }
    result["issued_at"] = iso(result["issued_at"])
    return {**result, **meta}


def page(c, cid, asset, at, limit, cursor):
    if cursor and (
        not cursor.isascii() or not cursor.isdecimal() or len(cursor) > 18 or int(cursor) <= 0
    ):
        raise Problem(422, "VALIDATION_FAILED")
    current = c.exec_driver_sql(
        """SELECT o.usage_reading,coalesce(json_extract(o.context_json,'$.epoch'),1) AS epoch
        FROM pm_component_signal s JOIN pm_observation o ON o.id=(
           SELECT id FROM pm_observation WHERE component_signal_id=s.id AND observed_at<=?
             AND received_at<=? ORDER BY observed_at DESC LIMIT 1)
        WHERE s.component_id=? ORDER BY o.observed_at DESC,s.id LIMIT 1""",
        (at, at, cid),
    ).first()
    total = c.exec_driver_sql(
        "SELECT count(*) FROM pm_forecast WHERE component_id=?", (cid,)
    ).scalar()
    rows = (
        c.exec_driver_sql(
            """SELECT * FROM pm_forecast WHERE component_id=?
           AND version_no<? ORDER BY version_no DESC LIMIT ?""",
            (cid, int(cursor) if cursor else 2**63 - 1, limit + 1),
        )
        .mappings()
        .all()
    )
    anomalies = list(
        c.exec_driver_sql(
            "SELECT id FROM pm_anomaly WHERE component_id=? ORDER BY detected_at,id", (cid,)
        ).scalars()
    )
    today = calendar.local(at, asset.timezone).date().isoformat()
    return {
        "component_id": cid,
        "timezone": asset.timezone,
        "anomaly_ids": anomalies,
        "plans": plans(c, asset.asset_id),
        "items": [_view(row, today, current) for row in rows[:limit]],
        "next_cursor": str(rows[limit - 1]["version_no"]) if len(rows) > limit else None,
        "total": total,
    }
