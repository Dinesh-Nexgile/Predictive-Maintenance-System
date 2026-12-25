"""P4 integration boundaries with a real temporary SQLite file and real route security."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
import test_assets as equipment
from aimi.core import db
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.pm import condition, ingest, pipeline, runtime
from aimi.worker.queue import Worker
from fastapi.testclient import TestClient
from test_assets import NOW, PM, H, sample
from test_identity import ADMIN, PLANNER, REVIEWER, issue, problem, scalar, signed

env = equipment.env
fleet = equipment.fleet
seeded = equipment.seeded
FORECAST = PM + "/components/c/forecasts"
ANOMALIES = PM + "/anomalies/"
PLAN = PM + "/assets/a/usage-plans"
USAGE = {"from_date": "2026-06-01", "to_date": "2026-06-30", "daily_usage": 8, "is_reliable": True}


def readings(values, *, end=NOW, pressure=200, epoch=1):
    rows = []
    for i, val in enumerate(values):
        at = end - (len(values) - 1 - i) * H
        for sid, value in (("av", val), ("ap", pressure)):
            if value is not None:
                rows.append({**sample(at, value, sid, epoch), "usage_reading": i + 1})
    return rows


def ingest_batch(fleet, rows, at=NOW, queue=True):
    path, uid = fleet

    def write(c):
        c.exec_driver_sql("UPDATE core_feed SET batch_to_at=?", (at,))
        result = ingest.import_rows(c, uid, rows, now=at, queue=queue)
        assert not result["problems"]

    db.write(path, write)


def process(path):
    worker = Worker(path)
    worker.register("pm.reassess_component", pipeline.handler(path))
    assert worker.once()
    assert scalar(path, "SELECT status FROM core_task ORDER BY rowid DESC LIMIT 1") == "succeeded"


def count(path, table):
    return scalar(path, f"SELECT count(*) FROM {table}")


def test_pm_f02_a2_immutable_episode_origin_and_history(env, fleet):
    path, _ = fleet
    reader = signed(env, REVIEWER)
    ingest_batch(fleet, list(reversed(readings([2, 3.3, 3.3, 3.3, 3.3]))))
    process(path)
    page = reader.get(FORECAST)
    assert page.status_code == 200, page.text
    first = page.json()
    assert len(first["anomaly_ids"]) == 1
    url = ANOMALIES + first["anomaly_ids"][0]
    episode = reader.get(url).json()
    assert episode["severity"] == "watch" and episode["change_began_at"] == iso(NOW - 3 * H)
    assert episode["detected_at"] == iso(NOW)
    assert first["items"][0]["next_review_action"] and first["items"][0]["remaining_early"] is None
    ingest_batch(fleet, readings([7], end=NOW + H), NOW + H)
    process(path)
    critical = reader.get(url).json()
    assert critical["severity"] == "critical"
    for key in ("id", "method", "detected_at", "change_began_at", "model_result_id"):
        assert critical[key] == episode[key]
    current = reader.get(FORECAST).json()["items"][0]
    assert current["observed_limit"] and current["remaining_late"] == 0
    assert current["timing_review"] and current["next_review_action"] == "Inspect immediately"
    ingest_batch(fleet, readings([2] * 5, end=NOW + 6 * H), NOW + 6 * H)
    process(path)
    assert reader.get(url).json()["status"] == "inactive"
    ingest_batch(fleet, readings([7], end=NOW + 7 * H), NOW + 7 * H)
    process(path)
    last = reader.get(url).json()
    assert last["status"] == "active"
    assert {"opened", "worsened", "improved", "inactive", "reactivated"} <= {
        e["change"] for e in last["history"]
    }
    assert count(path, "pm_anomaly") == 1
    tables = ("pm_model_result", "pm_forecast", "pm_anomaly_history", "pm_assessment")
    sizes = [count(path, t) for t in tables]
    db.write(path, lambda c: pipeline.reassess(c, "a", NOW + 7 * H))
    assert [count(path, t) for t in tables] == sizes


def test_scoped_reads_commands_overlap_race_and_replay(env, fleet):
    path, _ = fleet
    anonymous = TestClient(env[0])
    admin = signed(env, ADMIN)
    planner = signed(env, PLANNER)
    reader = signed(env, REVIEWER)
    for url in (ANOMALIES + "x", FORECAST):
        problem(anonymous.get(url), 401, "SESSION_EXPIRED")
        problem(admin.get(url), 403, "PERMISSION_DENIED")
    problem(anonymous.post(PLAN, json=USAGE), 401, "SESSION_EXPIRED")
    problem(issue(reader, "POST", PLAN, USAGE), 403, "PERMISSION_DENIED")
    for key in ("hidden", "absent"):
        problem(planner.get(PM + f"/components/{key}/forecasts"), 404, "NOT_FOUND")
        problem(planner.get(PM + f"/components/{key}/model-results"), 404, "NOT_FOUND")
    problem(planner.get(ANOMALIES + "missing"), 404, "NOT_FOUND")
    problem(planner.get(FORECAST + "?cursor=nan"), 422, "VALIDATION_FAILED")
    problem(issue(planner, "POST", PLAN.replace("/a/", "/h/"), USAGE), 404, "NOT_FOUND")
    for patch in (
        {"daily_usage": -1},
        {"daily_usage": 24.1},
        {"daily_usage": "8"},
        {"from_date": "2027-01-01"},
        {"to_date": "not-a-date"},
    ):
        problem(issue(planner, "POST", PLAN, {**USAGE, **patch}), 422, "VALIDATION_FAILED")
    first = issue(planner, "POST", PLAN, USAGE, key="same")
    assert first.status_code == 201, first.text
    assert issue(planner, "POST", PLAN, USAGE, key="same").json() == first.json()
    problem(
        issue(planner, "POST", PLAN, {**USAGE, "daily_usage": 16}, key="same"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    problem(
        issue(planner, "POST", PLAN, {**USAGE, "from_date": "2026-06-30", "to_date": "2026-07-01"}),
        422,
        "VALIDATION_FAILED",
    )

    def race(value):
        return issue(
            planner,
            "POST",
            PLAN,
            {**USAGE, "from_date": "2026-07-01", "to_date": "2026-07-02", "daily_usage": value},
        )

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(race, [0, 24]))
    assert sorted(r.status_code for r in results) == [201, 422]
    assert count(path, "pm_usage_plan") == 2 and count(path, "core_task") == 1
    assert scalar(path, "SELECT count(*) FROM core_audit_event WHERE action='usage.create'") == 2
    process(path)
    result = reader.get(FORECAST).json()
    assert result["items"][0]["status"] == "unavailable" and result["plans"][0] == first.json()


def test_pm_f03_a2_revisions_usage_changes_coverage_and_epoch_reset(env, fleet):
    path, _ = fleet
    planner = signed(env, PLANNER)
    ingest_batch(fleet, readings([1 + i * 0.2 for i in range(20)], pressure=None), queue=False)
    db.write(path, lambda c: pipeline.reassess(c, "a", NOW))
    first = planner.get(FORECAST).json()["items"][0]
    assert (
        first["method"] == "formula" and first["is_incomplete"] and first["status"] == "available"
    )
    assert first["remaining_early"] == pytest.approx(13, abs=0.001)
    assert first["early_date"] is None and first["early_reason"] and first["unconfirmed"]
    assert len(first["evidence_ids"]) == 20
    assert issue(planner, "POST", PLAN, {**USAGE, "daily_usage": 24}).status_code == 201
    process(path)
    view = planner.get(FORECAST + "?limit=1").json()
    current = view["items"][0]
    assert view["total"] == 2 and current["change_cause"] == "usage"
    assert current["early_date"] and current["remaining_early"] == first["remaining_early"]
    assert current["overdue"] and current["act_by_date"] == "2026-05-31"
    assert planner.get(FORECAST + "?cursor=" + view["next_cursor"]).json()["items"][0] == first
    start = NOW + H
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            "UPDATE pm_component SET trend_start_at=? WHERE id='c'", (start,)
        ),
    )
    ingest_batch(fleet, readings([2], end=start, epoch=2), start)
    process(path)
    reset = planner.get(FORECAST).json()["items"][0]
    assert reset["change_cause"] == "work_completed" and reset["status"] == "unavailable"
    assert reset["first_overdue_act_by_date"] == current["act_by_date"]
    ingest_batch(fleet, readings([99], end=NOW - H // 2), start)
    process(path)
    assert (
        scalar(path, "SELECT count(*) FROM core_audit_event WHERE action='assessment.historical'")
        >= 1
    )
    assert planner.get(FORECAST).json()["items"][0]["id"] == reset["id"]
    assert scalar(path, "SELECT condition FROM pm_asset_state WHERE asset_id='a'") == "healthy"


def test_slices_order_and_failed_publication_retains_last_assessment(env, fleet):
    path, _uid = fleet
    ingest_batch(fleet, readings([2]), queue=False)
    db.write(path, lambda c: pipeline.reassess(c, "a", NOW))
    sizes = [count(path, t) for t in ("pm_forecast", "pm_model_result", "pm_assessment")]
    # A crossed limit in the first slice must still be seen at high playback speed.
    batch = readings([7, 2, 2], end=NOW + 3 * H)
    for row in batch:
        row["received_at"] = row["observed_at"]
    before = NOW + H
    end = NOW + 3 * H
    ingest_batch(fleet, batch, end)
    work = pipeline.snapshot(path, [before, NOW + 2 * H, end], asset_ids=["a"])

    def fail(*_):
        raise RuntimeError("forced schedule failure")

    with pytest.raises(RuntimeError, match="forced schedule"):
        db.write(
            path, lambda c: pipeline.publish(c, work, stages=pipeline.Stages(schedule_review=fail))
        )
    assert [count(path, t) for t in ("pm_forecast", "pm_model_result", "pm_assessment")] == sizes
    assert count(path, "pm_anomaly") == 0
    db.write(path, lambda c: c.exec_driver_sql("UPDATE core_task SET status='failed'"))
    reader = signed(env, REVIEWER)
    asset = reader.get(PM + "/assets/a").json()
    assert (
        asset["assessed_at"] == iso(NOW) and asset["reassessment_status"] == "Reassessment failed"
    )
    order = []

    def hook(index):
        return lambda *_: order.append(index)

    stages = pipeline.Stages(*(hook(i) for i in range(4)))
    db.write(path, lambda c: pipeline.publish(c, work, stages=stages))
    assert order == [0, 1, 2, 3] * 3
    assert scalar(path, "SELECT detected_at FROM pm_anomaly") == before
    assert scalar(path, "SELECT condition FROM pm_asset_state WHERE asset_id='a'") == "critical"
    assert not db.write(path, lambda c: condition.rebuild(c, end, check=True, asset_ids=["a"]))
    db.write(
        path, lambda c: pipeline.publish(c, pipeline.prepare(c, [end + 3 * H], asset_ids=["a"]))
    )
    final = json.loads(
        scalar(path, "SELECT signals_json FROM pm_assessment ORDER BY rowid DESC LIMIT 1")
    )
    assert all(s["freshness"] == "stale" for s in final["signals"])
    assert (
        scalar(path, "SELECT basis FROM pm_assessment ORDER BY rowid DESC LIMIT 1") == "last_known"
    )


def test_stale_input_fence_and_persisted_model_evidence(fleet):
    path, _ = fleet
    ingest_batch(fleet, readings([2] * 5))
    work = pipeline.snapshot(path, [NOW], asset_ids=["a"])
    ingest_batch(fleet, readings([2], end=NOW + H), NOW + H)
    with pytest.raises(Problem):
        db.write(path, lambda c: pipeline.publish(c, work))
    assert count(path, "pm_model_result") == 0

    def model(c, packet):
        result = runtime.decide(c, packet)
        result["warnings"] = [
            {
                "issue_group": "primary",
                "severity": "watch",
                "deviation": 0.1,
                "observed_at": NOW,
                "change_began_at": NOW - 2 * H,
                "method": "model",
                "signal_ids": ["av"],
                "operating_condition_id": "steady",
            }
        ]
        return result

    db.write(
        path,
        lambda c: pipeline.publish(
            c, pipeline.prepare(c, [NOW, NOW + H], asset_ids=["a"]), decide=model
        ),
    )
    assert scalar(path, "SELECT status FROM pm_anomaly") == "active"
    assert scalar(path, "SELECT condition FROM pm_asset_state WHERE asset_id='a'") == "watch"


def test_independent_drivers_priority_and_hidden_anomaly(env, fleet):
    path, _ = fleet

    def setup(c):
        c.exec_driver_sql("UPDATE pm_component_signal SET issue_group='seal' WHERE id='ap'")
        c.exec_driver_sql("""INSERT INTO pm_operating_condition VALUES('hot','HOT','Hot',
          '{"state":"steady","temperature_min":30,"temperature_max":45}',0)""")
        c.exec_driver_sql(
            "INSERT INTO pm_expected_profile VALUES ('hot-v','m','v','hot',3,6,1),('hot-p','m','p','hot',180,220,1)"
        )

    db.write(path, setup)
    rows = readings([5] * 5)
    for r in rows:
        r["context"]["temperature"] = 35
    ingest_batch(fleet, rows)
    process(path)
    assert not count(path, "pm_anomaly")
    assert (
        scalar(path, "SELECT count(*) FROM pm_observation WHERE operating_condition_id='hot'") == 10
    )
    ingest_batch(fleet, readings([7], pressure=120, end=NOW + H), NOW + H)
    process(path)
    assert count(path, "pm_anomaly") == 2
    reader = signed(env, REVIEWER)
    result = reader.get(FORECAST).json()
    assert len(result["anomaly_ids"]) == 2 and result["items"][0]["signal_id"] == "ap"
    assert {reader.get(ANOMALIES + key).json()["issue_group"] for key in result["anomaly_ids"]} == {
        "primary",
        "seal",
    }

    def hidden(c):
        c.exec_driver_sql("""INSERT INTO pm_anomaly
            SELECT 'hidden-episode','hidden',issue_group,status,severity,change_began_at,detected_at,
                deviation,signals_json,operating_condition_id,method,model_result_id,resolved_at
            FROM pm_anomaly LIMIT 1""")

    db.write(path, hidden)
    problem(reader.get(ANOMALIES + "hidden-episode"), 404, "NOT_FOUND")


def test_l03_and_unknown_context_no_invented_range(fleet):
    path, _ = fleet

    def setup(c):
        c.exec_driver_sql("""INSERT INTO pm_operating_condition VALUES
            ('alt','ALT','Altitude','{"environment":"high_altitude","state":"steady"}',0)""")
        c.exec_driver_sql("INSERT INTO pm_expected_profile VALUES('high-v','m','v','alt',3,5,1)")
        c.exec_driver_sql(
            "INSERT INTO pm_maintenance_threshold VALUES('alt-v','m','v','alt',9,'above',1,1)"
        )

    db.write(path, setup)
    rows = readings([2, 2, 4, 4, 4], pressure=None)
    for row in rows[2:]:
        row["context"]["environment"] = "high_altitude"
    ingest_batch(fleet, rows)
    process(path)
    assert not count(path, "pm_anomaly")
    ingest_batch(fleet, [{**sample(NOW + H, 10), "context": {"state": "unknown"}}], NOW + H)
    process(path)
    assert not count(path, "pm_anomaly")
    ingest_batch(
        fleet,
        [
            {
                **sample(NOW + 2 * H, 9),
                "context": {"environment": "high_altitude", "state": "steady"},
            }
        ],
        NOW + 2 * H,
    )
    process(path)
    assert scalar(path, "SELECT severity FROM pm_anomaly") == "critical"


def test_novelty_refinement_keeps_original_confirmation(env, fleet):
    path, _ = fleet
    ingest_batch(fleet, readings([2] * 5), queue=False)

    def novelty(c, packet):
        result = runtime.decide(c, packet)
        result["warnings"] = [
            {
                "issue_group": "unclassified",
                "severity": "watch",
                "deviation": 0.8,
                "observed_at": NOW,
                "change_began_at": NOW - 2 * H,
                "method": "model",
                "signal_ids": ["av"],
                "operating_condition_id": "steady",
            }
        ]
        return result

    db.write(path, lambda c: pipeline.reassess(c, "a", NOW, decide=novelty))
    key = scalar(path, "SELECT id FROM pm_anomaly")
    ingest_batch(fleet, readings([7], end=NOW + H), NOW + H)
    process(path)
    result = signed(env, REVIEWER).get(ANOMALIES + key).json()
    assert result["issue_group"] == "primary" and result["method"] == "model"
    assert result["severity"] == "critical" and result["detected_at"] == iso(NOW)
    assert [e["method"] for e in result["history"]] == ["model", "formula"]
    assert count(path, "pm_anomaly") == 1


def test_novelty_needs_recovery_of_every_involved_signal_group(fleet):
    path, _ = fleet
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            "UPDATE pm_component_signal SET issue_group='seal' WHERE id='ap'"
        ),
    )
    ingest_batch(fleet, readings([2] * 5), queue=False)

    def novelty(c, p):
        decision = runtime.decide(c, p)
        decision["warnings"] = [
            {
                "issue_group": "unclassified",
                "severity": "watch",
                "deviation": 0.81,
                "observed_at": NOW,
                "change_began_at": NOW - 2 * H,
                "method": "model",
                "signal_ids": ["av", "ap"],
                "operating_condition_id": "steady",
            }
        ]
        return decision

    db.write(path, lambda c: pipeline.reassess(c, "a", NOW, decide=novelty))
    # Only pressure recovers. Vibration has one recent out-of-band point.
    ingest_batch(fleet, readings([4], end=NOW + H), NOW + H)
    process(path)
    assert (
        scalar(path, "SELECT status FROM pm_anomaly WHERE issue_group='unclassified'") == "active"
    )
    ingest_batch(fleet, readings([2] * 5, end=NOW + 6 * H), NOW + 6 * H)
    process(path)
    assert (
        scalar(path, "SELECT status FROM pm_anomaly WHERE issue_group='unclassified'") == "inactive"
    )
