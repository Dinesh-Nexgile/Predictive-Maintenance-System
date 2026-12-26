"""Headless P9 replay using the production simulator, ingestion, evidence and decision services.

SQLite fixture installations are temporary. Each case runs under a separate
transaction rolled back to the same immutable warm-up. Capture calculations
hourly and exercise persisted decisions at warning, crossing and service edges.
This is virtual time. Browser, real-time and signed reviewer checks are separate.
"""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from aimi.core import db, history, identity, permissions
from aimi.core.clock import iso, parse_instant
from aimi.feed.simulation import DAY, DAYS, HOUR, generate_slice
from aimi.pm import (
    alerts,
    anomalies,
    condition,
    evidence,
    fixtures,
    forecast_history,
    ingest,
    runtime,
)
from aimi.pm.catalogue import reference

START = fixtures.START
STATES = ("healthy", "missing", "progressive", "inspection", "corrective")


def cases():
    result = []
    profiles = {p["code"]: p for p in reference()["profiles"]}
    assert len(profiles) == 20 and sum(len(p["signals"]) for p in profiles.values()) == 41
    for code in sorted(profiles):
        for category, kind, slot, days, speed in [
            *(("functional", s, "primary", 7, 4) for s in STATES),
            *(("directional", "progressive", s, 14, 2) for s in ("primary", "alternate")),
            *(("duration", "progressive", "primary", d, k) for d in DAYS for k in (1, 2, 4)),
        ]:
            result.append(
                {
                    "case": f"{category}-{code}-{kind}-{slot}-{days}-{speed}",
                    "category": category,
                    "profile": code,
                    "kind": kind,
                    "slot": slot,
                    "days": days,
                    "speed": speed,
                }
            )
    assert len(result) == len({x["case"] for x in result}) == 440
    return result


def visibility(row):
    """The synthetic feed exposes hourly decisions at the end of the virtual batch."""
    at = parse_instant(row["first_warning"]) if row["first_warning"] else None
    crossing = parse_instant(row["crossing"]) if row["crossing"] else None
    step = 2 * HOUR * row["speed"]
    visible = START + ((at - START + step - 1) // step) * step if at is not None else None
    missed = crossing is not None and (visible is None or visible >= crossing)
    return {
        "visible_warning": iso(visible) if visible is not None else None,
        "visible_missed": missed,
        "visible_lead_hours": (crossing - visible) / HOUR
        if visible is not None and crossing is not None and not missed
        else None,
    }


def install(home, name):
    path = home / (name + ".db")
    db.initialize(path)
    identity.seed_accounts(path, home / (name + ".txt"))

    def setup(c):
        groups = fixtures.ensure_groups(c, name)
        if name != "june":
            uid = c.exec_driver_sql(
                "SELECT id FROM core_user WHERE username='ingest_service'"
            ).scalar_one()
            for group in groups.values():
                permissions.grant(c, history.system(), uid, "INGEST_SERVICE", group)
        return fixtures.seed(c, name, str(uuid4()))

    return path, db.write(path, setup)


def record(h, value):
    h.update(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode())
    h.update(b"\n")


def run_case(c, manifest, component, case, *, trained=False):
    uid = c.exec_driver_sql("SELECT id FROM core_user WHERE username='ingest_service'").scalar_one()
    cid = component["component_id"]
    aid = component["asset_id"]
    sig = next(s for s in component["signals"] if s["slot"] == case["slot"])
    kind = case["kind"]
    days = case["days"]
    scenario = {
        "component_id": cid,
        "profile_id": component["profile_id"],
        "code": "S06" if kind == "missing" else "S05",
        "days": days,
        "state": "running",
        "channels": [sig["code"]],
        "variant": "directional",
        "severity": 1,
        "start_at": START,
    }
    if kind == "missing":
        scenario["variant"] = "default"
    events = []
    if kind in ("inspection", "corrective"):
        events = [
            {"kind": "start", "component_id": cid, "effective_at": START + 5 * DAY + HOUR},
            {"kind": kind, "component_id": cid, "effective_at": START + 5 * DAY + 2 * HOUR},
        ]
    end = START + (2 * DAY if kind in ("healthy", "missing") else (days + 1) * DAY)
    step = case["speed"] * 2 * HOUR
    measurements = hashlib.sha256()
    decisions = hashlib.sha256()
    rows = []
    gaps = 0
    entered = []
    observed = []
    isolated = {**manifest, "components": [component]}
    for start in range(START, end, step):
        until = min(end, start + step)
        data = generate_slice(
            isolated, start, until, [] if kind == "healthy" else [scenario], events, defaults=False
        )
        for row in data["readings"]:
            record(
                measurements,
                [
                    row["observed_at"],
                    row["component_signal_id"],
                    row["value"],
                    row["unit"],
                    row["context"],
                    row["usage_reading"],
                ],
            )
        for row in data["gaps"]:
            record(measurements, [row["observed_at"], row["component_signal_id"], "missing"])
        gaps += len(data["gaps"])
        rows.extend(data["readings"])
        entered.extend(data["statuses"])
    # Same one-hour receipt clock as feed batches, with the same import checks.
    for start in range(0, len(rows), 4500):
        batch = rows[start : start + 4500]
        result = ingest.import_rows(
            c,
            uid,
            batch,
            now=end,
            interval=(START, end),
            queue=False,
            statuses=entered if not start else [],
        )
        assert not result["rejected_count"] and result["accepted_count"] >= len(batch)
    target = next(m for m in evidence.components(c, [aid]) if m.component_id == cid)
    source = evidence.Source(c, target, condition.configuration(c), evidence.limits(c), START, end)
    usage = forecast_history.plans(c, aid)
    first = crossing = None
    final_epoch = 1
    steady_after = 0
    prior = None
    model_scores = known = selections = 0
    failures = set()
    count = 0
    for left in range(START, end, 96 * HOUR):
        frames = [
            (at, [source.packet(at, at)])
            for at in range(left + HOUR, min(end, left + 96 * HOUR) + 1, HOUR)
        ]
        evidence.fill_formulas(frames)
        for at, frame in frames:
            p = frame[0]
            f = p["formula"]
            final_epoch = p["epoch"]
            if final_epoch == 2 and p["fresh"] and not p["statistical"]:
                steady_after += 1
            warnings = [
                (w["issue_group"], w["severity"], w["change_began_at"], w["deviation"])
                for w in p["statistical"]
            ]
            group = case["slot"] + "_drift"
            if first is None and any(w[0] == group for w in warnings):
                first = at
            if f["observed_limit"] and crossing is None:
                crossing = p["observed_at"]
            state = (
                tuple((w[0], w[1]) for w in warnings),
                p["gap"],
                final_epoch,
                bool(f["observed_limit"]),
            )
            record(
                decisions,
                [
                    at,
                    warnings,
                    p["gap"],
                    final_epoch,
                    f["hours"],
                    f["reason"],
                    f["observed_limit"],
                    p["clear_groups"],
                ],
            )
            if trained or state != prior or at == end:
                c.exec_driver_sql("UPDATE core_feed SET batch_to_at=?", (at,))
                decision = runtime.decide(c, p)
                if trained:
                    model_scores += int(decision.get("score") is not None)
                    known += int(bool(decision.get("state", {}).get("known")))
                    selections += int(decision["method"] == "model")
                    if decision.get("fault"):
                        failures.add(decision["fault"])
                    record(
                        decisions,
                        [
                            decision["method"],
                            decision.get("problem_class", None),
                            decision["hours"],
                            decision["reason"],
                        ],
                    )
                anomalies.publish(c, p, decision, set(p["clear_groups"]))
                key, changed = forecast_history.publish(c, p, decision, usage, target.timezone)
                alerts.publish(c, p, decision, key, changed)
                current = (*state, decision["method"]) if trained else state
                if current != prior or at == end:
                    observed.append(
                        [iso(at), list(state[0]), state[1], state[2], state[3], decision["method"]]
                    )
                prior = current
            count += 1
    number = c.exec_driver_sql(
        "SELECT count(*) FROM pm_alert WHERE component_id=?", (cid,)
    ).scalar_one()
    if kind == "healthy":
        passed = not number and not first and not gaps
    elif kind == "missing":
        passed = gaps == 48 and p["gap"] and not number
    elif kind == "corrective":
        passed = bool(
            first and not crossing and final_epoch == 2 and steady_after >= 5 and not warnings
        )
    else:
        passed = bool(number == 1 and first and crossing and first < crossing and final_epoch == 1)
    if trained:
        passed = passed and not failures and bool(model_scores or kind == "missing")
    timing = visibility(
        {
            "first_warning": iso(first) if first else None,
            "crossing": iso(crossing) if crossing else None,
            "speed": case["speed"],
        }
    )
    return {
        **timing,
        "result": "passed" if passed and not timing["visible_missed"] else "failed",
        **(
            {
                "scores": model_scores,
                "confirmed_frames": known,
                "selected_frames": selections,
                "failures": sorted(failures),
            }
            if trained
            else {}
        ),
        "first_warning": iso(first) if first else None,
        "crossing": iso(crossing) if crossing else None,
        "missed": crossing is not None and (first is None or first >= crossing),
        "lead_hours": (crossing - first) / HOUR
        if first and crossing and first < crossing
        else None,
        "direction": sig["direction"],
        "unit": sig["unit"],
        "signal": sig["code"],
        "slots": count,
        "readings": len(rows),
        "gaps": gaps,
        "alerts": number,
        "final_epoch": final_epoch,
        "healthy_after": steady_after,
        "measurement_digest": measurements.hexdigest(),
        "decision_digest": decisions.hexdigest(),
        "transitions": observed,
    }


def verify(output, build, profile=None, category=None, reviewer=None):
    selected = [
        x
        for x in cases()
        if (not profile or x["profile"] in profile) and (not category or x["category"] in category)
    ]
    if not selected or set(profile or ()) - {x["profile"] for x in selected}:
        raise ValueError("Unknown profile or empty selection")
    seen = {}
    emitted, failed = set(), set()
    with (
        tempfile.TemporaryDirectory(prefix="aimi-p9-") as directory,
        output.open("x", encoding="utf8") as stream,
    ):
        for fixture, config in reference()["fixtures"].items():
            available = {code for values in config["parent_profiles"].values() for code in values}
            subset = [x for x in selected if x["profile"] in available]
            if not subset:
                continue
            path, manifest = install(Path(directory), fixture)
            for case in subset:
                code = case["profile"]
                comp = next(p for p in manifest["components"] if p["code"] == code)
                row = {
                    **case,
                    "build": build,
                    "reviewer": reviewer,
                    "run": str(uuid4()),
                    "method": "formula",
                    "revision": comp["revision"],
                    "fixture": fixture,
                    "fixture_digest": manifest["digest"],
                    "profile_digest": comp["digest"],
                    "parent": comp["tag"],
                    "seed": manifest["seed"],
                    "expected": {
                        "healthy": "No alerts",
                        "missing": "48 explicit gaps and incomplete input",
                        "inspection": "Continued wear, same epoch",
                        "corrective": "Fresh healthy epoch",
                        "progressive": "One alert before a directional crossing",
                    }[case["kind"]],
                }
                with db.connect(path) as c:
                    c.exec_driver_sql("BEGIN")
                    try:
                        row.update(run_case(c, manifest, comp, case))
                    finally:
                        c.rollback()
                if case["category"] == "duration":
                    key = (code, case["days"])
                    pair = (row["measurement_digest"], row["decision_digest"])
                    row["speed_parity"] = seen.setdefault(key, pair) == pair
                    if not row["speed_parity"]:
                        row["result"] = "failed"
                emitted.add(row["case"])
                if row["result"] != "passed":
                    failed.add(row["case"])
                print(json.dumps(row, allow_nan=False), file=stream, flush=True)
                print(case["case"], row["result"], flush=True)
    if len(emitted) != len(selected) or failed:
        raise ValueError(
            f"Expected {len(selected)} rows, recorded {len(emitted)}, failed {sorted(failed)}"
        )
    return len(emitted)


def build_id():
    root = Path(__file__).resolve().parents[1]
    commit = (
        subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=root).strip()
        if (root / ".git").exists()
        else "source"
    )
    code = hashlib.sha256()
    for area in ("backend/aimi", "scripts"):
        for path in sorted((root / area).rglob("*.py")):
            record(code, [path.relative_to(root).as_posix(), path.read_text("utf8")])
    return f"{commit}+{code.hexdigest()}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--profile", nargs="+")
    parser.add_argument("--category", choices=("directional", "duration", "functional"), nargs="+")
    parser.add_argument("--reviewer")
    args = parser.parse_args()
    commit = build_id()
    verify(args.output, commit, args.profile, args.category, args.reviewer)
