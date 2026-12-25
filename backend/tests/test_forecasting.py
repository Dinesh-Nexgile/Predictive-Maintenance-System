"""P4 pure calculations and specification examples, independent of ML."""

import math
from datetime import date, timedelta

import pytest
from aimi.core.clock import parse_instant
from aimi.pm import calendar, detection
from aimi.pm import forecasting as f
from hypothesis import given
from hypothesis import strategies as st


def sample(value, usage, *, threshold=100, direction="above", state="steady", epoch=1, offset=0):
    return {
        "id": usage,
        "observed_at": usage * 3600000,
        "usage": usage,
        "value": value,
        "context": {"state": state, "epoch": epoch},
        "low": 1,
        "high": 3,
        "threshold": threshold,
        "direction": direction,
        "operating_condition_id": "steady",
        "offset": offset,
    }


def channel(key, values, group="bearing", **kwargs):
    return {
        "signal_id": key,
        "freshness": "current",
        "issue_group": group,
        "samples": [sample(v, i, **kwargs) for i, v in enumerate(values)],
    }


def test_pm_f02_a1_steady_persistence_and_exact_boundary():
    a = channel("V", [2, 4, 4, 4, 4])
    b = channel("T", [2, 2, 3.1, 3.1, 3.1])
    c = channel("P", [2, 2, 3.4, 3.6, 3.9], "seal")
    result, _ = detection.detect([a, b, c])
    assert len(result) == 1 and result[0]["signal_ids"] == ["T", "V"]
    assert result[0]["deviation"] == 0.5 and result[0]["severity"] == "critical"
    assert result[0]["change_began_at"] == 3600000
    assert not detection.detect([b, c])[0]
    c["issue_group"] = "bearing"
    assert detection.detect([b, c])[0][0]["severity"] == "watch"
    c["samples"][1]["observed_at"] += 10
    assert not detection.detect([b, c])[0]
    assert detection.detect([channel("x", [2] * 5)])[1] == {"bearing"}
    assert detection.detect([channel("x", [3.4] * 4 + [2])])[0][0]["severity"] == "watch"


def test_immediate_raw_limits_and_stale_exclusions():
    assert not detection.detect([channel("x", [5] * 5, state="startup")])[0]
    assert not detection.detect([channel("x", [5] * 5, state="stopped")])[0]
    immediate = channel("T", [100], state="startup")
    assert detection.detect([immediate])[0][0]["severity"] == "critical"
    assert f.estimate(immediate["samples"]).hours == (0, 0, 0)
    immediate["freshness"] = "stale"
    assert not detection.detect([immediate])[0]
    assert f.estimate(immediate["samples"], fresh=False).reason
    assert f.estimate([sample(2, 1, state="startup")]).reason
    assert f.estimate([sample(2, 1, threshold=None)]).reason
    assert not f.crossed(sample(3, 1, threshold=4))
    assert f.crossed(sample(3, 1, threshold=3, direction="below"))


def test_v3_01_bounds_and_driver():
    expected = (5, 6.667, 10)
    for level, threshold, direction, slopes in (
        (80, 100, "above", (2, 3, 4)),
        (100, 80, "below", (-4, -3, -2)),
    ):
        assert f.bounds(level, threshold, direction, slopes) == pytest.approx(expected, abs=0.001)
    assert f.bounds(100, 100, "above", (0, 0, 0)) == (0, 0, 0)
    for slow in (0, 0.5e-6, 1e-6, -1, math.inf, None):
        assert f.bounds(80, 100, "above", (slow, 2, 3)) is None
    assert f.bounds(80, 100, "other", (1, 2, 3)) is None
    assert f.bounds(80, 100, "above", (1, 2)) is None
    for triple in ((-1, 0, 1), (1, 4, 3), (1, 2, None), (1, 2, math.inf), (1,), None):
        assert not f.valid(triple)
    assert f.choose([]) is None
    drivers = [
        {"signal_id": "x", "hours": expected},
        {"signal_id": "b", "hours": (3, 4, 5)},
        {"signal_id": "a", "hours": (3, 8, 12)},
    ]
    assert f.choose(drivers)["hours"] == (3, 8, 12)
    assert (
        f.choose([*drivers, {"signal_id": "z", "hours": f.ZERO, "observed_limit": True}])[
            "signal_id"
        ]
        == "z"
    )


def test_theil_sen_shift_epoch_and_abstention(monkeypatch):
    series = [sample(10 + i + (i % 2), i, offset=i % 2) for i in range(74)]
    assert f.estimate(series[:19]).reason
    at20 = f.estimate(series[:20])
    assert at20.level == 27 and at20.slopes == (1, 1, 1) and at20.hours == (72, 72, 72)
    assert f.estimate(series).hours == (18, 18, 18)
    assert f.estimate([*series, sample(2, 0, epoch=2)]).reason
    assert f.estimate([*series, sample(2, 73)]).reason
    assert f.estimate([*series, sample(math.nan, 74)]).reason
    assert f.estimate([*series, sample(1, 74, threshold=0, direction="below")]).reason
    assert f.estimate([sample(15, i) for i in range(20)]).hours is None
    decreasing = [sample(100 - i, i, threshold=60, direction="below") for i in range(20)]
    assert f.estimate(decreasing).hours == (23, 23, 23)
    from types import SimpleNamespace

    import scipy.stats

    monkeypatch.setattr(
        scipy.stats,
        "theilslopes",
        lambda *_args, **_kwargs: SimpleNamespace(slope=math.inf, low_slope=1, high_slope=math.inf),
    )
    assert f.estimate(series).hours is None


@given(st.floats(min_value=1e-4, max_value=1000), st.floats(min_value=0.1, max_value=1000))
def test_bounds_symmetric_under_sign_normalization(speed, gap):
    up = f.bounds(0, gap, "above", (speed, speed * 2, speed * 3))
    down = f.bounds(0, -gap, "below", (-speed * 2, -speed, -speed * 3))
    assert f.valid(up) and up == down


MARCH = parse_instant("2026-03-01T06:00:00+05:30")
ZONE = "Asia/Kolkata"


def plan(hours, first=1, last=31, reliable=True):
    return {
        "from_date": f"2026-03-{first:02d}",
        "to_date": f"2026-03-{last:02d}",
        "daily_usage": hours,
        "is_reliable": reliable,
    }


def test_pm_f03_a1_interpolated_calendar_and_deadlines():
    for hours, early, late, act in [(8, "16", "24", "11"), (16, "08", "13", "03")]:
        result = calendar.schedule(MARCH, (120, 150, 180), [plan(hours)], ZONE, 5)
        assert result["early_date"] == "2026-03-" + early
        assert result["late_date"] == "2026-03-" + late
        assert result["act_by_date"] == "2026-03-" + act
    partial = calendar.schedule(MARCH, (2, 7, 10), [plan(0, 1, 1), plan(4, 2, 3)], ZONE, 0)
    assert partial["early_date"] == "2026-03-02" and partial["late_date"] is None
    assert "exhausted" in partial["late_reason"]
    boundary = partial["finish_at"]
    assert boundary == parse_instant("2026-03-02T08:00:00+05:30")
    for args, reason in [
        ((MARCH, boundary, MARCH, ZONE, "2026-03-01", boundary), None),
        ((MARCH, boundary + 1, MARCH, ZONE, "2026-03-01", boundary), "Finish"),
        ((MARCH, boundary, MARCH, ZONE, "2026-02-28", boundary), "Start"),
        ((MARCH, boundary, MARCH + 1, ZONE, "2026-03-01", boundary), "Preparation"),
        ((MARCH, boundary, MARCH, ZONE, None, boundary), "Timing"),
    ]:
        result = calendar.timing(*args)
        assert result is None if reason is None else result.startswith(reason)


def test_pm_f03_a2_mid_shift_and_missing_plans():
    issue = MARCH + 6 * calendar.HOUR
    assert (
        calendar.crossing(issue, 3, [plan(8)], ZONE, "early").instant == MARCH + 25 * calendar.HOUR
    )
    assert calendar.crossing(issue, 0, [], ZONE, "early").instant == issue
    for plans in (
        [],
        [plan(0)],
        [plan(8, reliable=False)],
        [plan(8, 2)],
        [plan(1, 1, 1), plan(8, 3)],
    ):
        assert calendar.crossing(issue, 3, plans, ZONE, "early").reason
    overnight = calendar.crossing(MARCH + 23 * calendar.HOUR, 1, [plan(24)], ZONE, "early")
    assert overnight.instant == MARCH + 24 * calendar.HOUR
    assert (
        calendar.crossing(MARCH - calendar.HOUR, 4, [plan(8)], ZONE, "early").instant
        == MARCH + 4 * calendar.HOUR
    )
    assert calendar.crossing(MARCH + 48 * calendar.HOUR, 1, [plan(8, 1, 1)], ZONE, "early").reason
    assert calendar.schedule(issue, None, [], ZONE, None)["finish_at"] is None


def test_calendar_end_keeps_available_bound_without_wrapping_dates():
    last_day = date.max.isoformat()
    final = {**plan(8), "from_date": last_day, "to_date": last_day}
    issued = parse_instant("9999-12-31T06:00:00+05:30")
    result = calendar.schedule(issued, (2, 4, 9), [final], ZONE, 1)
    assert result["early_date"] == last_day and result["act_by_date"] == "9999-12-30"
    assert result["finish_at"] == issued + 2 * calendar.HOUR
    assert (
        result["expected_date"] is None and result["expected_reason"] == "Crossing outside calendar"
    )
    assert result["late_date"] is None and result["late_reason"] == "Usage plan exhausted"


@given(st.integers(1, 24), st.integers(1, 25))
def test_calendar_whole_shifts(hours, days):
    result = calendar.crossing(MARCH, days * hours, [plan(hours)], ZONE, "early")
    assert result.day == (date(2026, 3, 1) + timedelta(days=days)).isoformat()


def test_vectorized_scipy_matches_individual_channels_and_widths():
    windows = []
    for j in range(67):
        count = 72 if j < 65 else 20 if j == 65 else 19
        windows.append([sample(1 + i * 0.02 + (i % 5) * 0.0001, j + i) for i in range(count)])
    batch = list(f.fit_many(f.inputs(w) for w in windows))
    assert len(batch) == len(windows)
    for index in (0, 2, 64, 65, 66):
        assert batch[index] == f.estimate(windows[index])
