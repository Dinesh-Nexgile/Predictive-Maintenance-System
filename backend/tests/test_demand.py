"""PM-F12 demand and conflicts. All updates go through production writers."""

import json
from concurrent.futures import ThreadPoolExecutor

import test_scheduling as f
from aimi.core import db, history, permissions
from aimi.core.clock import iso
from aimi.pm import resources

seeded = f.seeded
env = f.env
planner = f.planner
PERIOD = "?from=2026-06-01&to=2026-06-08"
DEMAND = "/resources/demand" + PERIOD
CONFLICTS = "/resources/conflicts" + PERIOD


def part(planner, endpoint=DEMAND, day="2026-06-04"):
    return next(
        item for item in f.read(planner, endpoint + "&part_id=p")["items"] if item["date"] == day
    )


def test_single_kit_concurrent_claims_and_release(planner, env):
    f.add(env)
    with ThreadPoolExecutor(2) as pool:
        replies = list(
            pool.map(
                lambda jid: f.write(planner, f"/jobs/{jid}/allocations", f.START, 1), ["j", "other"]
            )
        )
    assert sorted(r.status_code for r in replies) == [201, 409]
    f.problem(next(r for r in replies if r.status_code == 409), 409, "INSUFFICIENT_STOCK")
    shortage = part(planner, CONFLICTS)
    assert shortage["competing_jobs"] == ["j", "other"]
    assert shortage["confirmed"] == 2 and shortage["covered"] == 1
    assert shortage["available"] == 0 and shortage["reserved"] == 1 and shortage["shortage"] == 1
    assert shortage["latest_order_date"] == "2026-06-02"
    assert shortage["first_shortage"]
    assert not shortage["alternatives"]
    aid = f.scalar(env[1], "SELECT id FROM pm_part_allocation")
    f.success(f.write(planner, f"/allocations/{aid}/release", {"reason": "Correction"}), 200)
    assert part(planner)["available"] == 1
    assert part(planner)["covered"] == 0


def test_delivery_delay_and_review_does_not_move(planner, env):
    f.change(planner, "/resources/stock", dict(f.STOCK, on_hand=0))
    delivery = f.success(
        f.write(
            planner, "/resources/deliveries", dict(f.STOCK, quantity=1, expected_date="2026-06-04")
        )
    )
    db.write(
        env[1], lambda c: f.forecast(c, version=2, deadline="2026-06-08", finish=f.LAST + f.DAY)
    )
    f.success(f.write(planner, f.BOOK, f.choose(planner), 1))
    assert part(planner)["provisional"] == 1
    f.change(
        planner, "/resources/deliveries", {"id": delivery["id"], "expected_date": "2026-06-05"}
    )
    row = part(planner, CONFLICTS)
    assert row["shortage"] == 1 and row["demand"][0]["review_required"]
    assert {r["kind"] for r in row["alternatives"]} == {"move", "delivery"}
    assert row["alternatives"][0]["start_at"] == iso(f.LAST)
    assert f.scalar(env[1], "SELECT start_at FROM pm_booking") == f.SECOND
    assert f.scalar(env[1], "SELECT count(*) FROM pm_booking_revision") == 1


def test_missing_unreliable_lead_and_daily_crew(planner, env):
    f.change(planner, "/resources/crew", dict(f.CREW, capacity_min=60))
    f.execute(env, "UPDATE pm_part SET lead_time_days=NULL,lead_time_reliable=0")
    row = part(planner)
    assert row["latest_order_date"] is None and row["limitation"] == "Lead time not reliable"
    crew = f.read(planner, CONFLICTS + "&skill_id=k")["items"][0]
    assert crew["shortage"] == 120 and crew["unit"] == "minutes" and not crew["alternatives"]
    f.execute(env, "DELETE FROM pm_part_stock")
    assert part(planner, CONFLICTS)["shortage"] is None


def test_hidden_competitor_and_forbidden_paths(planner, env):
    f.execute(env, "UPDATE pm_asset SET site_id='s' WHERE id='h'")
    uid = f.scalar(env[1], "SELECT owner_user_id FROM pm_job WHERE id='hidden'")

    def hold(c):
        ctx = history.Actor(uid, ("PM_PLANNER",), f.NOW, "hidden", None)
        resources.reserve(c, [resources.job(c, "hidden")], f.SECOND, ctx)

    db.write(env[1], hold)
    forbidden = f.signed(env, f.ADMIN)
    reviewer = f.signed(env, f.REVIEWER)
    for endpoint in [DEMAND, CONFLICTS]:
        row = part(planner, endpoint)
        assert row["causes"] == [permissions.OUTSIDE]
        assert "hidden" not in json.dumps(row)
        assert row["reserved"] is row["available"] is row["shortage"] is None
        f.read(reviewer, endpoint)
        f.problem(f.TestClient(env[0]).get(f.PM + endpoint), 401, "SESSION_EXPIRED")
        f.problem(forbidden.get(f.PM + endpoint), 403, "PERMISSION_DENIED")
        for query in [
            "&site_id=unknown",
            "&asset_group_id=hidden",
            "&skill_id=missing",
            "&part_id=unknown",
        ]:
            f.problem(planner.get(f.PM + endpoint + query), 404, "NOT_FOUND")
    f.problem(
        planner.get(f.PM + "/resources/demand?from=2026-06-02&to=2026-06-01"),
        422,
        "VALIDATION_FAILED",
    )


def test_potential_work_separate_and_superseded_actions(planner, env):
    f.add(env, jid="future", asset="b", cid="d")
    for table in ("job_part", "job_skill", "job"):
        field = "id" if table == "job" else "job_id"
        f.execute(env, f"DELETE FROM pm_{table} WHERE {field}='future'")
    f.execute(
        env,
        """INSERT INTO pm_recommendation VALUES('new-rec','al-future',2,'{}',NULL,'[]',
       'opt-future','[]','new',?)""",
        f.NOW,
    )
    row = part(planner)
    assert row["confirmed"] == 1 and row["potential"] == 1
    assert row["remaining"] == 0 and row["shortage"] == 0
    assert not f.read(planner, CONFLICTS)["items"]


def test_reallocation_requires_a_passing_replacement_for_the_donor(planner, env):
    f.execute(
        env,
        "INSERT INTO pm_component(id,asset_id,component_type_id,name) VALUES('spare','a','m','Secondary')",
    )
    f.add(env, jid="donor", cid="spare")
    db.write(
        env[1],
        lambda c: f.forecast(
            c, cid="spare", version=2, deadline="2026-06-06", finish=f.LAST + f.DAY
        ),
    )
    f.execute(env, "UPDATE pm_alert SET urgency_score=1 WHERE id='al-donor'")
    f.success(f.write(planner, "/jobs/donor/allocations", f.START, 1))
    assert not part(planner, CONFLICTS)["alternatives"]
    f.success(
        f.write(
            planner, "/resources/deliveries", dict(f.STOCK, quantity=1, expected_date="2026-06-05")
        )
    )
    suggestions = part(planner, CONFLICTS)["alternatives"]
    transfer = next(item for item in suggestions if item["kind"] == "reallocate")
    assert transfer["from_job_id"] == "donor" and transfer["job_id"] == "j"
    assert transfer["start_at"] == iso(f.SECOND) and transfer["replacement_at"] == iso(f.LAST)
    assert f.scalar(env[1], "SELECT count(*) FROM pm_booking") == 0
    assert (
        f.scalar(env[1], "SELECT job_id FROM pm_part_allocation WHERE released_at IS NULL")
        == "donor"
    )


def test_default_conflict_period_starts_on_site_local_day(planner, env):
    f.execute(env, "UPDATE pm_site SET timezone='Asia/Kolkata' WHERE id='s'")
    f.execute(env, "UPDATE core_feed SET batch_to_at=?", f.NOW + 8 * f.H)
    assert f.read(planner, "/resources/conflicts?site_id=s")["from_date"] == "2026-06-02"
