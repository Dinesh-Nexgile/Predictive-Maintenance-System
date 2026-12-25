"""Site-local projection mathematics, with no database or synthetic clock access."""

from collections import Counter
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from aimi.core.clock import EPOCH, iso


def midnight(day, zone):
    return (datetime.combine(day, time(), ZoneInfo(zone)).astimezone(UTC) - EPOCH) // timedelta(
        milliseconds=1
    )


def limits(day, zone):
    return midnight(day, zone), midnight(day + timedelta(days=1), zone)


def current(parents):
    unique = {p["id"]: p for p in parents}
    condition = Counter(p["condition"] for p in unique.values())
    states = Counter(p["availability"] for p in unique.values())
    clocks = {}
    for field in ("assessed_at", "availability_observed_at"):
        values = [p[field] for p in unique.values() if p[field] is not None]
        clocks[field] = {
            "oldest": iso(min(values)) if values else None,
            "newest": iso(max(values)) if values else None,
        }
    n = len(unique)
    return {
        "total": n,
        "available": states["known_available"],
        "unavailable": states["known_unavailable"],
        "unknown": states["unknown"],
        "percentage": 100 * states["known_available"] / n if n else None,
        "condition": {s: condition[s] for s in ("healthy", "watch", "critical", "unassessed")},
        "sources": clocks,
    }


def loss_effect(included, projected, minimum):
    """Classify the margin *after* the extra asset loss."""
    if not included:
        return 0
    if minimum is None:
        return None
    return 3 if projected - 1 < minimum else 2 if projected - 1 == minimum else 1


def daily(parents, day, intervals, commitments, minimum, *, proposed=(), evaluated=None):
    """Use half-open instants, even on 23 and 25 hour site-local days."""
    assets = {a["id"]: a for a in parents}
    zones = {a["timezone"] for a in assets.values()}
    ranges = {zone: limits(day, zone) for zone in zones}

    def overlaps(row, parent):
        start, end = ranges[parent["timezone"]]
        return row["start_at"] < end and row["end_at"] > start

    available = set()
    unknown = set()
    for key, parent in assets.items():
        status = parent["availability"]
        if status == "unknown":
            unknown.add(key)
        elif status == "known_available" or (
            parent.get("return_at") is not None
            and parent["return_at"] <= ranges[parent["timezone"]][0]
        ):
            available.add(key)
    confirmed = set()
    jobs = {}
    for row in intervals:
        key = row["asset_id"]
        if key in assets and overlaps(row, assets[key]):
            confirmed.add(key)
            if row.get("job_id"):
                jobs.setdefault(key, set()).add(row["job_id"])
    available -= confirmed
    extra = {key for key in proposed if key in assets}
    remaining = available - extra
    required = {
        r["id"]: r["required_assets"]
        for r in commitments
        if any(
            a["asset_group_id"] == r["asset_group_id"]
            and (r["asset_id"] is None or r["asset_id"] == key)
            and overlaps(r, a)
            for key, a in assets.items()
        )
    }
    due = {
        key
        for key, a in assets.items()
        if a.get("early_date") and a["early_date"] <= day.isoformat()
    }
    work = {key for key, a in assets.items() if a.get("has_work")}
    # A booking on an auxiliary component does not cover propulsion risk.
    outstanding = {
        key
        for key in due
        if key not in work
        or any(
            not f["booked"] and f["date"] <= day.isoformat()
            for f in assets[key].get("forecasts", ())
        )
    }
    exposure = outstanding & remaining
    margin = None if minimum is None else len(remaining) - minimum
    return {
        "date": day.isoformat(),
        "total": len(assets),
        "minimum": minimum,
        "available": len(remaining),
        "available_ids": sorted(remaining),
        "unknown": sorted(unknown),
        "outages": sorted(confirmed),
        "proposed": sorted(extra),
        "exposure": sorted(exposure),
        "margin": margin,
        "loss_effect": loss_effect(evaluated in available, len(available), minimum),
        "commitments": required,
        "needed": sorted(due | work),
        "confirmed_work": sorted(work),
        "outstanding": sorted(outstanding),
        "shortfall": None if margin is None else max(0, -margin),
        "exposed_shortfall": None if margin is None else max(0, len(exposure) - margin),
        "contributors": [
            {"asset_id": key, "jobs": sorted(jobs.get(key, ())), "forecast": key in exposure}
            for key in sorted((assets.keys() - remaining) | exposure)
            if margin is not None and margin < len(exposure)
        ],
    }


def ranked(days):
    counts = Counter(row["asset_id"] for item in days for row in item["contributors"])
    for item in days:
        for row in item["contributors"]:
            row["days"] = counts[row["asset_id"]]
        item["contributors"].sort(key=lambda r: (-r["days"], r["asset_id"]))
    return days
