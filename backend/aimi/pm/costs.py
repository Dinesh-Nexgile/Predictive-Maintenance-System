"""PM-F09. Integer amounts, clipped parent outages and attributed cost lines."""

from collections import defaultdict

CURRENCY = "INR"
MINUTE = 60000


def union(periods):
    """Return distinct minutes after union, including one partially elapsed minute."""
    total = 0
    previous = None
    for start, end in sorted(periods):
        if end <= start:
            raise ValueError("Invalid outage interval")
        total += end - start if previous is None else max(0, end - max(start, previous))
        previous = end if previous is None else max(previous, end)
    return (total + MINUTE - 1) // MINUTE


def _charge(minutes, rate):
    if rate is None or minutes is None:
        return None
    return (minutes * rate + 30) // 60


def _total(lines):
    missing = [v["kind"] for v in lines if v["amount_minor"] is None]
    return {
        "total_minor": sum(v["amount_minor"] or 0 for v in lines),
        "missing": sorted(set(missing)),
        "status": "Partial" if missing else "Complete",
        "lines": lines,
    }


def _planned_line(row, projected, labour_rate):
    """Use a recorded price or effort before substituting a planned cost."""
    if row.get("amount_minor") is not None:
        return {**row, "basis": "recorded"}
    kind = row["kind"]
    if kind == "labour" and row.get("labour_min") is not None:
        return {
            **row,
            "amount_minor": _charge(row["labour_min"], labour_rate),
            "basis": "estimated",
        }
    labour = projected.get("labour_min") if kind == "labour" else None
    amount = _charge(labour, labour_rate) if kind == "labour" else projected.get(kind + "_minor")
    return {**row, "labour_min": labour, "amount_minor": amount, "basis": "projected"}


def compare(assets, jobs, charges, assumption, days):
    """Use identical parent sets for both estimates. Never extrapolate across groups."""
    periods = defaultdict(list)
    actual = defaultdict(list)
    job_ids = set()
    stops = set()
    for job in jobs:
        aid = job["asset_id"]
        left, right = assets[aid]
        start, end = max(left, job["start_at"]), min(right, job["end_at"])
        if end <= start:
            continue
        periods[aid].append((start, end))
        if job["basis"] == "recorded":
            actual[aid].append((start, end))
        job_ids.add(job["id"])
        if job.get("shared_stop_id"):
            stops.add(job["shared_stop_id"])
    observed = sum(union(x) for x in actual.values())
    minutes = sum(union(x) for x in periods.values())
    labour_rate = assumption["labour_rate_minor"]
    rate = assumption["hourly_downtime_minor"]
    inputs = assumption["projected"]
    entries = {}
    for row in charges:
        if row["job_id"] not in job_ids and row["shared_stop_id"] not in stops:
            continue
        if row["currency"] != CURRENCY:
            raise ValueError("Costs use different currencies")
        entries[row["id"]] = _planned_line(row, inputs, labour_rate)
    lines = list(entries.values())
    for job in jobs:
        if job["id"] not in job_ids:
            continue
        for kind in ("parts", "labour", "other"):
            if any(
                v["kind"] == kind
                and (
                    v["job_id"] == job["id"]
                    or (
                        v.get("shared_stop_id") and v["shared_stop_id"] == job.get("shared_stop_id")
                    )
                )
                for v in lines
            ):
                continue
            lines.append(_planned_line({"kind": kind, "job_id": job["id"]}, inputs, labour_rate))
    lines.append({"kind": "downtime", "amount_minor": _charge(minutes, rate), "basis": "estimated"})
    # The first fixed service is due on the first day in the comparison period.
    count = len(assets)
    if assumption["alternative"] == "fixed_interval":
        step = assumption["interval_days"]
        count *= 1 + (days - 1) // step
    other_minutes = count * assumption["downtime_min"]
    alternative = []
    for kind in ("downtime", "labour", "parts", "other"):
        if kind == "labour":
            amount = _charge(assumption["labour_min"], labour_rate)
        elif kind == "downtime":
            amount = _charge(assumption["downtime_min"], rate)
        else:
            amount = assumption[kind + "_minor"]
        alternative.append(
            {
                "kind": kind,
                "amount_minor": None if amount is None else count * amount,
                "basis": "assumed",
            }
        )
    left, right = _total(lines), _total(alternative)
    delta = (
        None if left["missing"] or right["missing"] else right["total_minor"] - left["total_minor"]
    )
    saved = other_minutes - minutes
    return {
        "currency": CURRENCY,
        "planned": {
            **left,
            "downtime_min": minutes,
            "observed_min": observed,
            "projected_min": minutes - observed,
            "basis": "recorded" if observed == minutes else "projected",
            "job_ids": sorted(job_ids),
            "shared_stops": sorted(stops),
        },
        "alternative": {
            **right,
            "events": count,
            "downtime_min": other_minutes,
            "basis": "assumed",
        },
        "difference": {
            "basis": "estimated",
            "minutes": saved,
            "amount_minor": delta,
            "message": "The alternative is estimated to be better"
            if saved < 0 or (delta is not None and delta < 0)
            else None,
        },
    }
