"""Replay all June scenarios without changing a user's database or starting services."""

import hashlib
import itertools
import json
import tempfile
from pathlib import Path

from aimi.cli import demo
from aimi.core import db
from aimi.feed.simulation import CODES, DAY, DAYS, HOUR, generate_slice
from aimi.pm.fixtures import load_manifest


def _writer(target, start, code, **params):
    return {
        "component_id": target["component_id"],
        "profile_id": target["profile_id"],
        "start_at": start,
        "code": code,
        **params,
    }


def replay(manifest, target, code):
    start = manifest["start_at"]
    writers = [_writer(target, start, code)]
    events = []
    if code in {"S10", "S11", "S12", "S13"}:
        writers.append(_writer(target, start, "S02"))
        # A deferral produces no physical event. Test the work interface with
        # explicit event inputs, without inventing an application decision.
        kind = {"S10": "corrective", "S11": "inspection", "S13": "replacement"}.get(code)
        if kind:
            events = [
                {
                    "component_id": target["component_id"],
                    "kind": action,
                    "effective_at": start + n * HOUR,
                }
                for action, n in (("start", 6), (kind, 9))
            ]

    def simulate(left, right):
        return generate_slice(
            manifest, start + left * HOUR, start + right * HOUR, writers, events, defaults=False
        )

    full = simulate(0, 72)
    expected = {key: full[key] for key in ("readings", "gaps", "statuses")}
    assert full["expected"] == 72 * 60 == len(full["readings"]) + len(full["gaps"])
    for speed in (1, 2, 4):
        boundaries = sorted(set(range(0, 72, speed * 2)) | {3, 6, 9, 23, 24, 33, 57, 72})
        parts = [simulate(left, right) for left, right in itertools.pairwise(boundaries)]
        for key, rows in expected.items():
            assert [row for part in parts for row in part[key]] == rows, (code, speed, key)
    encoded = json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()
    return {
        "observations": len(full["readings"]),
        "gaps": len(full["gaps"]),
        "statuses": len(full["statuses"]),
        "digest": hashlib.sha256(encoded).hexdigest(),
    }


def crossings(manifest, target, severities):
    start = manifest["start_at"]
    hours = target["hours_per_day"]
    signals = {s["code"]: s["component_signal_id"] for s in target["signals"]}

    def measured(writer, index, channel):
        day, hour = divmod(index, hours)
        at = start + day * DAY + hour * HOUR
        rows = generate_slice(manifest, at, at + HOUR, [writer], defaults=False)["readings"]
        return next(r["value"] for r in rows if r["component_signal_id"] == signals[channel])

    checks = 0
    for days in sorted(DAYS):
        for severity in severities:
            # The reference pump runs ten hours per day. At these severities
            # every crossing coincides with the start of an operating hour.
            index = int(days * hours / severity)
            for code, channel, limit in (
                ("S02", "V", 7),
                ("S03", "T", 95),
                ("S04", "P", 120),
                ("S05", "V", 7),
            ):
                writer = _writer(target, start, code, days=days, severity=severity)
                previous = measured(writer, index - 1, channel)
                assert previous > limit if code == "S04" else previous < limit, (
                    code,
                    days,
                    severity,
                )
                assert measured(writer, index, channel) == limit, (code, days, severity)
                checks += 1
    return checks


def verify(manifest):
    assert manifest["fixture"] == "june" and manifest["slots_per_hour"] == 60
    assert len(manifest["components"]) == 24 and len(CODES) == 14
    pump = next(comp for comp in manifest["components"] if comp["key"] == "LV-07:L01")
    assert pump["hours_per_day"] == 10
    severities = [0.25, 0.5, 1, 2]
    return {
        "seed": manifest["seed"],
        "hours": 72,
        "channels": 60,
        "speeds": [1, 2, 4],
        "durations": sorted(DAYS),
        "severity": severities,
        "split_comparisons": len(CODES) * 3,
        "crossings": crossings(manifest, pump, severities),
        "scenarios": {code: replay(manifest, pump, code) for code in sorted(CODES)},
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="aimi-scenarios-") as directory:
        home = Path(directory)
        demo.prepare(home)
        with db.connect(home / "aimi.db") as connection:
            run = load_manifest(connection)
    print(json.dumps(verify(run), indent=2))
