"""P2 PM-F01 integration, scope, command and projection regressions on physical SQLite."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
import test_identity as accounts
from aimi.core import db
from aimi.core.clock import iso, parse_instant
from aimi.core.errors import Problem
from aimi.pm import condition, ingest, master
from aimi.pm.assessment import WarningEvidence
from aimi.worker.queue import Worker
from fastapi.testclient import TestClient
from test_identity import ADMIN, PLANNER, REVIEWER, issue, problem, scalar, signed

env = accounts.env
seeded = accounts.seeded

NOW = parse_instant("2026-06-01T12:00:00Z")
H = 3600000
PM = "/api/v1/pm"
READ = PM + "/readings"
ASSETS = PM + "/assets"
HISTORY = PM + "/components/c/history"
STATUS = ASSETS + "/a/availability"
MASTER = PM + "/master/"


def setup_equipment(c):
    c.exec_driver_sql(
        """INSERT INTO core_feed(id,scenario_code,scenario_seed,batch_from_at,batch_to_at)
        VALUES(1,'S01',1,?,?)""",
        (NOW - H, NOW),
    )
    c.exec_driver_sql("INSERT INTO pm_site VALUES('s','TEST','Test','UTC')")
    c.exec_driver_sql("INSERT INTO pm_reporting_group VALUES('g','G','Reporting','s',NULL)")
    c.exec_driver_sql("INSERT INTO pm_equipment_type VALUES('t','MOTOR','Motor')")
    c.exec_driver_sql("INSERT INTO pm_component_type VALUES('m','L01','Pump')")
    c.exec_driver_sql(
        "INSERT INTO pm_signal_type VALUES('v','V','Vibration','mm/s'),('p','P','Pressure','kPa')"
    )
    c.exec_driver_sql(
        "INSERT INTO pm_operating_condition VALUES('steady','STEADY','Steady','{\"state\":\"steady\"}',1)"
    )
    c.exec_driver_sql(
        "INSERT INTO pm_expected_profile VALUES('ev','m','v','steady',1,3,1),('ep','m','p','steady',180,220,1)"
    )
    c.exec_driver_sql(
        "INSERT INTO pm_maintenance_threshold VALUES('tv','m','v','steady',7,'above',1,1),('tp','m','p','steady',120,'below',1,1)"
    )
    c.exec_driver_sql("INSERT INTO demo_profile VALUES('d','m',1,'land','{}',?)", ("x" * 64,))
    c.exec_driver_sql("INSERT INTO pm_asset_group VALUES('hidden','HIDDEN','Hidden')")
    for aid, code, cid in [
        ("a", "FLEET-NORTH", "c"),
        ("b", "FLEET-SOUTH", "d"),
        ("h", "HIDDEN", "hidden"),
    ]:
        group = master.resolve(c, "groups", code)
        c.exec_driver_sql(
            """INSERT INTO pm_asset(id,tag,name,asset_group_id,site_id,equipment_type_id,
            reporting_group_id,asset_class,operational_importance)
            VALUES(?,?,?,?,'s','t','g','land',1)""",
            (aid, "M-" + aid, aid, group),
        )
        c.exec_driver_sql(
            "INSERT INTO pm_component(id,name,asset_id,component_type_id) VALUES(?,'Pump',?,'m')",
            (cid, aid),
        )
        c.exec_driver_sql(
            "INSERT INTO pm_component_signal VALUES(?,?,?,'primary',1)",
            [(aid + t, cid, t) for t in ("v", "p")],
        )
    return c.exec_driver_sql("SELECT id FROM core_user WHERE username='pm_planner'").scalar_one()


@pytest.fixture
def fleet(env):
    path = env[1]
    uid = db.write(path, setup_equipment)
    return path, uid


def sample(at=NOW, value=2, sid="av", epoch=1):
    return {
        "component_signal_id": sid,
        "observed_at": iso(at),
        "value": value,
        "unit": "mm/s" if sid.endswith("v") else "kPa",
        "context": {"epoch": epoch, "state": "steady"},
    }


def test_scope_filters_and_point_queries(env, fleet):
    client = signed(env, REVIEWER)
    params = {
        "tag": "m-",
        "site": "TEST",
        "equipment_type": "t",
        "profile": "L01",
        "domain": "land",
        "revision": 1,
        "component": "pump",
        "limit": 1,
    }
    first = client.get(ASSETS, params=params).json()
    assert first["total"] == 2 and first["items"][0]["id"] == "a"
    assert len(first["groups"]) == 2 and len(first["sites"]) == 1
    second = client.get(ASSETS, params={**params, "cursor": first["next_cursor"]}).json()
    assert second["total"] == 2 and second["items"][0]["id"] == "b" and not second["next_cursor"]
    for query, count in [
        ("group=FLEET-SOUTH", 1),
        ("parent=M-a", 1),
        ("domain=air", 0),
        ("profile=unknown", 0),
        ("group=HIDDEN", 0),
        ("revision=2", 0),
        ("method=model", 0),
        ("tag=%25", 0),
    ]:
        assert client.get(ASSETS + "?" + query).json()["total"] == count
    assert client.get(ASSETS + "/a").json() == first["items"][0]
    for route in (
        ASSETS + "/h",
        ASSETS + "/x",
        HISTORY.replace("/c/", "/hidden/"),
        HISTORY.replace("/c/", "/x/"),
    ):
        problem(client.get(route), 404, "NOT_FOUND")
    problem(client.get(ASSETS + "?limit=0"), 422, "VALIDATION_FAILED")
    problem(client.get(HISTORY + "?from=bad"), 422, "VALIDATION_FAILED")
    problem(
        client.get(HISTORY, params={"from": iso(NOW), "to": iso(NOW - H)}), 422, "VALIDATION_FAILED"
    )


def test_auth_before_processing(env, fleet):
    anonymous = TestClient(env[0])
    admin = signed(env, ADMIN)
    reader = signed(env, REVIEWER)
    for route in (ASSETS, ASSETS + "/a", HISTORY, MASTER + "assets"):
        problem(anonymous.get(route), 401, "SESSION_EXPIRED")
        problem(
            (reader if route.startswith(MASTER) else admin).get(route), 403, "PERMISSION_DENIED"
        )
    for verb, url in (
        ("POST", READ),
        ("POST", STATUS),
        ("POST", MASTER + "sites"),
        ("PATCH", MASTER + "sites"),
    ):
        problem(anonymous.request(verb, url, json={}), 401, "SESSION_EXPIRED")
        problem(issue(reader, verb, url, {}), 403, "PERMISSION_DENIED")
    problem(admin.get(MASTER + "observations"), 404, "NOT_FOUND")
    commands = signed(env, PLANNER)
    del commands.headers["X-CSRF-Token"]
    problem(issue(commands, "POST", READ, {}), 403, "CSRF_FAILED")


def test_master_blackbox_reference_validation_replay_and_race(env, fleet):
    client = signed(env, ADMIN)
    for resource in master.RESOURCES:
        result = client.get(MASTER + resource)
        assert result.status_code == 200 and result.json()["fields"], result.text
        assert "observed_at" not in result.text
    path, _ = fleet
    route = MASTER + "groups"
    payload = {"values": {"code": "TEST", "name": "Initial"}}
    first = issue(client, "POST", route, payload, key="one")
    assert first.status_code == 201 and first.headers["etag"] == '"1"', first.text
    assert issue(client, "POST", route, payload, key="one").json() == first.json()
    problem(
        issue(client, "POST", route, {"values": {"name": "other"}}, key="one"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    key = first.json()["id"]

    def attempt(name):
        return issue(client, "PATCH", route, {"id": key, "values": {"name": name}}, version=1)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, ["A", "B"]))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert scalar(path, "SELECT count(*) FROM core_change_event WHERE asset_group_id=?", key) == 2
    assert scalar(path, "SELECT count(*) FROM core_audit_event WHERE object_id=?", key) == 2
    assert next(r for r in results if r.status_code == 200).headers["etag"] == '"2"'
    for resource, bad in [
        ("components", {"asset_id": "x", "component_type_id": "m", "name": "X"}),
        ("sites", {"code": "S", "name": "House", "timezone": "Not/AZone"}),
        ("rules", {"max_age_min": -1}),
        ("conditions", {"match_json": []}),
        ("groups", {"code": "UNKNOWN", "name": "Y", "version": 3}),
    ]:
        problem(issue(client, "POST", MASTER + resource, {"values": bad}), 422, "VALIDATION_FAILED")
    for resource, key in (
        ("sites", "s"),
        ("signals", "av"),
        ("expected_bands", "ep"),
        ("assets", "a"),
    ):
        problem(
            issue(client, "PATCH", MASTER + resource, {"id": key, "values": {"name": "X"}}, 1),
            409,
            "INVALID_TRANSITION",
        )
    problem(
        issue(client, "PATCH", MASTER + "groups", {"id": "x", "values": {"name": "X"}}, 1),
        404,
        "NOT_FOUND",
    )


def test_import_quarantine_future_context_replay_and_availability(env, fleet):
    path, uid = fleet
    client = signed(env, PLANNER)
    raw = sample()
    rows = [
        raw,
        raw,
        sample(NOW + 300000),
        sample(NOW + 300001),
        sample(value=100),
        sample(epoch=2),
        sample(sid="hv"),
        sample(sid="unknown"),
        {**raw, "unit": "wrong"},
        {**raw, "value": "NaN"},
    ]
    result = issue(client, "POST", READ, {"rows": rows}, key="batch")
    assert result.status_code == 200, result.text
    body = result.json()
    assert (body["accepted_count"], body["rejected_count"], body["duplicates"]) == (2, 7, 1)
    assert {p["field"] for p in body["problems"]} == {
        "value",
        "component_signal_id",
        "unit",
        "observed_at",
    }
    assert issue(client, "POST", READ, {"rows": rows}, key="batch").json() == body
    problem(issue(client, "POST", READ, {"rows": [raw]}, key="batch"), 409, "IDEMPOTENCY_MISMATCH")
    assert issue(client, "POST", READ, {"rows": [raw, sample(epoch=2)]}).json()["duplicates"] == 1
    assert scalar(path, "SELECT value FROM pm_observation WHERE observed_at=?", NOW) == 2
    assert (
        scalar(path, "SELECT imported_by FROM core_import_batch WHERE id=?", body["import_id"])
        == uid
    )
    assert scalar(path, "SELECT count(*) FROM core_task") == 1
    service = signed(env, "ingest_service")
    status = {"observed_at": iso(NOW), "status": "known_available"}
    for aid in ("h", "absent"):
        problem(issue(client, "POST", f"{ASSETS}/{aid}/availability", status), 404, "NOT_FOUND")
    assert issue(service, "POST", STATUS, status, key="s").status_code == 200
    assert issue(service, "POST", STATUS, status, key="s").status_code == 200
    problem(
        issue(service, "POST", STATUS, {**status, "status": "unknown"}, key="s"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    assert scalar(path, "SELECT count(*) FROM pm_availability_record") == 1
    assert (
        issue(
            client, "POST", STATUS, {**status, "observed_at": iso(NOW - H), "status": "unknown"}
        ).status_code
        == 200
    )
    worker = Worker(path)
    worker.register("pm.reassess_component", condition.handler())
    assert worker.once()
    assert scalar(path, "SELECT status FROM core_task") == "succeeded"
    assert (
        scalar(path, "SELECT availability FROM pm_asset_state WHERE asset_id='a'")
        == "known_available"
    )
    assert client.get(ASSETS + "/a").json()["condition"] == "unassessed"


def test_csv_strictness_limits_and_nonfinite(env, fleet):
    path, _ = fleet
    client = signed(env, PLANNER)

    def submit(raw, kind="text/csv"):
        return client.post(
            READ, headers={"Content-Type": kind, "Idempotency-Key": str(uuid4())}, content=raw
        )

    header = b"component_signal_id,observed_at,unit,value\r\n"
    row = f"av,{iso(NOW)},mm/s,2\r\n".encode()
    for archive, media in ((b"PK\x03\x04", "text/csv"), (b"zip", "application/zip")):
        problem(submit(archive, media), 415, "FILE_TYPE_REJECTED")
    problem(submit(b" " * (5 * 1024 * 1024 + 1)), 413, "FILE_TOO_LARGE")
    for bad in (b"bad,header\r\n", header + b"wrong,column,count\n", header + row * 5001):
        problem(submit(bad), 422, "VALIDATION_FAILED")
    problem(submit(b'{"rows":[{"value":NaN}]}', "application/json"), 422, "VALIDATION_FAILED")
    assert scalar(path, "SELECT count(*) FROM core_import_batch") == 0
    raw = header + row + row.replace(b",2", b",NaN")
    response = submit(raw)
    assert response.json()["accepted_count"] == 1 and response.json()["rejected_count"] == 1, (
        response.text
    )
    assert scalar(path, "SELECT sha256 FROM core_import_batch") == hashlib.sha256(raw).hexdigest()


def test_pm_f01_a1_history_sparse_dense_peak_events_and_cutoff(env, fleet):
    path, _ = fleet
    client = signed(env, PLANNER)
    start = NOW - 4 * H
    rows = [sample(start + i, 100 if i == 1234 else 1) for i in range(5000)]
    problem(issue(client, "POST", READ, {"rows": [*rows, sample()]}), 422, "VALIDATION_FAILED")
    assert scalar(path, "SELECT count(*) FROM pm_observation") == 0
    result = issue(client, "POST", READ, {"rows": rows})
    assert result.status_code == 200 and result.json()["accepted_count"] == 5000, result.text

    def series():
        view = client.get(HISTORY, params={"from": iso(start - 1), "to": iso(NOW)})
        assert view.status_code == 200, view.text
        return {s["code"]: s for s in view.json()["series"]}, view.json()["events"]

    channels, _ = series()
    assert len([p for p in channels["V"]["points"] if p["value"] is not None]) == 5000
    assert not channels["V"]["reduced"]
    more = [
        sample(start - 1),
        sample(start, 200, "ap"),
        {**sample(NOW, 190, "ap"), "context": {"state": "unknown"}},
    ]
    assert issue(client, "POST", READ, {"rows": more}).json()["accepted_count"] == 3

    def alert(c):
        c.exec_driver_sql(
            """INSERT INTO pm_local_record VALUES
            ('lr','external','g','c','warning','warning',?,?,?)""",
            (start, start, result.json()["import_id"]),
        )
        c.exec_driver_sql(
            """INSERT INTO pm_alert(id,asset_id,component_id,local_record_id,urgency,urgency_score,
            urgency_reasons_json,first_identified_at,visible_at) VALUES('al','a','c','lr','high',2,'[]',?,?)""",
            (start, start),
        )

    db.write(path, alert)
    channels, events = series()
    v = channels["V"]
    assert (
        v["reduced"] and len(v["points"]) < 5000 and v["points"][0]["observed_at"] == iso(start - 1)
    )
    assert max(p["value"] or 0 for p in v["points"]) == 100
    assert any(p["observed_at"] == iso(start + 4999) for p in v["points"])
    p = channels["P"]
    assert not p["reduced"] and p["unit"] == "kPa" and v["unit"] == "mm/s"
    first, gap, last = p["points"]
    assert (
        first["observed_at"] == iso(start)
        and first["received_at"] == iso(NOW)
        and first["freshness"] == "stale"
    )
    assert gap["value"] is None and gap["freshness"] == "missing"
    assert (
        last["value"] == 190 and last["expected_low"] is None and last["freshness"] == "unsupported"
    )
    assert events == [{"at": iso(start), "kind": "alert", "label": "high"}]


def test_reserved_interval_visibility_and_publication(fleet):
    path, uid = fleet
    interval = (NOW, NOW + H)
    status = {"observed_at": NOW, "status": "known_unavailable", "asset_id": "a"}

    def stage(c):
        return ingest.import_rows(c, uid, [sample()], now=NOW + H, interval=interval, stage=True)

    with pytest.raises(Problem):
        db.write(
            path,
            lambda c: ingest.import_rows(
                c, uid, [sample(NOW + H)], now=NOW + H, interval=interval, stage=True
            ),
        )
    private = db.write(path, stage)
    for table in ("pm_observation", "pm_availability_record", "core_task"):
        assert scalar(path, f"SELECT count(*) FROM {table}") == 0

    def publish(c, rows):
        return ingest.import_rows(
            c,
            uid,
            rows,
            now=NOW + H,
            statuses=[status],
            interval=interval,
            import_id=private["import_id"],
            queue=False,
        )

    with pytest.raises(Problem):
        db.write(path, lambda c: publish(c, [sample(value=6)]))
    assert scalar(path, "SELECT count(*) FROM pm_availability_record") == 0
    assert db.write(path, lambda c: publish(c, private["rows"]))["accepted_count"] == 2
    assert scalar(path, "SELECT received_at FROM pm_observation") == NOW + H
    assert scalar(path, "SELECT recorded_by FROM pm_availability_record") == uid


def test_projection_rebuild_stale_adverse_last_known_age_and_epochs(fleet):
    path, uid = fleet

    def check(c):
        ingest.import_rows(
            c,
            uid,
            [sample(NOW, 7)],
            now=NOW,
            queue=False,
            statuses=[{"asset_id": "a", "status": "known_unavailable", "observed_at": NOW}],
        )
        assert condition.rebuild(c, NOW) == ["a", "b", "h"]

        def state():
            return tuple(
                c.exec_driver_sql("""SELECT condition,is_incomplete,availability FROM pm_asset_state
                  WHERE asset_id='a'""").one()
            )

        assert state() == ("critical", 1, "known_unavailable")
        assert not condition.rebuild(c, NOW + 2 * H)
        assert c.exec_driver_sql("SELECT count(*) FROM pm_assessment").scalar() == 3
        later = NOW + 2 * H + 1
        incoming = WarningEvidence("c", 1, later, "model", "watch", 0.2)
        condition.rebuild(c, later, warnings=(incoming,))
        last = c.exec_driver_sql(
            "SELECT * FROM pm_assessment WHERE component_id='c' ORDER BY rowid DESC LIMIT 1"
        ).one()
        assert last.basis == "last_known" and json.loads(last.signals_json)["evidence_at"] == NOW
        assert state() == ("critical", 1, "known_unavailable")
        assert not condition.rebuild(c, later, warnings=(incoming,), check=True)
        c.exec_driver_sql(
            "UPDATE pm_asset_state SET condition='healthy',availability='unknown' WHERE asset_id='a'"
        )
        assert condition.rebuild(c, later, check=True) == ["a"]
        assert state() == ("healthy", 1, "unknown")
        condition.rebuild(c, later)
        assert state() == ("critical", 1, "known_unavailable")
        c.exec_driver_sql("UPDATE pm_component SET trend_start_at=? WHERE id='c'", (later + 1,))
        condition.rebuild(c, later + 1, warnings=(incoming,))
        assert state() == ("unassessed", 1, "known_unavailable")
        ingest.import_rows(
            c,
            uid,
            [sample(later + 2, 2, "av", 2), sample(later + 2, 190, "ap", 2), sample(NOW - 1, 99)],
            now=later + 2,
            queue=False,
        )
        condition.rebuild(c, later + 2, warnings=(incoming,))
        assert state() == ("healthy", 0, "known_unavailable")
        for method in ("model", "statistical"):
            item = WarningEvidence("c", 2, later + 2, method, "watch", 0.2)
            condition.rebuild(c, later + 2, warnings=(item,))
            assert state() == ("watch", 0, "known_unavailable")

    db.write(path, check)


def test_active_profile_pinning_unknown_context_and_reading_race(env, fleet):
    path, _ = fleet

    def pin(c):
        manifest = {"profiles": {"L01": {"type_id": "m", "profile_id": "d", "revision": 1}}}
        c.exec_driver_sql(
            """INSERT INTO demo_run(id,seed,fixture,manifest_json,script_digest,state,started_at)
            VALUES ('run',1,'june',?,?,'paused',?)""",
            (json.dumps(manifest), "d" * 64, NOW),
        )
        c.exec_driver_sql(
            "INSERT INTO demo_profile VALUES ('next','m',2,'land','{}',?)", ("d" * 64,)
        )
        c.exec_driver_sql(
            "INSERT INTO pm_expected_profile VALUES ('new-band','m','v','steady',2,5,2)"
        )

    db.write(path, pin)
    client = signed(env, PLANNER)
    rows = [
        sample(),
        {
            **sample(NOW, 190, "ap"),
            "context": {"state": "unknown"},
            "operating_condition_id": "steady",
        },
    ]

    def submit(_):
        return issue(client, "POST", READ, {"rows": rows}, key="race").json()

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(submit, [1, 2])
    assert first == second and first["accepted_count"] == 2
    assert scalar(path, "SELECT count(*) FROM core_import_batch") == 1
    assert (
        scalar(path, "SELECT count(*) FROM core_audit_event WHERE action='equipment.import'") == 1
    )
    assert client.get(ASSETS + "?revision=2").json()["total"] == 0
    detail = client.get(ASSETS + "/a").json()
    assert detail["components"][0]["revision"] == 1
    signals = {s["code"]: s for s in detail["components"][0]["signals"]}
    assert signals["P"]["freshness"] == "unsupported" and signals["V"]["assessable"]
    series = {s["code"]: s for s in client.get(HISTORY).json()["series"]}
    assert series["V"]["points"][-1]["expected_low"] == 1
    assert series["P"]["points"][-1]["expected_low"] is None


def test_logical_context_values_do_not_collapse_into_numbers(env, fleet):
    path, _ = fleet
    client = signed(env, PLANNER)
    assert ingest.matching_condition({"loaded": 1}, {"only_boolean": {"loaded": True}}) is None
    assert ingest.matching_condition({"load": 1.0}, {"numeric": {"load": 1}}) == "numeric"
    row = {**sample(), "context": {"state": "steady", "flags": [{"loaded": True}]}}
    changed = {**row, "context": {"flags": [{"loaded": 1}], "state": "steady"}}
    result = issue(client, "POST", READ, {"rows": [row, changed]}).json()
    assert (result["accepted_count"], result["duplicates"], result["rejected_count"]) == (1, 0, 1)
    assert "Review required" in result["problems"][0]["message"]
    reordered = {**row, "context": {"flags": [{"loaded": True}], "state": "steady"}}
    replay = issue(client, "POST", READ, {"rows": [changed, reordered]}).json()
    assert (replay["accepted_count"], replay["duplicates"], replay["rejected_count"]) == (0, 1, 1)
    assert (
        json.loads(scalar(path, "SELECT context_json FROM pm_observation"))["flags"][0]["loaded"]
        is True
    )
