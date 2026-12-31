"""Boundary checks shared by the browser presenter and isolated journey runner."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import playback_trial
import pytest
import test_scheduling as schedules
from aimi.core import db
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.pm import playback_control, playback_driver
from playback_trial import in_budget

seeded = schedules.seeded
env = schedules.env
planner = schedules.planner


@pytest.mark.parametrize(
    "run_id,lease,processed_after",
    [("run", 60, 48), ("other", 60, 0), ("run", 29, 0), ("run", 60, 0)],
)
def test_playback_watchdog_honors_only_the_next_live_batch_lease(
    fresh_db, monkeypatch, run_id, lease, processed_after
):
    elapsed = 0
    driver = playback_driver.Driver(
        SimpleNamespace(state=SimpleNamespace(db_path=fresh_db)), "run", "generation"
    )

    def refresh():
        done = bool(processed_after and elapsed >= processed_after)
        driver.seq, driver.running, driver.pending = int(done), not done, not done

    async def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds

    db.write(
        fresh_db,
        lambda c: c.exec_driver_sql(
            """INSERT INTO core_task
               (id,kind,payload_json,dedupe_key,status,lease_until_at,not_before_at,created_at)
               VALUES ('next','pm.batch','{}',?,'running',?,0,0)""",
            (json.dumps([run_id, "pm.batch", "1"]), lease * 1000),
        ),
    )
    monkeypatch.setattr(driver, "refresh", refresh)
    monkeypatch.setattr(driver, "live", lambda c: (None, {"processed_seq": 0}, None))
    monkeypatch.setattr(playback_driver, "now_ms", lambda: elapsed * 1000)
    monkeypatch.setattr(playback_driver, "asyncio", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(playback_driver, "time", SimpleNamespace(monotonic=lambda: elapsed))
    if processed_after:
        asyncio.run(driver.wait())
        assert elapsed == processed_after
    else:
        with pytest.raises(playback_driver.Held, match="No processed interval"):
            asyncio.run(driver.wait())
        assert elapsed == (61 if run_id == "run" and lease == 60 else 30)


def test_relative_model_home_is_absolute_before_artifact_validation(fresh_db, monkeypatch):
    template = fresh_db.parent
    monkeypatch.chdir(template)

    class Inspected(Exception):
        pass

    def inspect(seed, output, connection):
        assert seed == template
        assert output == template / "new-trial"
        assert connection.exec_driver_sql("SELECT count(*) FROM demo_run").scalar() == 0
        raise Inspected

    monkeypatch.setattr(playback_trial, "copy_releases", inspect)
    with pytest.raises(Inspected):
        playback_trial.trial(Path("."), Path("new-trial"), "factory", "standard")


def test_confirmation_wait_is_once_only_and_never_for_urgent_or_missing_evidence():
    start = playback_driver.fixtures.START
    day = playback_driver.fixtures.DAY
    warning = {
        "urgency": "medium",
        "first_overdue_act_by_date": None,
        "severity": "warning",
        "urgency_reasons": {"gap": False},
        "visible_at": iso(start),
        "act_by_date": "2026-06-10",
    }
    state = {"candidate": "primary_drift", "streak": 2}
    result = {
        "model_version_id": "qualified",
        "reason": "unconfirmed_pattern",
        "explanation": {"state": state},
    }

    def wait(evidence=result, alarm=warning, now=start, cutoff=start + 9 * day):
        return playback_driver.pending_confirmation(evidence, alarm, now, cutoff, 2)

    assert wait()
    assert wait(now=start + 2 * playback_driver.fixtures.HOUR)
    assert not wait(now=start + 4 * playback_driver.fixtures.HOUR)
    assert not wait(cutoff=start + 4 * playback_driver.fixtures.HOUR)
    assert not wait(None)
    assert not wait(dict(result, model_version_id=None))
    assert not wait(dict(result, reason="missing_input"))
    for patch in ({"candidate": None}, {"streak": 1}, {"streak": 3}, {"review": True}):
        assert not wait(dict(result, explanation={"state": state | patch}))
    for patch in (
        {"urgency": "urgent"},
        {"urgency": "high"},
        {"severity": "critical"},
        {"first_overdue_act_by_date": "2026-05-31"},
        {"act_by_date": "2026-06-02"},
        {"urgency_reasons": {"gap": True}},
    ):
        assert not wait(alarm=warning | patch)


def test_model_warning_waits_for_corroboration_only_with_time_and_consistent_evidence():
    start = playback_driver.fixtures.START
    day = playback_driver.fixtures.DAY
    forecast = {"status": "available", "method": "model"}
    warning = {
        "issue_group": "primary_drift",
        "urgency": "high",
        "severity": "watch",
        "first_overdue_act_by_date": None,
        "act_by_date": "2026-06-18",
        "urgency_reasons": {"gap": False, "methods": ["model"]},
    }
    classification = {"decision": "provisional_known", "problem_class": "primary_drift"}
    evidence = {"conflicts": [], "explanation": classification}
    recommendation = {"evidence_gaps": [], "what_changed": evidence}
    wait = playback_driver.awaiting_corroboration

    assert wait(forecast, warning, recommendation, start + day, start + 32 * day)
    assert not wait(forecast, warning, recommendation, start + 14 * day, start + 32 * day)
    assert not wait(forecast, warning, recommendation, start + day, start + day)
    for patch in (
        {"urgency": "urgent"},
        {"severity": "critical"},
        {"issue_group": "alternate_drift"},
        {"first_overdue_act_by_date": "2026-06-01"},
        {"urgency_reasons": {"gap": True, "methods": ["model"]}},
        {"urgency_reasons": {"gap": False, "methods": ["formula"]}},
    ):
        assert not wait(forecast, warning | patch, recommendation, start + day, start + 32 * day)
    for patch in (
        {"evidence_gaps": ["stale"]},
        {"what_changed": evidence | {"conflicts": ["opposite"]}},
        {"what_changed": evidence | {"explanation": classification | {"reason": "not_steady"}}},
    ):
        assert not wait(forecast, warning, recommendation | patch, start + day, start + 32 * day)
    assert not wait(
        forecast | {"method": "formula"},
        warning,
        recommendation,
        start + day,
        start + 32 * day,
    )


def test_booking_is_rechecked_when_the_assigned_technician_starts(planner, env):
    booked = schedules.success(
        schedules.write(planner, schedules.BOOK, schedules.choose(planner), 1)
    )
    playback = {
        "planner_id": booked["confirmed_by"],
        "marks": {"booking": {"id": booked["id"]}},
        "facts": {
            "job_id": "j",
            "window_start": booked["start_at"],
            "window_end": booked["end_at"],
        },
    }

    def at_start(c):
        c.exec_driver_sql(
            "UPDATE core_feed SET batch_from_at=?,batch_to_at=?",
            (schedules.SECOND - schedules.H, schedules.SECOND),
        )
        playback_control._require_booking(c, playback)
        # Identical ID with a different effective date is not a valid start.
        playback["facts"]["window_start"] = iso(schedules.FIRST)
        with pytest.raises(Problem) as stale:
            playback_control._require_booking(c, playback)
        assert stale.value.code == "PLAN_OUT_OF_DATE"
        playback["facts"]["window_start"] = booked["start_at"]

    db.write(env[1], at_start)
    kit = next(item for item in booked["allocations"] if item["kind"] == "part")
    schedules.success(schedules.write(planner, f"/allocations/{kit['id']}/release", {}), 200)
    with db.connect(env[1]) as c, pytest.raises(Problem) as missing:
        playback_control._require_booking(c, playback)
    assert missing.value.code == "PLAN_OUT_OF_DATE"


def test_override_and_incomplete_evidence_never_close_the_script():
    basis = {
        "completion_id": "tested",
        "check_result": "passed",
        "before": [{"code": "S"}],
        "after": [{"code": "S"}] * 5,
        "healthy_samples": 5,
    }
    job = {
        "outcomes": [{"basis": basis}],
        "completions": [{"id": "tested"}],
        "outcome": "resolved",
        "status": "completed",
    }
    assert playback_driver.verified_basis(job) == basis
    for change in (
        {"overridden_by": "planner"},
        {"basis": dict(basis, healthy_samples=4)},
        {"basis": dict(basis, completion_id="corrected")},
        {"basis": dict(basis, check_result="pending")},
    ):
        with pytest.raises(playback_driver.Held):
            playback_driver.verified_basis(dict(job, outcomes=[{"basis": basis, **change}]))


@pytest.mark.parametrize("target", [180, 300, 900])
def test_script_limits_include_both_endpoints_and_exclude_manual_holds(target):
    run = {"target_seconds": target, "held_ms": 14_000}
    assert in_budget(dict(run, wall_seconds=14 + 0.8 * target))
    assert in_budget(dict(run, wall_seconds=14 + 1.2 * target))
    assert not in_budget(dict(run, wall_seconds=13 + 0.8 * target))
    assert not in_budget(dict(run, wall_seconds=15 + 1.2 * target))
