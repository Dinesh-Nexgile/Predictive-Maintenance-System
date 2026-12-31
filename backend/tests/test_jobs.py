"""P7 work, service feedback and typed post-service evidence over production routes."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
import test_alerts as cases
from aimi.core import db, history
from aimi.core.clock import iso, now_ms
from aimi.feed.simulation import HOUR, service_timeline
from aimi.pm import (
    alerts,
    fixtures,
    ledger,
    pipeline,
    playback_repair,
    quick_assessment,
    runs,
    verification,
)
from fastapi.testclient import TestClient
from test_alerts import ALERTS, AT, JOBS, PM, TECH, decide, driver, get, send, setup, staff, tick
from test_identity import ADMIN, PLANNER, REVIEWER, issue, problem, scalar, signed

env, seeded, pump = cases.env, cases.seeded, cases.pump
END = AT + 3 * HOUR
CHECK = {
    "profile": "general",
    "observed_at": iso(END),
    "reference": "bearing inspection",
    "result": "passed",
}
DONE = {
    "finding": "suspected_confirmed",
    "work_performed": "Pump serviced",
    "action_kind": "corrective",
    "downtime_start_at": iso(AT),
    "downtime_end_at": iso(END),
    "check_evidence": CHECK,
}


def start(env, pump, *, override=False, advance=True):
    _m, planner, a = pump
    path = env[1]
    decision = decide(planner, path, a["recommendations"][0], override=override)
    url = JOBS + "/" + decision["job_id"]
    tech = signed(env, TECH)
    db.write(path, lambda c: alerts.booking(c, a["id"], history.system(), AT))
    job = get(planner, url)
    assert job["status"] == "planned" and job["alert"]["state"] == "planned"
    assert get(tech, JOBS + "?assigned=me")["total"] == 0
    problem(issue(tech, "POST", url + "/start", {}, job["version"]), 403, "NOT_ASSIGNED")
    job = send(planner, "PATCH", url, {"technician_user_id": staff(path, TECH)}, job["version"])
    assert get(tech, JOBS + "?assigned=me&status=planned")["items"][0]["id"] == job["id"]
    body = {"started_at": iso(AT)}
    started = send(tech, "POST", url + "/start", body, job["version"], key="once")
    assert started == send(tech, "POST", url + "/start", body, job["version"], key="once")
    assert started["status"] == "in_progress" and started["started_at"] == iso(AT)
    problem(
        issue(tech, "POST", url + "/start", body, started["version"]), 422, "INVALID_TRANSITION"
    )
    if advance:
        tick(path, END)
    return url, tech, started


def test_pm_f07_a1_assignment_effective_interval_replay_and_costs(env, pump):
    path = env[1]
    m, planner, a = pump
    url, tech, job = start(env, pump)
    tick(path, END + HOUR)
    v = job["version"]
    for bad in (
        {"finding": "wrong"},
        {"downtime_end_at": iso(AT)},
        {"downtime_end_at": iso(END + 2 * HOUR)},
        {"downtime_start_at": iso(AT + 1)},
        {"outcome": "resolved"},
        {"work_performed": " "},
        {"costs": [{"currency": "USD", "kind": "labour"}]},
        {
            "check_evidence": {
                "profile": "M04",
                "observed_at": iso(END),
                "unit": "index",
                "sample_id": "x",
                "measured_Q": 2,
                "disposition": "accepted",
            }
        },
    ):
        problem(
            issue(tech, "POST", url + "/complete", {**DONE, **bad}, v), 422, "VALIDATION_FAILED"
        )
    problem(
        issue(
            tech, "POST", url + "/complete", {k: v for k, v in DONE.items() if k != "finding"}, v
        ),
        422,
        "VALIDATION_FAILED",
    )
    body = dict(
        DONE,
        costs=[
            {"kind": "parts", "currency": "INR", "amount_minor": 2300},
            {"kind": "labour", "labour_min": 180, "currency": "INR"},
        ],
    )
    reply = send(tech, "POST", url + "/complete", body, v, key="finish")
    assert reply == send(tech, "POST", url + "/complete", body, v, key="finish")
    problem(
        issue(tech, "POST", url + "/complete", DONE, v, key="finish"), 409, "IDEMPOTENCY_MISMATCH"
    )
    assert reply["status"] == "completed" and reply["outcome"] == "awaiting_evidence"
    assert reply["alert"]["id"] == a["id"]
    assert reply["decision"]["snapshot"]["alert"]["id"] == a["id"]
    date = iso(AT)[:10]
    projection = get(planner, PM + f"/readiness/projection?from={date}&to={date}")
    group = next(
        g for g in projection["items"] if any(r["id"] == m["asset_id"] for r in g["assets"])
    )
    parent = next(r for r in group["assets"] if r["id"] == m["asset_id"])
    assert parent["observed_downtime_min"] == 180
    assert group["days"][0]["outages"].count(parent["id"]) == 1
    line = reply["completions"][0]
    assert line["finding"] == DONE["finding"] and line["recorded_at"] == iso(END + HOUR)
    assert line["downtime_end_at"] == iso(END) and line["downtime_start_at"] == iso(AT)
    assert reply["costs"][0]["amount_minor"] == 2300 and reply["costs"][1]["amount_minor"] is None
    assert scalar(path, "SELECT count(*) FROM pm_job_completion") == 1
    assert (
        scalar(path, "SELECT trend_start_at FROM pm_component WHERE id=?", m["component_id"]) == END
    )
    assert scalar(path, "SELECT count(*) FROM pm_component WHERE trend_start_at=?", END) == 1
    with db.connect(path) as c:
        events = ledger.work_events(c, END + 2 * HOUR)
        manifest = fixtures.load_manifest(c)
        ledger._pending_feedback(c, manifest, events, END + HOUR, END + 2 * HOUR)
        _, epochs, statuses = service_timeline(manifest, events, END + HOUR, END + 2 * HOUR)
        assert epochs == {m["component_id"]: [END]}
        assert [item["observed_at"] for item in statuses] == [AT, END]
    problem(issue(planner, "POST", url + "/complete", body, v), 403, "PERMISSION_DENIED")


@pytest.mark.parametrize("advance", [False, True])
def test_completion_uses_demo_clock_when_finish_time_is_omitted(env, pump, advance):
    url, tech, job = start(env, pump, advance=advance)
    body = {key: value for key, value in DONE.items() if key not in {"downtime_end_at", "check_evidence"}}
    finished = send(tech, "POST", url + "/complete", body, job["version"], key="clock-finish")
    assert finished == send(tech, "POST", url + "/complete", body, job["version"], key="clock-finish")
    assert finished["status"] == "completed" and finished["outcome"] == "awaiting_evidence"
    record = finished["completions"][0]
    end = iso(END if advance else AT)
    assert record["downtime_start_at"] == iso(AT)
    assert record["downtime_end_at"] == finished["completed_at"] == end
    correction = dict(body, downtime_end_at=end, supersedes_id=record["id"], correction_reason="Add note")
    updated = send(tech, "POST", url + "/completion-corrections", correction, finished["version"])
    assert updated["completions"][0]["downtime_end_at"] == end


@pytest.mark.parametrize("healthy", [True, False])
def test_playback_lists_completed_jobs_and_requires_verification_before_closure(env, pump, healthy):
    path = env[1]
    component, planner, job_alert = pump
    with db.connect(path) as c:
        other = next(m for m in fixtures.load_manifest(c)["components"]
                     if m["code"] == component["code"] and m["asset_id"] != component["asset_id"])
    driver(path, other, [1.5, 2.3, 2.3, 2.3, 2.3])
    main_alert = next(item for item in get(planner, ALERTS)["items"] if item["asset_id"] == other["asset_id"])
    url, tech, started = start(env, pump)
    job = send(tech, "POST", url + "/complete", DONE, started["version"])
    completion_url = PM + "/feed/alert-completion"
    alert_url = ALERTS + "/" + job_alert["id"]
    close_url = alert_url + "/confirm-repair"
    closure = {"job_id": job["id"], "completion_id": job["completions"][0]["id"]}
    pending = get(planner, completion_url)
    assert pending["completed"][0]["status"] == "awaiting_verification"
    assert not pending["closed"]
    review = get(planner, alert_url)["repair_review"]
    assert review["status"] == "awaiting_verification" and review["completion_id"] == closure["completion_id"]
    problem(issue(planner, "POST", close_url, closure, job["alert"]["version"]), 422, "INVALID_TRANSITION")

    def set_assessment(c):
        cp = runs.checkpoint(runs.current(c))
        cp["quick_assessment"] = {
            "domain": "land", "manual_repair": True, "finished_at": END, "started_at": AT,
            "status": "complete", "signal": "Vibration", "group_id": main_alert["asset_group_id"],
            "component_id": main_alert["component_id"], "asset_id": main_alert["asset_id"],
            "tag": main_alert["tag"], "component": main_alert["component_name"], "alert_id": main_alert["id"],
        }
        playback_repair._save(c, cp)

    db.write(path, set_assessment)
    feed = get(planner, PM + "/feed")
    assert feed["quick_assessment"]["repair"]["phase"] == "planning"
    record = feed["quick_assessment"]["dataset_repairs"][0]
    assert record["job_id"] == job["id"] and record["phase"] == "review" and record["notes"] == DONE["work_performed"]
    response = send(planner, "POST", PM + "/feed/quick-assessment/repair", {
        "run_id": feed["run_id"], "expected_version": feed["version"], "action": "verify", "job_id": job["id"],
    })
    assert response["quick_assessment"]["dataset_repairs"][0]["phase"] == "verifying"
    assert get(planner, ALERTS + "/" + job_alert["id"])["state"] != "closed"
    n = 5 if healthy else 1
    for i in range(1, n + 1):
        driver(path, component, [1.5 if healthy else 2.4], at=END + i * HOUR, epoch=2)

    worker = history.Actor(staff(path, "ingest_service"), ("INGEST_SERVICE",), now_ms(), "repair-test", None)

    def advance_repair(c):
        cp = runs.checkpoint(runs.current(c))
        assert quick_assessment.selected_assets(cp) == [component["asset_id"]]
        assert playback_repair.advance(c, cp["quick_assessment"], END + n * HOUR, worker)
        playback_repair._save(c, cp)

    db.write(path, advance_repair)
    summary = get(planner, PM + "/feed")["quick_assessment"]
    assert summary["repair"]["phase"] == "planning"
    assert summary["dataset_repairs"][0]["phase"] == ("verified" if healthy else "follow_up")
    completion = get(planner, completion_url)
    assert completion["completed"][0]["status"] == ("ready_to_close" if healthy else "follow_up")
    assert not completion["closed"]
    alert = get(planner, alert_url)
    assert alert["state"] != "closed"
    assert alert["repair_review"]["status"] == ("ready_to_close" if healthy else "follow_up")
    active_row = next(item for item in get(planner, ALERTS)["items"] if item["id"] == job_alert["id"])
    assert active_row["repair_status"] == alert["repair_review"]["status"]
    if healthy:
        wrong_record = dict(closure, completion_id="superseded")
        problem(issue(planner, "POST", close_url, wrong_record, alert["version"]), 422, "INVALID_TRANSITION")
        result = send(planner, "POST", close_url, closure, alert["version"])
        assert result["state"] == "closed" and result["closure_reason"] == "confirmed_resolution"
        closed_list = get(planner, completion_url)
        assert not closed_list["completed"]
        assert [row["alert_id"] for row in closed_list["closed"]] == [job_alert["id"]]
    else:
        problem(issue(planner, "POST", close_url, closure, alert["version"]), 422, "INVALID_TRANSITION")
    active = {item["id"] for item in get(planner, ALERTS)["items"]}
    assert main_alert["id"] in active
    assert (job_alert["id"] not in active) == healthy


def test_pm_f07_a2_inspection_keeps_epoch_and_routes_first_abnormal_sample_to_follow_up(env, pump):
    path = env[1]
    m, planner, a = pump
    url, tech, job = start(env, pump)
    initial = scalar(path, "SELECT trend_start_at FROM pm_component WHERE id=?", m["component_id"])
    body = dict(DONE, action_kind="inspection", work_performed="Inspected only")
    reply = send(tech, "POST", url + "/complete", body, job["version"])
    assert reply["outcome"] == "awaiting_evidence"
    assert (
        scalar(path, "SELECT trend_start_at FROM pm_component WHERE id=?", m["component_id"])
        == initial
    )
    with db.connect(path) as c:
        assert ledger.work_events(c, END + 1)[-1]["kind"] == "inspection"
    driver(path, m, [2.4], at=END + HOUR)
    result = get(planner, url)
    assert result["outcome"] == "follow_up_required"
    assert result["alert"]["state"] == "acknowledged"
    assert result["outcomes"][0]["basis"]["healthy_samples"] == 0
    current = get(planner, ALERTS + "/" + a["id"])
    assert decide(planner, path, current["recommendations"][0])["job_id"] != job["id"]
    assert scalar(path, "SELECT count(*) FROM pm_job WHERE alert_id=?", a["id"]) == 2


@pytest.mark.parametrize("missing", [True, False])
def test_distinct_post_service_evidence_and_immutable_check_correction(env, pump, missing):
    path = env[1]
    m, planner, _a = pump
    url, tech, job = start(env, pump)
    reply = send(
        tech,
        "POST",
        url + "/complete",
        dict(DONE, check_evidence=None if missing else CHECK),
        job["version"],
    )
    first = reply["completions"][0]
    for i in range(1, 6):
        driver(path, m, [1.5], at=END + i * HOUR, epoch=2)
        latest = get(planner, url)
        assert latest["outcome"] == ("awaiting_evidence" if missing or i < 5 else "resolved")
        assert latest["outcomes"][0]["basis"]["healthy_samples"] == i
    latest = get(planner, url)
    assert latest["outcomes"][0]["basis"]["check_outcome_id"] == latest["outcomes"][-1]["id"]
    assert len(latest["outcomes"][0]["basis"]["before"]) == 3
    if missing:
        body = dict(DONE, supersedes_id=first["id"], correction_reason="Check arrived later")

        def correct(i):
            return issue(
                tech,
                "POST",
                url + "/completion-corrections",
                body,
                latest["version"],
                "edit-" + str(i),
            )

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(correct, [0, 1]))
        assert sorted(r.status_code for r in results) == [200, 409]
        assert scalar(path, "SELECT count(*) FROM pm_job_completion") == 2
        db.write(path, lambda c: pipeline.reassess(c, m["asset_id"], END + 5 * HOUR))
        latest = get(planner, url)
        assert latest["outcome"] == "resolved"
        assert latest["completions"][1] == first
        assert latest["completions"][0]["supersedes_id"] == first["id"]
        assert latest["completions"][0]["check_evidence"] == CHECK
        problem(
            issue(tech, "POST", url + "/completion-corrections", body, latest["version"]),
            409,
            "VERSION_CONFLICT",
        )
    assert latest["alert"]["state"] == "planned"
    body = {"status": "follow_up_required", "reason": "Inspect adjacent coupling"}
    decision = send(
        planner, "POST", url + "/outcome-overrides", body, latest["version"], key="override"
    )
    assert decision == send(
        planner, "POST", url + "/outcome-overrides", body, latest["version"], key="override"
    )
    assert decision["alert"]["state"] == "acknowledged"
    assert decision["outcomes"][1]["status"] == "resolved"
    assert decision["outcomes"][0]["override_reason"] == body["reason"]


def test_verification_matches_load_and_excludes_backfilled_observations(monkeypatch):
    low = {"code": "V", "operating_condition_id": "low"}
    high = {"code": "V", "operating_condition_id": "high"}
    original = {"before": [low]}
    job = SimpleNamespace(component_id="pump", started_at=AT, completion_recorded_at=END)
    after = [{"signals": [high]}, {"signals": [low]}, {"signals": [high]}]

    def lookup(c, cid, start, at, condition):
        assert (cid, start, at, condition) == ("pump", AT, END, "high")
        return [high]

    monkeypatch.setattr(verification, "_before", lookup)
    assert verification._matched_before(None, job, original, after) == ([high, low], True)
    monkeypatch.setattr(verification, "_before", lambda *args: [])
    assert verification._matched_before(None, job, original, after) == ([low], False)
    assert original["before"] == [low]


def test_active_model_warning_holds_resolution(env, pump):
    path = env[1]
    m, planner, _ = pump
    url, tech, job = start(env, pump)
    send(tech, "POST", url + "/complete", DONE, job["version"])
    for i in range(1, 5):
        driver(path, m, [1.5], at=END + i * HOUR, epoch=2)

    def check(c):
        p = next(
            p
            for p in pipeline.prepare(c, [END + 4 * HOUR], asset_ids=[m["asset_id"]]).frames[0][1]
            if p["component_id"] == m["component_id"]
        )
        p["cutoff"] = p["observed_at"] = END + 5 * HOUR
        for channel in p["channels"]:
            last = channel["samples"][-1]
            channel["samples"].append(
                dict(
                    last,
                    id=last["id"] + 1000,
                    observed_at=p["observed_at"],
                    received_at=p["cutoff"],
                )
            )
        decision = {"model_result_id": None, "warnings": [{"issue_group": "primary_drift"}]}
        verification.publish(c, p, decision, None, False)

    db.write(path, check)
    result = get(planner, url)
    assert result["outcome"] == "awaiting_evidence"
    assert result["outcomes"][0]["basis"]["active_warning"]
    assert result["outcomes"][0]["basis"]["healthy_samples"] == 5


@pytest.mark.parametrize("fixture,code", [("air", "A04"), ("marine", "N05")])
def test_subsystem_work_requires_a_matching_available_self_test(env, monkeypatch, fixture, code):
    path = env[1]
    m = setup(env, monkeypatch, fixture, code, None)
    signal = m["signals"][0]
    width = signal["high"] - signal["low"]
    driver(path, m, [signal["high"] + width / 2] * 5)
    planner = signed(env, PLANNER)
    a = get(planner, ALERTS)["items"][0]
    url, tech, job = start(env, (m, planner, get(planner, ALERTS + "/" + a["id"])))
    route = PM + "/components/" + m["component_id"] + "/subsystem-status"
    event = send(
        planner,
        "POST",
        route,
        {
            "observed_at": iso(END),
            "check_id": "ST-2",
            "status": "available",
            "reason": "Service self-test passed",
        },
        status=201,
    )
    check = {
        "profile": code,
        "observed_at": iso(END),
        "subsystem_event_id": event["event_id"],
        "self_test_reference": event["check_id"],
    }
    for invalid in ({"self_test_reference": "ST-3"}, {"observed_at": iso(END - 1)}):
        problem(
            issue(
                tech,
                "POST",
                url + "/complete",
                dict(DONE, check_evidence={**check, **invalid}),
                job["version"],
            ),
            422,
            "VALIDATION_FAILED",
        )
    result = send(tech, "POST", url + "/complete", dict(DONE, check_evidence=check), job["version"])
    assert result["outcome"] == "awaiting_evidence"
    driver(path, m, [signal["low"] + width / 4] * 5, at=END + 5 * HOUR, epoch=2)
    assert get(planner, url)["outcome"] == "resolved"


@pytest.mark.parametrize("fixture,code", [("air", "A04"), ("marine", "N05")])
def test_subsystem_cutoffs_supersession_and_expiry_independent_of_parent(
    env, monkeypatch, fixture, code
):
    path = env[1]
    m = setup(env, monkeypatch, fixture, code, None)
    planner = signed(env, PLANNER)
    url = PM + "/components/" + m["component_id"] + "/subsystem-status"
    size = scalar(path, "SELECT count(*) FROM pm_availability_record")

    def check_summary(status):
        page = get(planner, PM + "/readiness?by=group")
        supported = [
            (group, system)
            for group in page["items"]
            for system in group["subsystems"]
            if system["profile"] == code
        ]
        assert len(supported) == 1
        group, system = supported[0]
        assert system["total"] == system[status] == 1
        assert group["total"] == group["available"] == 3
        applicable = [item for item in group["assets"] if item["subsystems"]]
        assert len(applicable) == 1 and applicable[0]["id"] == m["asset_id"]
        assert applicable[0]["subsystems"][0]["status"] == status

    check_summary("unknown")
    initial = get(planner, url)
    assert initial["freshness"] == "missing" and initial["status"] == "unknown"
    body = {
        "observed_at": iso(fixtures.START),
        "check_id": "ST-001",
        "status": "unavailable",
        "reason": "Self-test failed",
    }
    problem(issue(signed(env, TECH), "POST", url, body), 403, "PERMISSION_DENIED")
    problem(issue(planner, "POST", url, dict(body, observed_at=iso(AT))), 422, "VALIDATION_FAILED")
    event = send(planner, "POST", url, body, key="first", status=201)
    assert send(planner, "POST", url, body, key="first", status=201) == event
    problem(
        issue(planner, "POST", url, dict(body, status="unknown"), key="first"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    assert event["status"] == "unavailable" and event["parent_status"] == "known_available"
    check_summary("unavailable")
    tick(path, AT)
    body.update(
        status="available", reason="Corrected self-test record", supersedes_id=event["event_id"]
    )
    corrected = send(planner, "POST", url, body, status=201)
    assert corrected["event_id"] != event["event_id"] and corrected["status"] == "available"
    check_summary("available")
    problem(issue(planner, "POST", url, body), 409, "VERSION_CONFLICT")
    assert get(planner, url + "?as_of=" + iso(AT - 1))["status"] == "unavailable"
    tick(path, fixtures.START + 24 * HOUR + 1)
    expired = get(planner, url)
    check_summary("unknown")
    assert expired["status"] == "unknown" and expired["freshness"] == "stale"
    assert (
        expired["event_id"] == corrected["event_id"] and expired["recorded_status"] == "available"
    )
    assert scalar(path, "SELECT count(*) FROM pm_availability_record") == size


@pytest.mark.parametrize(
    "code,proof,failed",
    [
        (
            "M03",
            {"reference": "R-7", "pre_deviation": 8.0, "post_deviation": 2.0, "inspector": "I-9"},
            {"post_deviation": 10.0},
        ),
        (
            "M04",
            {"sample_id": "Q-4", "measured_Q": 2.0, "disposition": "accepted"},
            {"disposition": "rejected"},
        ),
    ],
)
def test_typed_checks_bound_to_correct_completion(env, monkeypatch, code, proof, failed):
    path = env[1]
    m = setup(env, monkeypatch, "factory", code, None)
    driver(path, m, [3.5] * 5)
    planner = signed(env, PLANNER)
    a = get(planner, ALERTS)["items"][0]
    a = get(planner, ALERTS + "/" + a["id"])
    url, tech, job = start(env, (m, planner, a))
    check = dict(proof, profile=code, unit="index", observed_at=iso(END))
    for invalid in (
        {"unit": "mm"},
        {"observed_at": iso(END + 1)},
        {"wrong_identifier": "unsupported"},
    ):
        problem(
            issue(
                tech,
                "POST",
                url + "/complete",
                dict(DONE, check_evidence=dict(check, **invalid)),
                job["version"],
            ),
            422,
            "VALIDATION_FAILED",
        )
    reply = send(
        tech,
        "POST",
        url + "/complete",
        dict(DONE, check_evidence=dict(check, **failed)),
        job["version"],
    )
    assert reply["outcome"] == "follow_up_required" and reply["alert"]["state"] == "acknowledged"
    correction = dict(
        DONE,
        check_evidence=check,
        supersedes_id=reply["completions"][0]["id"],
        correction_reason="New check",
    )
    latest = send(tech, "POST", url + "/completion-corrections", correction, reply["version"])
    assert latest["outcome"] == "awaiting_evidence"
    assert [r["check_evidence"]["result"] for r in latest["completions"]] == ["passed", "failed"]
    revised = dict(
        correction,
        finding="different_condition",
        finding_detail="Fault isolated to an adjacent sensor",
        supersedes_id=latest["completions"][0]["id"],
        correction_reason="Reviewed the sensor report",
    )
    updated = send(tech, "POST", url + "/completion-corrections", revised, latest["version"])
    events = get(planner, PM + "/history?job=" + job["id"] + "&action=job.corrected")
    newest, older = events["items"]
    assert older["previous"]["command"]["check_evidence"] == {**check, **failed}
    assert older["new"]["command"]["check_evidence"] == check
    assert newest["previous"]["command"] == older["new"]["command"]
    assert newest["previous"]["completion_id"] == revised["supersedes_id"]
    assert newest["new"]["completion_id"] == updated["completions"][0]["id"]
    assert newest["new"]["command"]["finding"] == revised["finding"]


def test_job_commands_authentication_and_hidden_rows(env, pump):
    m, planner, a = pump
    path = env[1]
    jid = decide(planner, path, a["recommendations"][0])["job_id"]
    url = JOBS + "/" + jid
    anonymous = TestClient(env[0])
    admin = signed(env, ADMIN)
    reviewer = signed(env, REVIEWER)
    for endpoint in (JOBS, url):
        problem(anonymous.get(endpoint), 401, "SESSION_EXPIRED")
        problem(admin.get(endpoint), 403, "PERMISSION_DENIED")
    problem(planner.get(JOBS + "/missing"), 404, "NOT_FOUND")
    for endpoint in (
        url,
        url + "/start",
        url + "/complete",
        url + "/completion-corrections",
        url + "/outcome-overrides",
    ):
        method = "PATCH" if endpoint == url else "POST"
        problem(issue(anonymous, method, endpoint, {}), 401, "SESSION_EXPIRED")
        problem(issue(reviewer, method, endpoint, {}), 403, "PERMISSION_DENIED")
    problem(
        issue(planner, "PATCH", url, {"technician_user_id": staff(path, PLANNER)}, 1),
        422,
        "VALIDATION_FAILED",
    )

    def hide(c):
        c.exec_driver_sql("INSERT INTO pm_asset_group VALUES('hidden','HIDDEN','Hidden')")
        c.exec_driver_sql(
            "UPDATE pm_asset SET asset_group_id='hidden' WHERE id=?", (m["asset_id"],)
        )

    db.write(path, hide)
    for endpoint in (url, ALERTS + "/" + a["id"], ALERTS + "/" + a["id"] + "/recommendations"):
        problem(planner.get(endpoint), 404, "NOT_FOUND")
    assert get(planner, JOBS)["total"] == get(planner, ALERTS)["total"] == 0
    problem(
        issue(planner, "PATCH", url, {"owner_user_id": staff(path, PLANNER)}, 1), 404, "NOT_FOUND"
    )
    problem(issue(signed(env, TECH), "POST", url + "/start", {}, 1), 404, "NOT_FOUND")
    problem(
        issue(
            planner, "POST", ALERTS + "/" + a["id"] + "/close", {"reason": "other", "note": "x"}, 1
        ),
        404,
        "NOT_FOUND",
    )
