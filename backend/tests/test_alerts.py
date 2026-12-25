"""P6-P7 acceptance. Exercise production routes and the real replay pipeline in isolated SQLite."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4

import pytest
import test_identity as users
from aimi.core import db, history, permissions, settings
from aimi.core.clock import iso
from aimi.feed.simulation import HOUR
from aimi.ml import hybrid
from aimi.pm import alerts, anomalies, fixtures, ingest, pipeline, runtime
from aimi.pm.catalogue import stable
from fastapi.testclient import TestClient
from test_identity import ADMIN, PLANNER, REVIEWER, issue, problem, scalar, signed

env, seeded = users.env, users.seeded
PM = "/api/v1/pm"
ALERTS = PM + "/alerts"
JOBS = PM + "/jobs"
AT = fixtures.START + 5 * HOUR
TECH = "pm_technician"


def setup(env, monkeypatch, fixture="june", code="L01", tag="LV-07"):
    # Keep the full catalogue and permissions, install just the evidence under test.
    monkeypatch.setattr(fixtures, "warmup", lambda *args: {})
    path = env[1]

    def prepare(c):
        groups = fixtures.ensure_groups(c, fixture)
        if fixture != "june":
            for username in ("ingest_service", PLANNER, TECH, REVIEWER):
                uid = c.exec_driver_sql(
                    "SELECT id FROM core_user WHERE username=?", (username,)
                ).scalar_one()
                for group in groups.values():
                    permissions.grant(c, history.system(), uid, username.upper(), group)
        manifest = fixtures.seed(c, fixture, str(uuid4()))
        return next(
            r
            for r in manifest["components"]
            if r["code"] == code and (tag is None or r["tag"] == tag)
        )

    return db.write(path, prepare)


def tick(path, at):
    db.write(path, lambda c: c.exec_driver_sql("UPDATE core_feed SET batch_to_at=?", (at,)))


def driver(path, component, values, *, at=AT, epoch=1):
    """Deliver synchronized, observed, steady low-load signal vectors."""

    def assess(c):
        c.exec_driver_sql("UPDATE core_feed SET batch_to_at=?", (at,))
        user = c.exec_driver_sql("SELECT id FROM core_user WHERE username='pm_planner'").scalar()
        rows = []
        for ix, value in enumerate(values):
            instant = at - (len(values) - ix - 1) * HOUR
            for idx, s in enumerate(component["signals"]):
                healthy = s["low"] + (s["high"] - s["low"]) / 4
                rows.append(
                    {
                        "component_signal_id": s["component_signal_id"],
                        "unit": s["unit"],
                        "observed_at": instant,
                        "received_at": instant,
                        "value": value if idx == 0 else healthy,
                        "usage_reading": (instant - fixtures.START) / HOUR,
                        "context": {
                            "state": "steady",
                            "load": "low",
                            "environment": "standard",
                            "epoch": epoch,
                        },
                    }
                )
        imported = ingest.import_rows(c, user, rows, now=at, queue=False)
        assert imported["accepted_count"] == len(rows), imported
        pipeline.reassess(c, component["asset_id"], at)

    db.write(path, assess)


def get(client, path):
    result = client.get(path)
    assert result.status_code == 200, result.text
    return result.json()


def send(client, method, path, body, version=None, *, key=None, status=200):
    result = issue(client, method, path, body, version, key)
    assert result.status_code == status, result.text
    if version:
        assert result.headers["ETag"] == f'"{result.json()["version"]}"'
    return result.json()


def staff(path, name):
    return scalar(path, "SELECT id FROM core_user WHERE username=?", name)


@pytest.fixture
def pump(env, monkeypatch):
    m = setup(env, monkeypatch)
    driver(env[1], m, [1.5, 2.3, 2.3, 2.3, 2.3])
    planner = signed(env, PLANNER)
    page = get(planner, ALERTS)
    assert page["total"] == 1, page
    alert = get(planner, ALERTS + "/" + page["items"][0]["id"])
    return m, planner, alert


def decide(planner, path, r, *, override=False, key=None):
    body = {"owner_user_id": staff(path, PLANNER), "action_option_id": r["action_option_id"]}
    if override:
        body.update(action_option_id=r["options"][-1]["id"], reason="Confirm the cause first")
    return send(
        planner,
        "POST",
        PM + "/recommendations/" + r["id"] + "/decisions",
        body,
        key=key,
        status=201,
    )


def test_pm_f04_a1_measured_hypothesis_links_real_observations(env, pump):
    m, planner, alert = pump
    r = alert["recommendations"][0]
    assert r["provisional"] and r["suspected_condition"] == "Bearing wear"
    assert r["confirmation_check"] == "Inspect bearing or seal"
    assert [o["duration_min"] for o in r["options"]] == [180, 60]
    assert r["options"][0]["parts"] == {"pump": 1}
    changed = r["what_changed"]
    assert {s["code"] for s in changed["signals"]} == {"V", "T", "P"}
    assert next(s for s in changed["signals"] if s["code"] == "T")["value"] == 55
    assert changed["change_began_at"] == iso(AT - 3 * HOUR)
    assert changed["method"] == "formula"
    assert scalar(env[1], "SELECT count(*) FROM pm_recommendation_evidence") == 15
    db.write(env[1], lambda c: pipeline.reassess(c, m["asset_id"], AT))
    assert get(planner, ALERTS + "/" + alert["id"] + "/recommendations")["total"] == 1


def test_pm_f04_a2_decision_snapshot_and_version_comparison(env, pump):
    path = env[1]
    m, planner, a = pump
    r = a["recommendations"][0]
    url = PM + "/recommendations/" + r["id"] + "/decisions"
    payload = {"owner_user_id": staff(path, PLANNER), "action_option_id": r["options"][-1]["id"]}
    problem(issue(planner, "POST", url, payload), 422, "REASON_REQUIRED")
    problem(issue(signed(env, REVIEWER), "POST", url, payload), 403, "PERMISSION_DENIED")
    first = decide(planner, path, r, override=True, key="approve")
    assert decide(planner, path, r, override=True, key="approve") == first
    problem(issue(planner, "POST", url, payload, key="approve"), 409, "IDEMPOTENCY_MISMATCH")
    job = get(planner, JOBS + "/" + first["job_id"])
    assert job["duration_min"] == 60 and job["action_name"] == "Inspection"
    assert job["decision"]["snapshot"]["recommendation"] == r
    assert scalar(path, "SELECT count(*) FROM pm_job_part") == 0
    assert scalar(path, "SELECT crew_min FROM pm_job_skill") == 60
    driver(path, m, [0.7], at=AT + HOUR)
    stale = issue(planner, "POST", url, payload)
    problem(stale, 409, "RECOMMENDATION_SUPERSEDED")
    assert stale.json()["errors"] and stale.json()["current_version"] == 2
    rows = get(planner, ALERTS + "/" + a["id"] + "/recommendations")["items"]
    assert rows[1]["decision_id"] == first["decision_id"] and rows[0]["decision_id"] is None
    assert not rows[0]["provisional"] and rows[0]["what_changed"]["conflicts"]
    assert len(rows[0]["options"]) == 1
    assert scalar(path, "SELECT count(*) FROM pm_job") == 1


def test_pm_f05_a1_margin_and_ownership_ranking(env, monkeypatch):
    path = env[1]
    first = setup(env, monkeypatch)
    other = dict(
        first,
        asset_id=stable("asset", "LV-01"),
        component_id=stable("component", "LV-01:L01"),
        signals=[
            {**s, "component_signal_id": stable("channel", "LV-01:L01", s["code"])}
            for s in first["signals"]
        ],
    )
    from aimi.pm import capacity

    monkeypatch.setattr(
        capacity, "impact", lambda c, aid, at: (3 if aid == first["asset_id"] else 1, {})
    )
    db.write(path, lambda c: c.exec_driver_sql("UPDATE pm_asset SET operational_importance=2"))
    for comp in (other, first):
        driver(path, comp, [1.5, 2.3, 2.3, 2.3, 2.3])
    planner = signed(env, PLANNER)
    ranked = get(planner, ALERTS)
    assert [(r["urgency_score"], r["urgency"]) for r in ranked["items"]] == [
        (14, "high"),
        (10, "medium"),
    ]
    assert ranked["items"][0]["urgency_reasons"]["A"] == 3
    page = get(planner, ALERTS + "?limit=1")
    assert get(planner, ALERTS + "?cursor=" + page["next_cursor"])["items"] == ranked["items"][1:]
    a = ranked["items"][0]
    body = {
        "owner_user_id": staff(path, PLANNER),
        "review_date": "2026-05-31",
        "state": "acknowledged",
    }
    command = ALERTS + "/" + a["id"]
    reply = send(planner, "PATCH", command, body, a["version"], key="edit")
    assert reply == send(planner, "PATCH", command, body, a["version"], key="edit")
    problem(issue(planner, "PATCH", command, {}, a["version"], "edit"), 409, "IDEMPOTENCY_MISMATCH")
    owned = get(planner, ALERTS + "?urgency=high&owner=me&state=acknowledged")["items"]
    assert len(owned) == 1 and owned[0]["owner_name"] and owned[0]["review_date"] == "2026-05-31"
    assert "review_passed" in owned[0]["flags"]


def test_pm_f05_a2_planned_deterioration_closure_recurrence(env, pump):
    path = env[1]
    m, planner, a = pump
    url = ALERTS + "/" + a["id"]
    body = {"state": "acknowledged"}
    initial = send(planner, "PATCH", url, body, a["version"])
    problem(issue(planner, "PATCH", url, body, initial["version"]), 422, "INVALID_TRANSITION")
    db.write(path, lambda c: alerts.booking(c, a["id"], history.system(), AT))
    driver(path, m, [7], at=AT + HOUR)
    work = get(planner, ALERTS)
    assert work["total"] == 1
    planned = work["items"][0]
    assert (
        planned["state"] == "planned"
        and planned["id"] == a["id"]
        and planned["urgency"] == "urgent"
    )
    assert "level_rose" in planned["flags"]
    assert planned["first_identified_at"] == a["first_identified_at"]
    for bad in (
        {"reason": "duplicate"},
        {"reason": "duplicate", "duplicate_of_id": a["id"]},
        {"reason": "other"},
    ):
        assert issue(planner, "POST", url + "/close", bad, planned["version"]).status_code == 422
    body = {"reason": "expected_behaviour"}
    closed = send(planner, "POST", url + "/close", body, planned["version"], key="closed")
    assert closed == send(planner, "POST", url + "/close", body, planned["version"], key="closed")
    assert get(planner, ALERTS)["total"] == 0
    assert scalar(path, "SELECT status FROM pm_anomaly") == "resolved"
    db.write(path, lambda c: pipeline.reassess(c, m["asset_id"], AT + HOUR))
    assert get(planner, ALERTS)["total"] == 0
    driver(path, m, [7], at=AT + 2 * HOUR)
    assert get(planner, ALERTS)["items"][0]["previous_alert_id"] == a["id"]


def test_rank_boundaries_and_missing_inspection():
    now = date(2026, 6, 1)

    def rank(
        day=None,
        *,
        breach=False,
        gap=False,
        importance=4,
        severity="critical",
        effect=0,
        overdue=None,
    ):
        return alerts.rank(
            now, day, overdue, breach, severity, effect, importance, gap, settings.DEFAULT
        )

    assert rank()[:2] == (13, "high")
    assert rank(breach=True)[:2] == (16, "urgent")
    assert rank("2026-07-02", importance=1)[:2] == (4, "low")
    assert rank("2026-07-02", overdue="2026-05-31", importance=1)[:2] == (13, "urgent")
    assert rank("2026-07-02", gap=True)[2]["T"] == 3
    assert rank("2026-07-01")[2]["T"] == 2
    assert rank("2026-06-08")[2]["T"] == 3


def test_scopes_race_and_atomic_rollback(env, pump):
    path = env[1]
    _, planner, a = pump
    anonymous = TestClient(env[0])
    admin = signed(env, ADMIN)
    read = signed(env, REVIEWER)
    url = ALERTS + "/" + a["id"]
    for resource in (ALERTS, url, url + "/recommendations"):
        problem(anonymous.get(resource), 401, "SESSION_EXPIRED")
        problem(admin.get(resource), 403, "PERMISSION_DENIED")
    problem(planner.get(ALERTS + "/absent"), 404, "NOT_FOUND")
    problem(planner.get(ALERTS + "?cursor=wrong"), 422, "VALIDATION_FAILED")
    problem(
        issue(planner, "PATCH", url, {"owner_user_id": staff(path, ADMIN)}, a["version"]),
        422,
        "VALIDATION_FAILED",
    )
    r = a["recommendations"][0]
    approve = PM + "/recommendations/" + r["id"] + "/decisions"
    payload = {"owner_user_id": staff(path, PLANNER), "action_option_id": r["action_option_id"]}
    for method, endpoint, body in [
        ("PATCH", url, {"state": "acknowledged"}),
        ("POST", url + "/close", {"reason": "expected_behaviour"}),
        ("POST", approve, payload),
    ]:
        problem(issue(anonymous, method, endpoint, body), 401, "SESSION_EXPIRED")
        problem(issue(read, method, endpoint, body), 403, "PERMISSION_DENIED")
    db.write(
        path,
        lambda c: c.exec_driver_sql("""CREATE TRIGGER fail_job BEFORE INSERT ON pm_job
        BEGIN SELECT RAISE(ABORT,'blocked insert'); END"""),
    )
    problem(issue(planner, "POST", approve, payload), 500, "INTERNAL_ERROR")
    assert scalar(path, "SELECT count(*) FROM pm_action_decision") == 0
    db.write(path, lambda c: c.exec_driver_sql("DROP TRIGGER fail_job"))

    def run(i):
        return issue(planner, "POST", approve, payload).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(run, range(2))) == [201, 422]
    assert scalar(path, "SELECT count(*) FROM pm_action_decision") == 1
    assert scalar(path, "SELECT count(*) FROM core_audit_event WHERE action='action.approve'") == 1


@pytest.mark.parametrize("first", ["formula", "model"])
def test_confirmation_orders_and_replay(env, monkeypatch, first):
    """Controlled detector output exercises serving decisions without activating a model."""
    m = setup(env, monkeypatch)
    path = env[1]
    driver(path, m, [1.5] * 5)

    def deliver(c):
        p = next(
            p
            for p in pipeline.prepare(c, [AT], asset_ids=[m["asset_id"]]).frames[0][1]
            if p["component_id"] == m["component_id"]
        )
        cid = p["component_id"]
        result = c.exec_driver_sql(
            "SELECT id FROM pm_model_result WHERE component_id=? ORDER BY rowid DESC", (cid,)
        ).scalar()
        key = c.exec_driver_sql(
            "SELECT id FROM pm_forecast WHERE component_id=? ORDER BY version_no DESC", (cid,)
        ).scalar()
        ch = p["channels"][0]
        formula_at = AT + (1 if first == "formula" else 17) * HOUR
        warning = {
            "issue_group": "primary_drift",
            "severity": "watch",
            "signal_ids": [ch["signal_id"]],
            "observed_at": formula_at,
            "change_began_at": formula_at - HOUR,
            "deviation": 0.2,
            "operating_condition_id": ch["operating_condition_id"],
        }

        def publish(at, statistical, warnings):
            p.update(statistical=statistical, cutoff=at, observed_at=at)
            d = {"warnings": warnings, "model_result_id": result}
            anomalies.publish(c, p, d, set())
            alerts.publish(c, p, d, key, False)

        state = {}
        for i in range(3):
            at = AT + i * 8 * HOUR
            params = {
                "boundary": 8 * (i + 1),
                "at": at,
                "scores": {"primary_drift": 0.97, "normal": 0.02, "alternate_drift": 0.01},
                "novelty": 0.1,
                "known_cutoff": 0.7,
                "novelty_cutoff": 0.8,
                "joint": False,
                "persistent": first == "formula" and i > 0,
                "agreement": True,
            }
            state = hybrid.advance(state, **params)
            assert hybrid.advance(state, **params) is state
            p["observed_at"] = at
            warnings = runtime._warning(p, state)
            if i < 2:
                assert not warnings
                if first == "formula" and i == 0:
                    publish(formula_at, [warning], [])
                assert c.exec_driver_sql("SELECT count(*) FROM pm_alert").scalar() == int(
                    first == "formula"
                )
                continue
            assert warnings[0]["change_began_at"] == AT
            assert warnings[0]["confirmed_at"] == at
            publish(at, [], warnings)
            assert c.exec_driver_sql("SELECT count(*) FROM pm_alert").scalar() == 1
            if first == "model":
                publish(formula_at, [warning], [])
                publish(formula_at, [warning], [])
            else:
                publish(at, [], warnings)

    db.write(path, deliver)
    assert scalar(path, "SELECT count(*) FROM pm_alert") == 1
    assert scalar(path, "SELECT count(*) FROM pm_alert_history") == 2
    assert scalar(path, "SELECT method FROM pm_anomaly") == first
    assert (
        scalar(path, "SELECT first_identified_at FROM pm_alert")
        == AT + (1 if first == "formula" else 16) * HOUR
    )
    assert scalar(path, "SELECT count(*) FROM demo_event WHERE kind='alert.confirmed'") == 1


@pytest.mark.parametrize("unknown_first", [True, False])
def test_refinement_collision_keeps_first_origin_and_both_approvals(
    env, monkeypatch, unknown_first
):
    m = setup(env, monkeypatch)
    path = env[1]
    driver(path, m, [1.5] * 5)
    planner = signed(env, PLANNER)

    def boundary(c, slot, group, driver_index):
        cid = m["component_id"]
        p = next(
            p
            for p in pipeline.prepare(c, [AT], asset_ids=[m["asset_id"]]).frames[0][1]
            if p["component_id"] == cid
        )
        ch = p["channels"][driver_index]
        result = c.exec_driver_sql(
            "SELECT id FROM pm_model_result WHERE component_id=? ORDER BY rowid DESC", (cid,)
        ).scalar()
        forecast = c.exec_driver_sql(
            "SELECT id FROM pm_forecast WHERE component_id=? ORDER BY version_no DESC", (cid,)
        ).scalar()
        tick_at = AT + slot * HOUR
        c.exec_driver_sql("UPDATE core_feed SET batch_to_at=?", (tick_at,))
        event = {
            "issue_group": group,
            "signal_ids": [ch["signal_id"]],
            "observed_at": tick_at,
            "change_began_at": AT,
            "deviation": 0.2,
            "severity": "watch",
            "operating_condition_id": ch["operating_condition_id"],
        }
        p.update(cutoff=tick_at, statistical=[] if group == "unclassified" else [event])
        d = {
            "model_result_id": result,
            "warnings": [dict(event, method="model")] if group == "unclassified" else [],
        }
        anomalies.publish(c, p, d, set())
        alerts.publish(c, p, d, forecast, False)

    ordered = [("unclassified", 0), ("primary_drift", 2)]
    if not unknown_first:
        ordered.reverse()
    ids = []
    for slot, (group, index) in enumerate(ordered):
        db.write(path, lambda c, i=slot, g=group, j=index: boundary(c, i, g, j))
        row = next(r for r in get(planner, ALERTS)["items"] if r["issue_group"] == group)
        ids.append(row["id"])
        r = get(planner, ALERTS + "/" + row["id"])["recommendations"][0]
        assert not r["provisional"] and r["options"][0]["name"] == "Inspection"
        decide(planner, path, r)
    assert get(planner, ALERTS)["total"] == 2

    def prior_duplicate(c):
        c.exec_driver_sql(
            """INSERT INTO pm_alert(id,asset_id,component_id,anomaly_id,state,urgency,
                urgency_score,urgency_reasons_json,first_identified_at,visible_at,closed_at,
                closure_reason,duplicate_of_id)
               SELECT 'older-duplicate',asset_id,component_id,anomaly_id,'closed',urgency,
                urgency_score,urgency_reasons_json,first_identified_at,visible_at,visible_at,
                'duplicate',id FROM pm_alert WHERE id=?""",
            (ids[1],),
        )
        c.exec_driver_sql(
            "UPDATE pm_alert SET first_overdue_act_by_date='2026-05-30' WHERE id=?", (ids[1],)
        )

    db.write(path, prior_duplicate)
    db.write(path, lambda c: boundary(c, 2, "primary_drift", 0))
    assert get(planner, ALERTS)["total"] == 1
    first = get(planner, ALERTS + "/" + ids[0])
    other = get(planner, ALERTS + "/" + ids[1])
    assert first["state"] == "open" and first["first_identified_at"] == iso(AT)
    assert first["method"] == ("model" if unknown_first else "formula")
    assert first["urgency_reasons"]["methods"] == ["formula", "model"]
    assert first["issue_group"] == "primary_drift"
    assert other["closure_reason"] == "duplicate" and other["duplicate_of_id"] == ids[0]
    assert first["first_overdue_act_by_date"] == "2026-05-30"
    relinked = get(planner, ALERTS + "/older-duplicate")
    assert relinked["duplicate_of_id"] == ids[0]
    assert relinked["history"][0]["change"] == "duplicate_relinked"
    assert first["jobs"] and other["jobs"] and first["history"] and other["history"]
    assert scalar(path, "SELECT count(*) FROM pm_action_decision") == 2
    assert scalar(path, "SELECT count(*) FROM pm_anomaly WHERE status<>'resolved'") == 1
    problem(
        issue(
            planner,
            "POST",
            ALERTS + "/" + ids[0] + "/close",
            {"reason": "duplicate", "duplicate_of_id": ids[1]},
            first["version"],
        ),
        422,
        "INVALID_TRANSITION",
    )


def test_stale_critical_asset_prompt_and_prior_obligation_survives_revision(env, pump):
    m, planner, alert = pump
    path = env[1]

    def stale(c):
        c.exec_driver_sql(
            "UPDATE pm_asset SET operational_importance=4 WHERE id=?", (m["asset_id"],)
        )
        c.exec_driver_sql("UPDATE pm_alert SET act_by_date='2026-05-31' WHERE id=?", (alert["id"],))
        c.exec_driver_sql("UPDATE core_feed SET batch_to_at=?", (AT + 4 * HOUR,))
        pipeline.reassess(c, m["asset_id"], AT + 4 * HOUR)

    db.write(path, stale)
    item = get(planner, ALERTS + "/" + alert["id"])
    assert item["next_action"] == "Prompt inspection" and item["urgency"] == "urgent"
    assert item["first_overdue_act_by_date"] == "2026-05-31"
    assert item["urgency_reasons"]["age_hours"] == 4
    assert "act_by_passed" in item["flags"]
    assert item["recommendations"][0]["evidence_gaps"]
