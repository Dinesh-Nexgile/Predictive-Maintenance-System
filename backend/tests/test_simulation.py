"""Offline physics independent of identifiers, elapsed real time or batch size."""

from copy import deepcopy
from uuid import uuid4

import pytest
from aimi.feed.simulation import (
    DAY,
    DAYS,
    HOUR,
    generate_slice,
    script_digest,
    validate_scenario,
    writer_keys,
)
from aimi.pm.catalogue import reference
from aimi.pm.fixtures import START


def fleet(*keys):
    profiles = {p["code"]: p for p in reference()["profiles"]}
    components = []
    for key in keys or ["LV-07:L01", "LV-07:L02", "LV-08:L01", "LV-05:L01"]:
        tag, code = key.split(":")
        profile = profiles[code]
        signals = [{**s, "component_signal_id": key + ":" + s["code"]} for s in profile["signals"]]
        components.append(
            {
                "code": code,
                "key": key,
                "profile_id": code,
                "component_id": key,
                "asset_id": tag,
                "hours_per_day": profile["hours_per_day"],
                "environment": "standard",
                "signals": signals,
            }
        )
    return {
        "fixture": "june",
        "seed": 20260601,
        "start_at": START,
        "script_digest": script_digest("june"),
        "components": components,
        "conditions": {f"STANDARD_{key}": key for key in ("LOW", "HIGH", "STARTUP", "STOPPED")},
    }


PUMP = "LV-07:L01"
OTHER = "LV-08:L01"
FAN = "LV-07:L02"


def scenario(code, component=PUMP, **extra):
    return dict(
        code=code,
        component_id=component,
        profile_id=component.split(":")[1],
        start_at=START,
        **extra,
    )


def sample(m, at, *scenarios, defaults=False, events=()):
    result = generate_slice(m, at, at + HOUR, scenarios, events, defaults=defaults)
    return {r["component_signal_id"]: r for r in result["readings"]}


def value(rows, sig="V", component=PUMP):
    return rows[component + ":" + sig]["value"]


def test_reference_crossings_and_observed_context_only():
    m = fleet()
    for completed in (60, 70, 71, 139, 140):
        day, hour = divmod(completed, 10)
        at = START + (2 + day) * DAY + hour * HOUR
        actual = sample(m, at, defaults=True)
        healthy = sample(m, at)
        assert actual[PUMP + ":V"]["usage_reading"] == 620 + completed
        assert value(actual, "P") == value(healthy, "P")
        if completed <= 70:
            assert value(actual, "T") == value(healthy, "T")
        elif hour:
            assert value(healthy, "T") < value(actual, "T") <= 70
        if completed < 140:
            assert value(actual) < 7
        else:
            assert value(actual) == 7 and at == START + 16 * DAY
        assert actual[FAN + ":V"] == healthy[FAN + ":V"]
        assert set(actual[PUMP + ":V"]["context"]) == {
            "state",
            "epoch",
            "environment",
            "load",
            "ambient",
            "usage_increment",
        }
    # End of shift on June 8 and 9. No overnight increment or secondary change.
    for day, n in ((7, 60), (8, 70)):
        at = START + day * DAY + 10 * HOUR
        actual = sample(m, at, defaults=True)
        assert actual[PUMP + ":V"]["usage_reading"] == 620 + n
        assert actual[PUMP + ":V"]["context"]["state"] == "stopped"
        assert value(actual, "T") == value(sample(m, at), "T")
    assert "LV-05:L01:T" not in actual


@pytest.mark.parametrize("days", DAYS)
@pytest.mark.parametrize("severity", [0.25, 1, 2])
def test_direction_and_progress(days, severity):
    m = fleet()
    decline = scenario("S04", days=days, severity=severity)
    rise = scenario("S05", days=days, severity=severity)
    hours = int(days * 10 / severity)
    day, index = divmod(hours, 10)
    end = START + day * DAY + index * HOUR
    previous = end - HOUR if index else end - 15 * HOUR
    before = sample(m, previous, decline, rise)
    crossing = sample(m, end, decline, rise)
    assert value(before, "P") > 120 and value(before) < 7
    assert value(crossing, "P") == 120 and value(crossing) == 7
    assert value(crossing, "T") == value(sample(m, end), "T")


def test_shift_noise_bounds_and_canonical_resume():
    m = fleet()
    end = START + 3 * DAY
    full = generate_slice(m, START, end)
    for speed in (2, 4, 8):
        batches = [
            generate_slice(m, at, min(end, at + speed * HOUR))
            for at in range(START, end, speed * HOUR)
        ]
        for key in ("readings", "gaps", "statuses"):
            assert [row for batch in batches for row in batch[key]] == full[key]
    changed = deepcopy(m)
    for component in changed["components"]:
        for key in ("component_id", "asset_id", "profile_id"):
            component[key] = str(uuid4())
        for signal in component["signals"]:
            signal["component_signal_id"] = str(uuid4())
    assert generate_slice(changed, START, end)["digest"] == full["digest"]
    assert generate_slice({**m, "seed": 999}, START, end)["digest"] != full["digest"]
    base = generate_slice(m, START, end, [scenario("S01")], defaults=False)
    for row in base["readings"]:
        if row["component_signal_id"] != PUMP + ":V":
            continue
        day, hour = divmod((row["observed_at"] - START) // HOUR, 24)
        context = row["context"]
        assert context["state"] == ("startup" if not hour else "steady" if hour < 10 else "stopped")
        assert context["usage_increment"] == int(hour < 10)
        baseline = 3 if not hour else 2.5 if day % 2 else 1.5
        assert abs(row["value"] - baseline) <= 0.04
        assert row["usage_reading"] == 600 + 10 * day + min(hour, 10)
    with pytest.raises(ValueError):
        generate_slice({**m, "script_digest": "changed"}, START, end)
    with pytest.raises(ValueError):
        generate_slice(m, end, START)


def test_writer_validation_and_implicit_channels():
    m = fleet()
    assert writer_keys(m, scenario("S09")) == {(PUMP, "V"), (PUMP, "T"), (OTHER, "P")}
    for invalid in [
        scenario("S00"),
        scenario("S99"),
        scenario("S02", FAN),
        scenario("S04", FAN),
        scenario("S03", channels=["V"]),
        scenario("S05", channels=["P"]),
        scenario("S05", channels=["T"], variant="directional"),
        scenario("S05", variant="unknown"),
        scenario("S05", variant="directional"),
        scenario("S06", channels=["D"]),
        scenario("S06", channels=["V", "T"]),
        scenario("S01", channels=["V", "V"]),
        scenario("S01", channels="V"),
        scenario("S04", days=13),
        scenario("S03", severity=0.2499),
        scenario("S03", severity=2.001),
        scenario("S03", severity=float("nan")),
        {**scenario("S02"), "profile_id": "M01"},
        {**scenario("S02"), "component_id": "missing"},
    ]:
        with pytest.raises(ValueError):
            validate_scenario(m, invalid)
    zero = deepcopy(m)
    zero["components"][0]["hours_per_day"] = 0
    with pytest.raises(ValueError):
        validate_scenario(zero, scenario("S05"))
    with pytest.raises(ValueError):
        validate_scenario(fleet(PUMP), scenario("S09"))
    for conflict in ((scenario("S02"), scenario("S03")), (scenario("S09"), scenario("S04", OTHER))):
        with pytest.raises(ValueError, match="Overlapping"):
            sample(m, START, *conflict)
    for profile in reference()["profiles"]:
        key = "TEST:" + profile["code"]
        unit = fleet(key)
        for signal in profile["signals"][:2]:
            writer = scenario(
                "S05", key, variant="directional", channels=[key + ":" + signal["code"]]
            )
            rows = sample(unit, START + 14 * DAY, writer)
            assert value(rows, signal["code"], key) == signal["threshold"]


def test_distinct_pressure_and_bearing_with_lag():
    m = fleet()
    rows = sample(m, START + 14 * DAY, scenario("S09"))
    assert value(rows) == 7 and value(rows, "P", OTHER) == 120
    assert value(rows, "P") > 180 and value(rows, "V", OTHER) < 4
    assert value(sample(m, START + 14 * DAY, scenario("S03")), "T") == 95
    factory = fleet("M-01:M01")
    rows = sample(factory, START + 14 * DAY, scenario("S02", "M-01:M01"))
    assert value(rows, "V", "M-01:M01") == 6


def test_disconnection_spike_bias_and_short_series():
    m = fleet()
    mask = scenario("S06", channels=["T"], state="stopped", stop_at=START + 5 * HOUR)
    spike = scenario("S07", channels=["P"])
    bias = scenario("S08", channels=["V"])
    rows = generate_slice(m, START, START + 3 * DAY, [mask, spike, bias], defaults=False)
    assert len(rows["gaps"]) == 5
    assert all(row["component_signal_id"] == PUMP + ":T" for row in rows["gaps"])
    pressure = [r["value"] for r in rows["readings"] if r["component_signal_id"] == PUMP + ":P"]
    assert 120 < pressure[0] < 180 and all(p > 180 for p in pressure[1:])
    at = START + 2 * DAY + 3 * HOUR
    assert value(sample(m, at, bias)) - value(sample(m, at)) == pytest.approx(1)
    short = generate_slice(m, START, START + 5 * DAY, [scenario("S14")], defaults=False)
    steady = [
        r
        for r in short["readings"]
        if r["component_signal_id"] == PUMP + ":V" and r["context"]["state"] == "steady"
    ]
    assert len(steady) == 19 and {r["context"]["epoch"] for r in steady} == {2}


def test_stopped_writer_retains_state_until_next_start():
    m = fleet()
    stopped = scenario("S05", state="stopped", stop_at=START + 7 * DAY)
    newer = {**scenario("S05"), "start_at": START + 17 * DAY}
    at = START + 14 * DAY + HOUR
    expected = value(sample(m, at)) * 0.5 + 7 * 0.5
    assert value(sample(m, at, newer, stopped)) == pytest.approx(expected)
    assert value(sample(m, at, {**stopped, "state": "done"})) == pytest.approx(expected)
    assert value(sample(m, START + 31 * DAY, stopped, newer)) == 7
    cancelled = {**newer, "state": "stopped", "stop_at": START + DAY}
    assert value(sample(m, START + 31 * DAY, cancelled)) == value(sample(m, START + 31 * DAY))


@pytest.mark.parametrize(
    "script,kind", [("S10", "corrective"), ("S11", "inspection"), ("S13", "replacement")]
)
def test_real_work_events_interrupted_shifts_and_no_cross_reset(script, kind):
    m = fleet()
    at = START + 7 * DAY
    work = [
        {"component_id": PUMP, "kind": "start", "effective_at": at + HOUR},
        {"component_id": PUMP, "kind": kind, "effective_at": at + 3 * HOUR},
    ]
    writers = [scenario("S02"), scenario("S05", FAN), scenario(script, OTHER)]
    result = generate_slice(m, at, at + 6 * HOUR, writers, work, defaults=False)
    assert [r["status"] for r in result["statuses"]] == ["known_unavailable", "known_available"]
    waiting = sample(m, at + 2 * HOUR, *writers, events=work)
    assert waiting[PUMP + ":V"]["context"]["state"] == "stopped"
    assert waiting[FAN + ":V"]["context"]["usage_increment"] == 0
    assert waiting[OTHER + ":V"]["context"]["state"] == "steady"
    post = sample(m, at + 3 * HOUR, *writers, events=work)
    assert post[FAN + ":V"]["context"]["epoch"] == 1
    assert post[OTHER + ":V"]["context"]["epoch"] == 1
    assert value(post, "V", FAN) > 2
    if kind == "inspection":
        assert value(post) > 3 and post[PUMP + ":V"]["context"]["epoch"] == 1
    else:
        assert value(post) < 3 and post[PUMP + ":V"]["context"]["epoch"] == 2
        assert post[PUMP + ":V"]["usage_reading"] == 0
    assert sample(m, at, scenario("S12")) == sample(m, at)
    assert sample(m, at, scenario(script)) == sample(m, at)


def test_fragment_starts_and_usage_increment():
    m = fleet(PUMP)
    first = generate_slice(m, START, START + HOUR // 2)
    next_part = generate_slice(m, START + HOUR // 2, START + 2 * HOUR)
    assert first["expected"] == 3 and next_part["expected"] == 6
    a, b = next_part["readings"][::3]
    assert a["observed_at"] == START + HOUR // 2 and a["context"]["state"] == "startup"
    assert a["usage_reading"] == 600.5 and b["usage_reading"] == 601.5
    assert b["context"]["state"] == "steady" and b["context"]["usage_increment"] == 0.5
    assert first["readings"][0]["context"]["usage_increment"] == 0.5


def test_masks_preserve_underlying_wear_and_inspection_does_not_replace_writer():
    m = fleet()
    gap = {
        **scenario("S06", channels=["V"]),
        "start_at": START + 5 * DAY,
        "state": "stopped",
        "stop_at": START + 12 * DAY,
    }
    at = START + 8 * DAY
    assert PUMP + ":V" not in sample(m, at, gap, defaults=True)
    crossed = START + 16 * DAY
    assert value(sample(m, crossed, gap, defaults=True)) == 7
    for job in ("S10", "S11", "S12", "S13"):
        assert writer_keys(m, scenario(job)) == set()
        assert value(sample(m, crossed, scenario(job), scenario("S02"))) == 7


@pytest.mark.parametrize("second_start", [0, 1, 2])
def test_shared_work_has_one_contiguous_outage_across_slices(second_start):
    manifest = fleet()
    events = [
        {"component_id": PUMP, "kind": "start", "effective_at": START},
        {"component_id": FAN, "kind": "start", "effective_at": START + second_start * HOUR},
        {"component_id": PUMP, "kind": "replacement", "effective_at": START + 2 * HOUR},
        {"component_id": FAN, "kind": "inspection", "effective_at": START + 4 * HOUR},
    ]
    result = generate_slice(manifest, START, START + 6 * HOUR, events=events)
    assert [(s["observed_at"], s["status"]) for s in result["statuses"]] == [
        (START, "known_unavailable"),
        (START + 4 * HOUR, "known_available"),
    ]
    first = generate_slice(manifest, START, START + 2 * HOUR, events=events)
    next_part = generate_slice(manifest, START + 2 * HOUR, START + 6 * HOUR, events=events[::-1])
    for key in ("readings", "gaps", "statuses"):
        assert result[key] == first[key] + next_part[key]
    during = sample(manifest, START + 3 * HOUR, events=events)
    for target in (FAN, PUMP):
        assert during[target + ":V"]["context"]["state"] == "stopped"
        assert during[target + ":V"]["context"]["usage_increment"] == 0
    assert during[OTHER + ":V"]["context"]["state"] == "steady"
    after = sample(manifest, START + 4 * HOUR, events=events)
    assert after[PUMP + ":V"]["context"]["epoch"] == 2
    assert after[PUMP + ":V"]["usage_reading"] == 0
    assert after[FAN + ":V"]["context"]["epoch"] == 1
    assert after[FAN + ":V"]["usage_reading"] == 600
