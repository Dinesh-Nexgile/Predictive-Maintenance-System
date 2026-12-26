"""PM-F06 and PM-F12. Real SQLite, strict transport, immutable decisions, contested supply."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest
import test_identity as accounts
from aimi.core import db, history, permissions
from aimi.core.clock import iso, parse_instant
from aimi.pm import bookings, resources, scheduling
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy.exc import IntegrityError
from test_assets import NOW, PM, setup_equipment
from test_identity import ADMIN, PLANNER, REVIEWER, issue, problem, scalar, signed

seeded = accounts.seeded
env = accounts.env
H = 3_600_000
DAY = 24 * H
FIRST = parse_instant("2026-06-03T08:00:00Z")
SECOND = FIRST + DAY
LAST = SECOND + DAY
EVALUATE = "/jobs/j/schedule-evaluations"
BOOK = "/jobs/j/booking"
ALLOCATE = "/jobs/j/allocations"
START = {"start_at": iso(SECOND)}
CREW = {"site_id": "s", "skill_id": "k", "capacity_date": "2026-06-04"}
STOCK = {"site_id": "s", "part_id": "p"}


def forecast(c, cid="c", version=1, deadline="2026-06-04", finish=LAST):
    meta = {
        "lead_time_days": 1,
        "conservative_finish_at": iso(finish) if finish is not None else None,
    }
    c.exec_driver_sql(
        """INSERT INTO pm_forecast(id,component_id,version_no,issued_at,status,
        act_by_date,uncertainty_json,change_cause,method,model_result_id,remaining_early,remaining_expected,remaining_late)
        VALUES(?,?,?,?,'available',?,?,'condition','formula',?,30,35,40)""",
        (f"f-{cid}-{version}", cid, version, NOW, deadline, json.dumps(meta), "model-" + cid),
    )


def approved(c, uid, jid, asset="a", cid="c", duration=180, kit=True, compatibility="pump"):
    if not c.exec_driver_sql("SELECT 1 FROM pm_model_result WHERE component_id=?", (cid,)).first():
        c.exec_driver_sql(
            """INSERT INTO pm_model_result(id,component_id,assessed_at,method,
            backup_reason,inputs_json,formula_json) VALUES(?,?,?,'formula','fixture','{}','{}')""",
            ("model-" + cid, cid, NOW),
        )
        forecast(c, cid)
    c.exec_driver_sql(
        """INSERT INTO pm_anomaly VALUES(?,?,?,'active','watch',?,?,1,'[]',
        'steady','formula',?,NULL)""",
        ("an-" + jid, cid, jid, NOW, NOW, "model-" + cid),
    )
    c.exec_driver_sql(
        """INSERT INTO pm_alert(id,asset_id,component_id,anomaly_id,urgency,urgency_score,
        urgency_reasons_json,first_identified_at,visible_at) VALUES(?,?,?,?,'high',12,'{}',?,?)""",
        ("al-" + jid, asset, cid, "an-" + jid, NOW, NOW),
    )
    c.exec_driver_sql(
        """INSERT INTO pm_action_option VALUES(?,NULL,'Service',?,?, 'Test',?,?,?)""",
        (
            "opt-" + jid,
            duration,
            duration,
            compatibility,
            json.dumps({"pump": 1} if kit else {}),
            json.dumps({"Tech": duration}),
        ),
    )
    c.exec_driver_sql(
        """INSERT INTO pm_recommendation VALUES(?,?,1,'{}',NULL,'[]',?,'[]','schedule',?)""",
        ("rec-" + jid, "al-" + jid, "opt-" + jid, NOW),
    )
    c.exec_driver_sql(
        """INSERT INTO pm_action_decision VALUES(?,?,?,0,NULL,'{}',?,?)""",
        ("dec-" + jid, "rec-" + jid, "opt-" + jid, uid, NOW),
    )
    c.exec_driver_sql(
        """INSERT INTO pm_job(id,code,asset_id,component_id,alert_id,action_decision_id,
        owner_user_id,duration_min) VALUES(?,?,?,?,?,?,?,?)""",
        (jid, jid, asset, cid, "al-" + jid, "dec-" + jid, uid, duration),
    )
    resources.resolve_requirements(c, jid)


def setup(c):
    uid = setup_equipment(c)
    c.exec_driver_sql("INSERT INTO pm_site VALUES('away','OTHER','Other','UTC')")
    c.exec_driver_sql("UPDATE pm_asset SET site_id='away' WHERE id='h'")
    c.exec_driver_sql("INSERT INTO pm_part VALUES('p','pump','Pump kit',2,1)")
    c.exec_driver_sql("INSERT INTO pm_part_stock VALUES('p','s',1,?,1)", (NOW,))
    c.exec_driver_sql("INSERT INTO pm_skill VALUES('k','Tech','Technician')")
    c.exec_driver_sql(
        "INSERT INTO pm_crew_capacity VALUES('s','k',?,480,1)",
        [(f"2026-06-0{n}",) for n in range(1, 7)],
    )
    c.exec_driver_sql(
        """INSERT INTO pm_service_window VALUES(?,'a',?,?,NULL,1)""",
        [(f"w{i}", at, at + 4 * H) for i, at in enumerate((FIRST, SECOND, LAST), 1)],
    )
    c.exec_driver_sql("""INSERT INTO pm_minimum_requirement(id,site_id,min_available,from_date)
                      VALUES('minimum','s',1,'2026-06-01')""")
    c.exec_driver_sql(
        "INSERT INTO pm_downtime VALUES('busy','b',?,?,'planned',1)", (FIRST, FIRST + H)
    )
    c.exec_driver_sql(
        """INSERT INTO pm_asset_state VALUES(?,'healthy',NULL,0,?,'known_available',?)""",
        [(aid, NOW, NOW) for aid in ("a", "b", "h")],
    )
    c.exec_driver_sql(
        """INSERT INTO pm_availability_record VALUES(?,?,'known_available',NULL,?,?,?)""",
        [("status-" + aid, aid, NOW, NOW, uid) for aid in ("a", "b", "h")],
    )
    approved(c, uid, "j")
    approved(c, uid, "hidden", "h", "hidden")
    return uid


@pytest.fixture
def planner(env):
    db.write(env[1], setup)
    return signed(env, PLANNER)


def write(client, url, body, version=None, method="POST", key=None):
    return issue(client, method, PM + url, body, version, key)


def success(result, code=201):
    assert result.status_code == code, result.text
    assert result.json()["data_origin"] == "synthetic"
    return result.json()


def read(client, url):
    return success(client.get(PM + url), 200)


def change(client, url, body, version=1, key=None):
    return success(write(client, url, body, version, "PATCH", key), 200)


def evaluate(client, jid="j"):
    return success(write(client, f"/jobs/{jid}/schedule-evaluations", {}))


def choose(client, jid="j", candidate="w2"):
    return {"candidate_id": candidate, "evaluation_id": evaluate(client, jid)["id"]}


def execute(env, sql, *args):
    db.write(env[1], lambda c: c.exec_driver_sql(sql, args))


def add(env, jid="other", **options):
    uid = scalar(env[1], "SELECT owner_user_id FROM pm_job WHERE id='j'")
    db.write(env[1], lambda c: approved(c, uid, jid, **options))


def test_pm_f06_a1_decision_boundaries_and_pure_overlay(planner, env, clocks, next_id):
    path = env[1]
    result = success(write(planner, EVALUATE, {}, key="same"))
    assert success(write(planner, EVALUATE, {}, key="same")) == result
    assert result["selected_id"] == "w2" and result["result"] == "recommended"
    first, second, last = result["candidates"]
    assert first["status"] == last["status"] == "conflict"
    assert first["exception_allowed"] and last["exception_allowed"]
    assert any("minimum" in reason for reason in first["conflicts"])
    assert "Start after act-by." in last["conflicts"]
    assert second["can_book"] and second["margin"] == 0
    kit = next(q for q in second["checks"] if q["name"] == "parts")
    assert kit["latest_order_date"] == "2026-06-02"
    assert read(planner, "/schedule-evaluations")["total"] == 1
    with db.connect(path) as c:
        c.exec_driver_sql("PRAGMA query_only=1")
        row = resources.job(c, "j")
        copy = scheduling.evaluate(
            c,
            [row],
            None,
            options=[
                {
                    "id": next_id(),
                    "source": "window",
                    "start_at": clocks.synthetic(),
                    "end_at": NOW + DAY,
                }
            ],
        )
        assert copy["result"] == "unresolved"
        assert "Preparation incomplete." in copy["candidates"][0]["conflicts"]
    for table in ("pm_part_allocation", "pm_crew_allocation", "pm_booking"):
        assert scalar(path, "SELECT count(*) FROM " + table) == 0
    assert scalar(path, "SELECT count(*) FROM pm_schedule_evaluation") == 1


@given(st.integers(-1000, 1000), st.permutations(["A", "B", "C"]))
def test_timing_bounds_and_ranking_independent_of_input_order(extra, order):
    def evaluate(label):
        return scheduling.evaluate_candidate(
            {
                "id": label,
                "source": "downtime" if label == "C" else "window",
                "start_at": FIRST,
                "end_at": FIRST + 3 * H,
            },
            180,
            "UTC",
            [(FIRST, "2026-06-03", FIRST + 3 * H + extra)],
            [],
            [],
            [(FIRST, FIRST + H)],
        )

    options = [evaluate(k) for k in order]
    assert scheduling.compare(options) == scheduling.compare(reversed(options))
    assert scheduling.compare(options)["selected_id"] == ("C" if extra >= 0 else None)
    assert options[0]["can_book"] == (extra >= 0)
    assert options[0]["added_min"] == 120


@given(st.lists(st.tuples(st.integers(-10, 25), st.integers(1, 10)), max_size=20))
def test_added_outage_matches_distinct_minutes(parts):
    occupied = {m for start, length in parts for m in range(start, start + length)}
    spans = [(start * 60_000, (start + length) * 60_000) for start, length in parts]
    assert scheduling.added_minutes(0, 20 * 60_000, spans) == len(set(range(20)) - occupied)


def test_provisional_missing_coverage_and_unresolved_worklist(planner, env):
    execute(env, "DELETE FROM pm_part_stock")
    execute(env, "DELETE FROM pm_crew_capacity")
    result = evaluate(planner)
    assert result["result"] == "provisional"
    item = result["candidates"][1]
    assert len(item["unconfirmed"]) == 2 and not item["exception_allowed"]
    assert result["candidates"][0]["status"] == "conflict"
    body = {"evaluation_id": result["id"], "candidate_id": "w2", "exception_reason": "Urgent"}
    problem(write(planner, BOOK, body, 1), 409, "PLAN_OUT_OF_DATE")
    problem(write(planner, ALLOCATE, START, 1), 409, "PLAN_OUT_OF_DATE")
    db.write(env[1], lambda c: forecast(c, version=2, deadline=None, finish=None))
    assert len(evaluate(planner)["candidates"][1]["unconfirmed"]) == 4
    execute(env, "UPDATE pm_service_window SET end_at=start_at+1000")
    assert evaluate(planner)["result"] == "unresolved"
    work = read(planner, "/schedule-evaluations?result=unresolved")
    assert work["total"] == 1 and len(work["items"][0]["candidates"]) == 3
    execute(env, "DELETE FROM pm_service_window")
    assert not evaluate(planner)["candidates"]


def test_group_commitment_and_daily_minimum_on_overnight_job(planner, env):
    group = scalar(env[1], "SELECT asset_group_id FROM pm_asset WHERE id='a'")
    late = SECOND + 15 * H
    execute(
        env, "UPDATE pm_service_window SET start_at=?,end_at=? WHERE id='w2'", late, late + 4 * H
    )
    execute(
        env,
        "INSERT INTO pm_minimum_requirement(id,site_id,min_available,from_date) VALUES('tight','s',2,'2026-06-05')",
    )
    for asset in ["a", None]:
        success(
            write(
                planner,
                "/planning/commitments",
                {
                    "asset_group_id": group,
                    "asset_id": asset,
                    "name": "Delivery",
                    "start_at": iso(late + 2 * H),
                    "end_at": iso(late + 4 * H),
                    "required_assets": 1,
                },
            )
        )
    checks = evaluate(planner)["candidates"][1]["checks"]
    reasons = {r["name"] for r in checks if r["status"] == "conflict"}
    assert {"asset_commitment", "group_commitment", "minimum"} <= reasons
    assert [(r["date"], r["required"]) for r in checks if r["name"] == "crew"] == [
        ("2026-06-04", 60),
        ("2026-06-05", 120),
    ]


def test_pm_f06_a2_forecast_review_and_versioned_reschedule(planner, env):
    path = env[1]
    execute(env, "UPDATE pm_job SET code='JOB-042' WHERE id='j'")
    db.write(path, lambda c: forecast(c, version=2, finish=SECOND + 3 * H))
    choice = choose(planner)
    booking = success(write(planner, BOOK, choice, 1, key="book"))
    assert success(write(planner, BOOK, choice, 1, key="book")) == booking
    problem(
        write(planner, BOOK, dict(choice, candidate_id="w1"), 1, key="book"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    problem(write(planner, BOOK, choice, 1), 409, "INVALID_TRANSITION")
    assert scalar(path, "SELECT state FROM pm_alert WHERE id='al-j'") == "planned"
    assert scalar(path, "SELECT count(*) FROM pm_alert_history WHERE alert_id='al-j'") == 1
    assert read(planner, "/schedule-evaluations")["total"] == 0

    def shorten(c):
        forecast(c, version=3, finish=SECOND + 3 * H - 60_000)
        for _ in range(2):
            bookings.review(c, history.system(), "forecast", component_id="c")

    db.write(path, shorten)
    flagged = read(planner, "/bookings?review_required=true")["items"][0]
    assert flagged["start_at"] == iso(SECOND) and flagged["version"] == 2
    assert "Finish after conservative crossing" in flagged["review_causes"][0]
    move = f"/bookings/{booking['id']}/reschedule"
    target = dict(choice, candidate_id="w3", reason="Site request")
    problem(write(planner, move, target, 1), 409, "VERSION_CONFLICT")
    problem(write(planner, move, target, 2), 422, "REASON_REQUIRED")
    target["exception_reason"] = "Late finish approved"
    problem(write(planner, move, dict(target, reason=" "), 2), 422, "REASON_REQUIRED")
    updated = success(write(planner, move, target, 2, key="move"), 200)
    assert success(write(planner, move, target, 2, key="move"), 200) == updated
    assert not updated["review_required"] and updated["version"] == 3
    assert updated["exception_reason"] == "Late finish approved"
    old, new = updated["revisions"]
    assert old["new_start_at"] == new["old_start_at"] == iso(SECOND)
    assert new["new_start_at"] == iso(LAST) and new["reason"] == "Site request"
    assert new["actor_user_id"] == booking["confirmed_by"]
    with pytest.raises(IntegrityError):
        execute(env, "UPDATE pm_booking_revision SET reason='rewrite'")
    assert scalar(path, "SELECT count(*) FROM pm_part_allocation WHERE released_at IS NULL") == 1
    assert scalar(path, "SELECT count(*) FROM pm_crew_allocation WHERE released_at IS NULL") == 1


def test_pm_f15_a2_reviewer_can_trace_reschedule_and_reason(planner, env):
    execute(env, "UPDATE pm_job SET code='JOB-042' WHERE id='j'")
    booking = success(write(planner, BOOK, choose(planner), 1))
    move = f"/bookings/{booking['id']}/reschedule"
    target = dict(
        choose(planner, candidate="w3"),
        reason="Site request",
        exception_reason="Late finish approved",
    )
    updated = success(write(planner, move, target, booking["version"]), 200)
    new = updated["revisions"][-1]
    reviewer = signed(env, REVIEWER)
    problem(write(reviewer, move, target, updated["version"]), 403, "PERMISSION_DENIED")
    query = "/history?job=JOB-042&action=booking.reschedule"
    changes = read(reviewer, query)
    assert changes["total"] == 1
    assert read(reviewer, query + "&asset=M-a") == changes
    assert read(reviewer, query + "&asset=M-b")["total"] == 0
    event = changes["items"][0]
    assert event["object_id"] == booking["id"] and event["action"] == "booking.reschedule"
    assert event["actor"] == PLANNER
    assert event["actor_user_id"] == new["actor_user_id"] and event["reason"] == new["reason"]
    assert event["new"]["exception_reason"] == target["exception_reason"]
    for key in ("start_at", "end_at"):
        assert event["previous"][key] == new["old_" + key] == booking[key]
        assert event["new"][key] == new["new_" + key] == updated[key]


def test_pm_f08_a2_reschedule_one_of_two_jobs_counts_the_parent_once(planner, env):
    add(env, "inspection", duration=60, kit=False)
    reader = signed(env, REVIEWER)
    group = scalar(env[1], "SELECT asset_group_id FROM pm_asset WHERE id='a'")
    current = f"/readiness?filter_id={group}"
    projected = f"/readiness/projection?from=2026-06-04&to=2026-06-05&filter_id={group}"
    baseline = read(reader, current)["items"][0]
    assert baseline["available"] == 1

    def counts():
        days = read(reader, projected)["items"][0]["days"]
        return [(d["available"], d["outages"]) for d in days]

    assert counts() == [(1, []), (1, [])]
    success(write(planner, BOOK, choose(planner), 1))
    second = success(write(planner, "/jobs/inspection/booking", choose(planner, "inspection"), 1))
    assert counts() == [(0, ["a"]), (1, [])]
    move = f"/bookings/{second['id']}/reschedule"
    target = dict(
        choose(planner, "inspection", "w3"),
        reason="Separate inspection",
        exception_reason="Reviewed late start and finish",
    )
    success(write(planner, move, target, second["version"]), 200)
    assert counts() == [(0, ["a"]), (0, ["a"])]
    after = read(reader, current)["items"][0]
    for key in ("total", "available", "unavailable", "unknown", "percentage", "sources"):
        assert after[key] == baseline[key]


def test_pm_f12_a1_changed_delivery_review_receipt_and_release(planner, env):
    change(planner, "/resources/stock", dict(STOCK, on_hand=0))
    delivery = success(
        write(planner, "/resources/deliveries", dict(STOCK, quantity=1, expected_date="2026-06-04"))
    )
    db.write(env[1], lambda c: forecast(c, version=2, deadline="2026-06-08", finish=LAST + DAY))
    booked = success(write(planner, BOOK, choose(planner), 1))
    item = next(r for r in booked["allocations"] if r["kind"] == "part")
    assert item["delivery_id"] == delivery["id"]
    change(planner, "/resources/deliveries", {"id": delivery["id"], "expected_date": "2026-06-05"})
    flagged = read(planner, "/bookings?review_required=true")["items"][0]
    assert flagged["earliest_window"]["start_at"] == iso(LAST)
    assert (
        flagged["start_at"] == booked["start_at"]
        and flagged["allocations"] == booked["allocations"]
    )
    change(planner, "/resources/deliveries", {"id": delivery["id"], "received_at": iso(NOW)}, 2)
    assert read(planner, "/resources/stock")["items"][0]["on_hand"] == 1
    problem(
        write(planner, "/resources/deliveries", {"id": delivery["id"], "quantity": 2}, 3, "PATCH"),
        409,
        "INVALID_TRANSITION",
    )
    add(env)
    problem(write(planner, "/jobs/other/allocations", START, 1), 409, "INSUFFICIENT_STOCK")
    release = f"/allocations/{item['id']}/release"
    first = success(write(planner, release, {}, key="release"), 200)
    assert success(write(planner, release, {}, key="release"), 200) == first
    problem(write(planner, release, {}), 409, "INVALID_TRANSITION")
    problem(
        write(planner, release, {"reason": "Other"}, key="release"), 409, "IDEMPOTENCY_MISMATCH"
    )
    assert success(write(planner, "/jobs/other/allocations", START, 1))["allocations"]


@pytest.mark.parametrize(
    ("url", "kit"), [("allocations", True), ("allocations", False), ("booking", True)]
)
def test_pm_f12_a1_last_resource_race_no_partial_writes(planner, env, url, kit):
    add(env)
    if not kit:
        execute(env, "UPDATE pm_part_stock SET on_hand=2")
        execute(env, "UPDATE pm_crew_capacity SET capacity_min=180")
    clients = [planner, signed(env, PLANNER)]
    payloads = [choose(planner, j) if url == "booking" else START for j in ("j", "other")]
    barrier = Barrier(2)

    def race(index):
        barrier.wait()
        jid = ("j", "other")[index]
        return write(clients[index], f"/jobs/{jid}/{url}", payloads[index], 1, key="race")

    with ThreadPoolExecutor(2) as pool:
        won, lost = sorted(pool.map(race, [0, 1]), key=lambda r: r.status_code)
    problem(lost, 409, "INSUFFICIENT_STOCK")
    jid = success(won)["job_id"]
    idx = int(jid == "other")
    assert (
        success(write(clients[idx], f"/jobs/{jid}/{url}", payloads[idx], 1, key="race"))
        == won.json()
    )
    active = read(planner, "/resources/allocations")
    assert active["total"] == 2 and {r["job_id"] for r in active["items"]} == {jid}
    assert scalar(env[1], "SELECT count(*) FROM pm_booking") == int(url == "booking")
    assert (
        scalar(env[1], "SELECT count(*) FROM core_audit_event WHERE action='allocation.reserve'")
        == 1
    )


def test_inspection_exact_shift_and_physical_conflict(planner, env):
    add(env, "inspection", duration=60, kit=False)
    add(env, "extra", duration=240, kit=False)
    result = success(write(planner, "/jobs/inspection/allocations", START, 1))
    assert len(result["allocations"]) == 1 and result["allocations"][0]["minutes"] == 60
    success(write(planner, "/jobs/extra/allocations", START, 1))
    assert evaluate(planner)["selected_id"] == "w2"
    change(planner, "/resources/crew", dict(CREW, capacity_min=479))
    candidate = choose(planner)
    problem(
        write(planner, BOOK, dict(candidate, exception_reason="Please"), 1),
        409,
        "INSUFFICIENT_STOCK",
    )
    assert scalar(env[1], "SELECT count(*) FROM pm_part_allocation") == 0
    change(planner, "/resources/crew", dict(CREW, capacity_min=480), 2)
    held = success(write(planner, ALLOCATE, START, 1))
    confirmed = success(write(planner, BOOK, candidate, 1))
    assert held["allocations"] == confirmed["allocations"]
    assert (
        scalar(env[1], "SELECT sum(minutes) FROM pm_crew_allocation WHERE released_at IS NULL")
        == 480
    )
    change(planner, "/resources/crew", dict(CREW, capacity_min=300), 3)
    assert read(planner, "/bookings?review_required=true")["total"] == 1


def test_shared_stops_all_or_none_and_earliest_deadline(planner, env, monkeypatch):
    add(env, "inspection", duration=60, kit=False)
    add(env, "incompatible", compatibility="other")
    add(env, "cross", asset="b", cid="d")
    choices = read(planner, "/assets/a/shared-stop-options")
    assert choices["total"] == 1
    body = choices["items"][0]
    assert body["job_ids"] == ["inspection", "j"] and body["candidate_id"] == "w2"
    for target in ("incompatible", "cross", "j"):
        problem(
            write(planner, "/shared-stops", dict(body, job_ids=[target, "j"])),
            422,
            "VALIDATION_FAILED",
        )
    problem(write(planner, "/shared-stops", dict(body, versions=[2, 1])), 409, "VERSION_CONFLICT")
    problem(
        write(planner, "/shared-stops", dict(body, recommendation_ids=[])),
        409,
        "RECOMMENDATION_SUPERSEDED",
    )
    execute(env, "UPDATE pm_crew_capacity SET capacity_min=200")
    assert read(planner, "/assets/a/shared-stop-options")["total"] == 0
    problem(write(planner, "/shared-stops", body), 409, "INSUFFICIENT_STOCK")
    execute(env, "UPDATE pm_crew_capacity SET capacity_min=480")
    original = history.record

    def fail(c, ctx, action, *args, **kwargs):
        if action == "stop.confirm":
            raise RuntimeError("injected rollback")
        return original(c, ctx, action, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(history, "record", fail)
        problem(write(planner, "/shared-stops", body, key="shared"), 500, "INTERNAL_ERROR")
    for table in (
        "pm_shared_stop",
        "pm_booking",
        "pm_booking_revision",
        "pm_part_allocation",
        "pm_crew_allocation",
        "pm_alert_history",
    ):
        assert scalar(env[1], "SELECT count(*) FROM " + table) == 0
    stop = success(write(planner, "/shared-stops", body, key="shared"))
    assert success(write(planner, "/shared-stops", body, key="shared")) == stop
    assert len(stop["bookings"]) == 2
    assert {r["shared_stop_id"] for r in stop["bookings"]} == {stop["id"]}
    assert {r["start_at"] for r in stop["bookings"]} == {iso(SECOND)}
    assert scalar(env[1], "SELECT sum(minutes) FROM pm_crew_allocation") == 240
    problem(write(planner, "/shared-stops", body), 409, "INVALID_TRANSITION")


def test_planning_and_supply_inputs_exact_versions_and_receipt(planner, env):
    # Catalogue rows have no physical version, so use audit revisions for optimistic locking.
    execute(
        env,
        "UPDATE pm_asset SET asset_group_id=(SELECT asset_group_id FROM pm_asset WHERE id='b') WHERE id='h'",
    )
    group = scalar(env[1], "SELECT asset_group_id FROM pm_asset WHERE id='a'")
    interval = {"asset_id": "a", "start_at": iso(FIRST), "end_at": iso(FIRST + H)}
    records = [
        (
            "/resources/parts",
            {"code": "part", "name": "Part"},
            {"lead_time_days": 2, "lead_time_reliable": True},
        ),
        ("/resources/skills", {"code": "skill", "name": "Skill"}, {"name": "Technician"}),
        ("/resources/stock", {"site_id": "away", "part_id": "p", "on_hand": 3}, {"on_hand": 2}),
        (
            "/resources/crew",
            dict(CREW, capacity_date="2026-06-20", capacity_min=480),
            {"capacity_min": 300},
        ),
        (
            "/resources/deliveries",
            dict(STOCK, quantity=2, expected_date="2026-06-05"),
            {"quantity": 3},
        ),
        ("/planning/windows", interval, {"note": "Inspection"}),
        ("/planning/downtime", dict(interval, reason="Service"), {"end_at": iso(FIRST + 3 * H)}),
        (
            "/planning/minimums",
            {"asset_group_id": group, "min_available": 1, "from_date": "2026-06-01"},
            {"to_date": "2026-06-02"},
        ),
        (
            "/planning/commitments",
            dict(interval, name="Trip", asset_group_id=group, required_assets=1),
            {"name": "Updated trip"},
        ),
    ]
    for url, payload, changes in records:
        created = write(planner, url, payload, key="create")
        row = success(created)
        assert created.headers["ETag"] == '"1"'
        assert success(write(planner, url, payload, key="create")) == row
        keys = (
            {"id": row["id"]}
            if "id" in row
            else {k: row[k] for k in payload if k.endswith(("_id", "_date"))}
        )
        patch = {**keys, **changes, "expected_version": 1}
        updated = write(planner, url, patch, 1, "PATCH", "change")
        assert success(updated, 200)["version"] == 2 and updated.headers["ETag"] == '"2"'
        assert change(planner, url, patch, key="change") == updated.json()
        problem(
            write(planner, url, dict(patch, expected_version=2), 1, "PATCH", "change"),
            409,
            "IDEMPOTENCY_MISMATCH",
        )
        problem(write(planner, url, patch, 1, "PATCH"), 409, "VERSION_CONFLICT")
        problem(write(planner, url, patch, 2, "PATCH"), 409, "VERSION_CONFLICT")
        view = read(planner, url)
        assert any(all(r[k] == v for k, v in {**keys, **changes}.items()) for r in view["items"])
    first = read(planner, "/resources/crew?limit=2")
    second = read(planner, "/resources/crew?limit=2&cursor=" + first["next_cursor"])
    assert first["total"] == second["total"] == 7
    assert first["items"][-1]["capacity_date"] < second["items"][0]["capacity_date"]
    problem(planner.get(PM + "/resources/crew?cursor=x"), 404, "NOT_FOUND")
    assert evaluate(planner)["candidates"][0]["status"] == "conflict"
    problem(write(planner, "/resources/stock", dict(STOCK, on_hand=3)), 409, "INVALID_TRANSITION")
    problem(
        write(
            planner, "/resources/parts", {"code": "C", "name": "Code", "lead_time_reliable": True}
        ),
        422,
        "VALIDATION_FAILED",
    )


def test_invalid_relationships_and_wrong_bodies(planner, env):
    group = scalar(env[1], "SELECT asset_group_id FROM pm_asset WHERE id='a'")
    interval = {"asset_id": "a", "start_at": iso(FIRST), "end_at": iso(FIRST + H)}
    assignment = dict(interval, name="Trip", asset_group_id=group, required_assets=1)
    minimum = {"asset_group_id": group, "min_available": 1, "from_date": "2026-06-04"}
    for url, data in [
        ("/planning/windows", dict(interval, end_at=interval["start_at"])),
        ("/planning/windows", dict(interval, start_at="2026-06-01T10:00:00")),
        ("/planning/windows", dict(interval, end_at=None)),
        ("/planning/windows", dict(interval, unexpected=1)),
        ("/planning/windows", assignment),
        ("/planning/minimums", dict(minimum, site_id="s")),
        ("/planning/minimums", dict(minimum, to_date="2026-06-01")),
        ("/planning/commitments", dict(assignment, required_assets=2)),
        ("/planning/commitments", dict(assignment, asset_id="b")),
        ("/resources/stock", dict(STOCK, on_hand=-1)),
        ("/resources/stock", dict(STOCK, on_hand=True)),
        ("/resources/deliveries", dict(STOCK, quantity=1, expected_date="2026-02-30")),
        (
            "/resources/deliveries",
            dict(STOCK, quantity=1, expected_date="2026-06-01", received_at=iso(LAST)),
        ),
        ("/resources/crew", dict(CREW, capacity_min=1.5)),
        (ALLOCATE, {"start_at": "2026-06-01"}),
        (BOOK, {"candidate_id": "w2"}),
        (EVALUATE, {"irrelevant": None}),
        ("/shared-stops", {"job_ids": ["j"]}),
    ]:
        problem(write(planner, url, data, 1), 422, "VALIDATION_FAILED")
    for url, patch in [
        ("/resources/stock", {"site_id": "s", "on_hand": 5}),
        ("/resources/crew", dict(CREW, capacity_min=None)),
        ("/resources/crew", dict(CREW, quantity=2)),
        ("/resources/crew", dict(CREW, part_id="p")),
        ("/planning/windows", {"id": "w2", "name": "bad"}),
        ("/planning/windows", {"id": "w2"}),
    ]:
        problem(write(planner, url, patch, 1, "PATCH"), 422, "VALIDATION_FAILED")
    for url in (
        "/planning/unknown",
        "/resources/unknown",
        "/schedule-evaluations?result=invalid",
        "/bookings?review_required=sometimes",
        "/resources/crew?limit=201",
    ):
        problem(planner.get(PM + url), 422, "VALIDATION_FAILED")


def test_anonymous_forbidden_and_hidden_objects_for_all_routes(planner, env):
    anonymous = TestClient(env[0])
    admin = signed(env, ADMIN)
    reviewer = signed(env, REVIEWER)
    reads = [
        "/resources/allocations",
        "/resources/parts",
        "/planning/windows",
        "/bookings",
        "/schedule-evaluations",
        "/assets/a/shared-stop-options",
    ]
    for url in reads:
        problem(anonymous.get(PM + url), 401, "SESSION_EXPIRED")
        problem(admin.get(PM + url), 403, "PERMISSION_DENIED")
        if url.startswith(("/resources", "/planning")):
            problem(reviewer.get(PM + url), 403, "PERMISSION_DENIED")
        else:
            assert "items" in read(reviewer, url)
    for method, url in [
        ("POST", "/planning/commitments"),
        ("PATCH", "/planning/windows"),
        ("POST", "/resources/stock"),
        ("PATCH", "/resources/stock"),
        ("POST", ALLOCATE),
        ("POST", "/allocations/id/release"),
        ("POST", EVALUATE),
        ("POST", BOOK),
        ("POST", "/bookings/id/reschedule"),
        ("POST", "/shared-stops"),
    ]:
        problem(write(anonymous, url, {}, method=method), 401, "SESSION_EXPIRED")
        problem(write(reviewer, url, {}, method=method), 403, "PERMISSION_DENIED")
    selected = choose(planner)
    for bad in ("hidden", "absent"):
        for url, body in [
            (f"/jobs/{bad}/schedule-evaluations", {}),
            (f"/jobs/{bad}/allocations", START),
            (f"/jobs/{bad}/booking", selected),
            (f"/allocations/{bad}/release", {}),
            (f"/bookings/{bad}/reschedule", selected),
        ]:
            problem(write(planner, url, body, 1), 404, "NOT_FOUND")
    problem(planner.get(PM + "/assets/h/shared-stop-options"), 404, "NOT_FOUND")
    problem(
        write(planner, "/resources/stock", dict(STOCK, site_id="away", on_hand=1)), 404, "NOT_FOUND"
    )
    problem(
        write(planner, "/resources/stock", dict(STOCK, part_id="x", on_hand=1)), 404, "NOT_FOUND"
    )
    problem(
        write(planner, "/resources/stock", dict(STOCK, site_id="away", on_hand=1), 1, "PATCH"),
        404,
        "NOT_FOUND",
    )
    problem(
        write(
            planner,
            "/planning/windows",
            {"asset_id": "h", "start_at": iso(FIRST), "end_at": iso(SECOND)},
        ),
        404,
        "NOT_FOUND",
    )
    problem(
        write(planner, "/planning/windows", {"id": "missing", "note": "?"}, 1, "PATCH"),
        404,
        "NOT_FOUND",
    )
    problem(write(planner, BOOK, dict(selected, evaluation_id="unknown"), 1), 404, "NOT_FOUND")
    problem(write(planner, BOOK, dict(selected, candidate_id="unknown"), 1), 404, "NOT_FOUND")
    problem(write(planner, BOOK, selected), 409, "VERSION_CONFLICT")


def test_hidden_work_uses_generic_conflict_only(planner, env):
    execute(env, "UPDATE pm_asset SET site_id='s' WHERE id='h'")
    execute(env, "UPDATE pm_minimum_requirement SET min_available=3")
    uid = scalar(env[1], "SELECT owner_user_id FROM pm_job WHERE id='hidden'")

    def reserve_hidden(c):
        ctx = history.Actor(uid, ("PM_PLANNER",), NOW, "hidden", None)
        resources.reserve(c, [resources.job(c, "hidden")], SECOND, ctx)

    db.write(env[1], reserve_hidden)
    assert read(planner, "/resources/allocations")["total"] == 0
    assert read(planner, "/resources/stock")["total"] == 0
    hidden = evaluate(planner)
    checks = hidden["candidates"][1]["checks"]
    assert all(r["observed"] is None for r in checks if r["name"] in ("minimum", "crew", "parts"))
    assert permissions.OUTSIDE in hidden["candidates"][1]["conflicts"]
    assert "hidden" not in json.dumps(hidden)
    problem(write(planner, ALLOCATE, START, 1), 409, "INSUFFICIENT_STOCK")
    assert read(planner, "/schedule-evaluations")["items"][0]["candidates"][1]["margin"] is None
    hid = scalar(env[1], "SELECT id FROM pm_part_allocation WHERE job_id='hidden'")
    problem(write(planner, f"/allocations/{hid}/release", {}), 404, "NOT_FOUND")


def test_stale_recommendation_window_and_malformed_allocation(planner, env):
    original = choose(planner)
    execute(
        env,
        """INSERT INTO pm_recommendation SELECT 'new',alert_id,2,what_changed_json,
        failure_mode_id,evidence_gaps_json,action_option_id,alternatives_json,'Changed',created_at
        FROM pm_recommendation WHERE id='rec-j'""",
    )
    problem(write(planner, BOOK, original, 1), 409, "RECOMMENDATION_SUPERSEDED")
    assert read(planner, "/resources/allocations")["total"] == 0
    choice = choose(planner)
    change(planner, "/planning/windows", {"id": "w2", "start_at": iso(SECOND + H)})
    problem(write(planner, BOOK, choice, 1), 409, "PLAN_OUT_OF_DATE")
    change(planner, "/planning/windows", {"id": "w2", "end_at": iso(SECOND + 2 * H)}, version=2)
    problem(
        write(planner, BOOK, dict(choose(planner), exception_reason="Too short"), 1),
        409,
        "PLAN_OUT_OF_DATE",
    )
    candidate = choose(planner, candidate="w3")
    booking = success(write(planner, BOOK, dict(candidate, exception_reason="Timing approved"), 1))
    assert booking["revisions"][0]["reason"] == "Timing approved"
    change(planner, "/planning/windows", {"id": "w3", "start_at": iso(LAST + H)})
    assert "Approved window changed" in read(planner, "/bookings")["items"][0]["review_causes"][0]
    problem(write(planner, ALLOCATE, START, 1), 409, "PLAN_OUT_OF_DATE")
    problem(write(planner, ALLOCATE, {"start_at": iso(NOW - H)}, 1), 409, "PLAN_OUT_OF_DATE")
    execute(env, "UPDATE pm_job SET status='in_progress' WHERE id='j'")
    problem(write(planner, ALLOCATE, START, 1), 409, "INVALID_TRANSITION")
    problem(write(planner, EVALUATE, {}), 409, "INVALID_TRANSITION")


def test_full_domain_calendar_and_concurrent_versioned_edit(planner, env):
    def calendar(c):
        c.exec_driver_sql("DELETE FROM pm_service_window")
        c.exec_driver_sql(
            "INSERT INTO pm_service_window VALUES(?,'a',?,?,NULL,1)",
            [(f"d{n}", SECOND + n * DAY, SECOND + n * DAY + 8 * H) for n in range(121)],
        )
        c.exec_driver_sql(
            "INSERT INTO pm_downtime VALUES(?,'a',?,?,'Existing',1)",
            [(f"s{n}", SECOND + n * DAY, SECOND + n * DAY + 4 * H) for n in range(0, 121, 2)],
        )

    db.write(env[1], calendar)
    result = evaluate(planner)
    assert len(result["candidates"]) == 182
    assert result["selected_id"] == "s0" and result["candidates"][0]["added_min"] == 0
    clients = [planner, signed(env, PLANNER)]
    barrier = Barrier(2)

    def patch(index):
        barrier.wait()
        return write(
            clients[index], "/planning/windows", {"id": "d0", "note": f"Edit {index}"}, 1, "PATCH"
        )

    with ThreadPoolExecutor(2) as pool:
        won, lost = sorted(pool.map(patch, [0, 1]), key=lambda r: r.status_code)
    assert success(won, 200)["version"] == 2
    problem(lost, 409, "VERSION_CONFLICT")
    assert scalar(env[1], "SELECT count(*) FROM core_audit_event WHERE object_id='d0'") == 1


def test_unknown_deadline_and_unreliable_lead_are_explicit(planner, env):
    execute(env, "UPDATE pm_part SET lead_time_reliable=0,lead_time_days=NULL")
    execute(env, "DELETE FROM pm_job_skill WHERE job_id='j'")
    data = evaluate(planner)["candidates"][1]
    assert data["status"] == "unconfirmed"
    assert next(r for r in data["checks"] if r["name"] == "parts")["latest_order_date"] is None
    with db.connect(env[1]) as c:
        assert scheduling._boundary(c, SimpleNamespace(component_id="absent")) == (None, None, None)
    problem(write(planner, ALLOCATE, START, 1), 409, "PLAN_OUT_OF_DATE")
