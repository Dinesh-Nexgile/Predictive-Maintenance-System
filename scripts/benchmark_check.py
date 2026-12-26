"""Measurement accounting for the P12 laptop round. No clocks or service calls."""

import itertools
import math

HOUR = 3_600_000
DURATION = 30 * 60
PAGES = ("equipment", "readiness")
RAM = 4_000_000_000


def measured(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def stats(values):
    values = sorted(v for v in values if measured(v))
    return {
        "count": len(values),
        "p95": values[math.ceil(0.95 * len(values)) - 1] if values else None,
        "max": max(values) if values else None,
    }


def slots(channels, start, end, observations, gaps):
    """Count each (signal, hour) once, including partial hours at a boundary."""
    expected = {(key, t) for t in range(start, end, HOUR) for key in channels}
    received = set()
    for key, t, receipt in observations:
        if receipt != min(end, t + HOUR) or (key, t) in received:
            return False
        received.add((key, t))
    return (
        len(set(gaps)) == len(gaps)
        and received.isdisjoint(gaps)
        and received.union(gaps) == expected
    )


def ledger_ok(session):
    rows = session["batches"]
    if not rows:
        return False
    boundary = at = session["start_at"]
    for seq, row in enumerate(rows, 1):
        if boundary == at:
            boundary += 8 * HOUR
        if (
            row["seq"] != seq
            or row["start_at"] != at
            or not at < row["end_at"] <= boundary
            or not row["slots_ok"]
            or row["received"] + row["missing"] != row["expected"]
            or not row["ordered"]
        ):
            return False
        at = row["end_at"]
    return (
        (boundary == at or session["carry_to"] == boundary)
        and at == session["end_at"]
        and len(rows) == session["processed"] == session["committed"]
        and session["db_ok"]
    )


def summarize(session):
    """Use the worst observed page per commit, including a coalesced refresh."""
    rows = session["batches"]
    samples = session["samples"]
    session["completion_seconds"] = stats(
        r["completion_s"] for r in rows if r["completion_s"] is not None
    )
    session["visibility_seconds"] = stats(
        max(r["visibility_s"].values())
        for r in rows
        if set(r["visibility_s"]) == set(PAGES) and all(map(measured, r["visibility_s"].values()))
    )
    session["queue_depth"] = stats(x["queue"] for x in samples)
    session["memory_bytes"] = stats(x["rss_bytes"] for x in samples if x.get("rss_bytes"))
    session["ledger_ok"] = ledger_ok(session)
    session["hours"] = (session["end_at"] - session["start_at"]) / HOUR
    session["slots"] = sum(row["expected"] for row in rows)


def judge(report):
    """Fail a missed threshold even if other samples would mask it."""
    gates = {}

    def check(name, value, complete=True):
        gates[name] = "blocked" if not complete else "passed" if value else "failed"

    env = report["environment"]
    check("cores", (env.get("physical_cores") or 0) >= 4, bool(env.get("physical_cores")))
    check("ram", env.get("ram_bytes", 0) >= 16_000_000_000, "ram_bytes" in env)
    check("disk", env.get("free_disk_bytes", 0) >= 10_000_000_000, "free_disk_bytes" in env)
    check("browser", bool(env.get("browser")), bool(env.get("browser")))
    check("measurements", not report["errors"], not report["errors"])
    check("full_round", report["mode"] == "full", report["mode"] == "full")
    for key, trials, metric, threshold in (
        ("starts", 5, "max", 30),
        ("resets", 5, "max", 20),
        ("exports", 20, "p95", 10),
    ):
        series = stats(item["seconds"] for item in report[key])
        report[key + "_seconds"] = series
        check(
            key, (series[metric] or 0) <= threshold, series["count"] == len(report[key]) == trials
        )
    check(
        "export_rows",
        all(x["rows"] == 1000 and x["verified"] for x in report["exports"]),
        len(report["exports"]) == 20,
    )
    sessions = report["sessions"]
    check("distinct_runs", len({s["run_id"] for s in sessions}) == 5, len(sessions) == 5)
    check("fixture", len({s["digest"] for s in sessions}) == 1, len(sessions) == 5)
    for index, session in enumerate(sessions, 1):
        # Recompute the aggregates from the evidence, including during #86.
        summarize(session)
        prefix = f"session_{index}."
        count = len(session["batches"])
        samples = session["samples"]
        length = session["duration_s"]
        check(prefix + "duration", length >= DURATION and session["uninterrupted"])
        check(prefix + "ledger", session["ledger_ok"])
        starts = [0, *(s["elapsed_s"] for s in samples)]
        covered = (
            bool(samples)
            and length - starts[-1] <= 5
            and all(0 <= b - a <= 5 for a, b in itertools.pairwise(starts))
        )
        check(
            prefix + "memory",
            (session["memory_bytes"]["max"] or 0) <= RAM,
            covered and session["memory_bytes"]["count"] == len(samples),
        )
        check(
            prefix + "queue",
            (session["queue_depth"]["max"] or 0) <= 1 and session["drained"],
            covered and session["queue_depth"]["count"] == len(samples),
        )
        for key, metric, threshold in (
            ("completion_seconds", "p95", 3),
            ("visibility_seconds", "max", 5),
        ):
            summary = session[key]
            check(
                prefix + key,
                (summary[metric] or 0) <= threshold,
                count and summary["count"] == count,
            )
    report["gates"] = gates
    if report["mode"] == "smoke" or "blocked" in gates.values():
        report["status"] = "blocked"
    elif "failed" in gates.values():
        report["status"] = "failed"
    else:
        report["status"] = "passed"
