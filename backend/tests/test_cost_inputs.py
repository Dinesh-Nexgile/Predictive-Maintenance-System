"""Planned cost substitutions retain observed zeros, effort and shared attribution."""

import pytest
from aimi.pm import costs

HOUR = 60 * costs.MINUTE
JOB = {
    "id": "J",
    "asset_id": "A",
    "shared_stop_id": "stop",
    "start_at": 0,
    "end_at": HOUR,
    "basis": "recorded",
}
ASSUMPTION = {
    "alternative": "breakdown",
    "downtime_min": 120,
    "labour_rate_minor": 600,
    "hourly_downtime_minor": 0,
    "labour_min": 60,
    "parts_minor": 500,
    "other_minor": 0,
    "projected": {"labour_min": 30, "parts_minor": 200, "other_minor": 0},
}


def line(kind, amount=None, minutes=None):
    return {
        "id": "charge",
        "job_id": "J",
        "shared_stop_id": None,
        "kind": kind,
        "amount_minor": amount,
        "labour_min": minutes,
        "currency": "INR",
    }


def compare(charges, *, jobs=None, assumption=ASSUMPTION):
    return costs.compare({"A": (0, HOUR)}, jobs or [JOB], charges, assumption, 1)


@pytest.mark.parametrize(
    "kind,amount,expected,basis",
    [
        ("parts", 0, 0, "recorded"),
        ("parts", None, 200, "projected"),
        ("other", None, 0, "projected"),
        ("labour", 0, 0, "recorded"),
        ("labour", None, 300, "projected"),
    ],
)
def test_recorded_zero_beats_projection_and_null_uses_it(kind, amount, expected, basis):
    source = line(kind, amount)
    plan = compare([source])["planned"]
    (entry,) = [r for r in plan["lines"] if r["kind"] == kind]
    assert (entry["amount_minor"], entry["basis"]) == (expected, basis)
    assert plan["status"] == "Complete"
    assert source["amount_minor"] == amount


@pytest.mark.parametrize("minutes,amount", [(0, 0), (90, 900)])
def test_partial_labour_uses_recorded_effort_and_requires_rate(minutes, amount):
    source = line("labour", minutes=minutes)
    entry = compare([source])["planned"]["lines"][0]
    assert entry["labour_min"] == minutes and entry["basis"] == "estimated"
    assert entry["amount_minor"] == amount
    report = compare([source], assumption={**ASSUMPTION, "labour_rate_minor": None})
    assert report["planned"]["lines"][0]["labour_min"] == minutes
    assert report["planned"]["missing"] == ["labour"]
    assert report["difference"]["amount_minor"] is None


def test_missing_record_and_projection_keep_cost_partial_without_losing_time():
    data = {**ASSUMPTION, "projected": {**ASSUMPTION["projected"], "parts_minor": None}}
    report = compare([line("parts")], assumption=data)
    assert report["planned"]["missing"] == ["parts"]
    assert report["planned"]["status"] == "Partial"
    assert report["difference"]["amount_minor"] is None
    assert report["difference"]["minutes"] == 60


def test_projected_shared_charge_keeps_its_stop_and_is_charged_once():
    shared = {**line("parts"), "job_id": None, "shared_stop_id": "stop"}
    report = compare([shared, shared], jobs=[JOB, {**JOB, "id": "K"}])
    plan = report["planned"]
    (parts,) = [r for r in plan["lines"] if r["kind"] == "parts"]
    assert parts["shared_stop_id"] == "stop" and parts["job_id"] is None
    assert parts["basis"] == "projected"
    assert plan["total_minor"] == 200 + 300 + 300
