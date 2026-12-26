"""Exercise the what-if contracts over authenticated HTTP and real SQLite."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import test_scheduling as f
from aimi.core import db
from aimi.core.clock import iso

seeded = f.seeded
env = f.env
planner = f.planner
ROOT = "/plan-options"


def base(env):
    group = f.scalar(env[1], "SELECT asset_group_id FROM pm_asset WHERE id='a'")
    return {
        "name": "Planning",
        "asset_group_id": group,
        "from_date": "2026-06-01",
        "to_date": "2026-06-08",
    }


def minimum(value=0):
    return {
        "kind": "minimum",
        "from_date": "2026-06-01",
        "to_date": "2026-06-05",
        "min_available": value,
    }


def move(jid="j", candidate="w1"):
    return {"kind": "job_date", "job_id": jid, "candidate_id": candidate}


def create(client, env, *changes):
    opt = f.success(f.write(client, ROOT, dict(**base(env), changes=list(changes))))
    return ROOT + "/" + opt["id"]


def evaluate(client, path, version=1):
    return f.success(f.write(client, path + "/evaluate", {}, version), 200)


def approve(client, path, version=2, jobs=None, key=None):
    return f.write(
        client,
        path + "/apply",
        {"approved_job_ids": jobs or ["j"], "reason": "Approved workshop change"},
        version,
        key=key,
    )


def test_option_read_evaluate_patch_and_apply(planner, env):
    booking = f.success(f.write(planner, f.BOOK, f.choose(planner), 1))
    f.execute(env, "DELETE FROM pm_downtime")
    path = create(
        planner,
        env,
        move(),
        minimum(1),
        {
            "kind": "crew",
            "site_id": "s",
            "skill_id": "k",
            "capacity_date": "2026-06-03",
            "capacity_min": 80,
        },
        {
            "kind": "commitment",
            "asset_id": "a",
            "name": "Test",
            "required_assets": 1,
            "start_at": iso(f.FIRST),
            "end_at": iso(f.FIRST + f.H),
        },
    )
    assert f.read(planner, path)["status"] == "draft"
    page = f.read(planner, ROOT)
    assert page["total"] == 1 and page["skills"][0]["id"] == "k"
    result = evaluate(planner, path)
    assert result["status"] == "evaluated"
    before, after = [result["result"][s] for s in ("approved", "proposed")]
    assert before["jobs"][0]["start_at"] == booking["start_at"]
    assert after["jobs"][0]["start_at"] == iso(f.FIRST)
    assert after["shortfall_days"] == ["2026-06-03"]
    assert after["days"][2]["commitments"] == 1
    assert after["jobs"][0]["status"] == "conflict"
    assert after["downtime_min"] == 180 and after["cost_minor"] is None and after["missing"]
    assert f.read(planner, "/bookings")["items"][0]["start_at"] == booking["start_at"]
    f.problem(approve(planner, path, jobs=["hidden"]), 422, "VALIDATION_FAILED")
    f.problem(
        f.write(planner, path + "/apply", {"approved_job_ids": ["j"]}, 2), 422, "REASON_REQUIRED"
    )
    key = str(uuid4())
    applied = f.success(approve(planner, path, key=key), 200)
    assert applied["status"] == "applied"
    assert applied == f.success(approve(planner, path, key=key), 200)
    f.problem(approve(planner, path, jobs=["x"], key=key), 409, "IDEMPOTENCY_MISMATCH")
    assert f.scalar(env[1], "SELECT count(*) FROM pm_booking_revision") == 2
    assert f.scalar(env[1], "SELECT start_at FROM pm_booking") == f.FIRST
    assert f.scalar(env[1], "SELECT count(*) FROM pm_commitment") == 0
    assert f.scalar(env[1], "SELECT count(*) FROM pm_minimum_requirement") == 1
    assert f.scalar(env[1], "SELECT min(capacity_min) FROM pm_crew_capacity") == 480
    assert f.scalar(env[1], "SELECT count(*) FROM core_audit_event WHERE action='plan.apply'") == 1


def test_stale_forecast_late_work_and_versions(planner, env):
    f.success(f.write(planner, f.BOOK, f.choose(planner), 1))
    path = create(planner, env, move(candidate="w3"))
    assert evaluate(planner, path)["result"]["proposed"]["late_jobs"] == ["j"]
    db.write(env[1], lambda c: f.forecast(c, version=2))
    assert f.read(planner, path)["status"] == "out_of_date"
    f.problem(approve(planner, path), 409, "PLAN_OUT_OF_DATE")
    assert evaluate(planner, path, 2)["status"] == "evaluated"
    f.problem(approve(planner, path, 3), 409, "PLAN_CONFLICT")
    assert f.change(planner, path, {"changes": [minimum()]}, 3)["result"] is None
    assert f.scalar(env[1], "SELECT count(*) FROM pm_booking_revision") == 1
    with ThreadPoolExecutor(2) as pool:
        replies = list(
            pool.map(
                lambda name: f.write(planner, path, {"name": name}, 4, "PATCH"), ["one", "two"]
            )
        )
    assert sorted(r.status_code for r in replies) == [200, 409]


def test_hidden_invalid_and_unauthorized(planner, env):
    url = f.PM + ROOT
    f.problem(f.TestClient(env[0]).get(url), 401, "SESSION_EXPIRED")
    f.problem(f.signed(env, f.ADMIN).get(url), 403, "PERMISSION_DENIED")
    f.problem(planner.get(url + "?asset_group_id=hidden"), 404, "NOT_FOUND")
    f.problem(planner.get(url + "/unknown"), 404, "NOT_FOUND")
    for item in [dict(minimum(), from_date="2027-01-01"), dict(minimum(), min_available=-1)]:
        f.problem(
            f.write(planner, ROOT, dict(**base(env), changes=[item])), 422, "VALIDATION_FAILED"
        )
    f.problem(f.write(planner, ROOT, dict(**base(env), changes=[move("hidden")])), 404, "NOT_FOUND")
    path = create(planner, env, minimum())
    f.problem(f.write(planner, path + "/evaluate", {}, 3), 409, "VERSION_CONFLICT")
    f.problem(
        f.write(f.signed(env, f.REVIEWER), path + "/evaluate", {}, 1), 403, "PERMISSION_DENIED"
    )


def test_second_move_loses_crew_and_rolls_back_all(planner, env):
    f.add(env, jid="other", kit=False)
    f.execute(env, "DELETE FROM pm_downtime")
    f.execute(env, "UPDATE pm_crew_capacity SET capacity_min=180 WHERE capacity_date='2026-06-03'")
    f.success(f.write(planner, f.BOOK, f.choose(planner), 1))
    f.success(f.write(planner, "/jobs/other/booking", f.choose(planner, "other"), 1))
    path = create(planner, env, move(), move("other"))
    evaluate(planner, path)
    tables = (
        "pm_booking",
        "pm_booking_revision",
        "pm_part_allocation",
        "pm_crew_allocation",
        "core_audit_event",
        "core_change_event",
        "pm_schedule_evaluation",
    )

    def state():
        with db.connect(env[1]) as c:
            return [
                c.exec_driver_sql(f"SELECT * FROM {table} ORDER BY rowid").all() for table in tables
            ]

    before = state()
    f.problem(approve(planner, path, jobs=["j", "other"]), 409, "PLAN_CONFLICT")
    assert state() == before
    assert f.read(planner, path)["status"] == "evaluated"
