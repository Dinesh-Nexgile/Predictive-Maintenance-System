"""P2-P3 integration against a seeded SQLite file. No external accounts or processes."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from aimi.api import create_app
from aimi.cli import demo
from aimi.core import backup, db
from aimi.core.clock import iso, parse_instant
from aimi.feed.__main__ import Client
from aimi.pm import fixtures, ledger, reset, runs
from aimi.worker.queue import Worker
from fastapi.testclient import TestClient

PM = "/api/v1/pm"
HOUR = runs.HOUR


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    home = tmp_path_factory.mktemp("simulator")
    demo.prepare(home)
    return home


@pytest.fixture
def site(seeded, tmp_path):
    path = tmp_path / "aimi.db"
    with db.connect(seeded / "aimi.db") as c:
        backup._sqlite_copy(c.connection.driver_connection, path)
    return create_app(path), seeded / "demo-accounts.txt"


class Session:
    def __init__(self, site, name):
        app, credentials = site
        self.client = TestClient(app)
        self.path = app.state.db_path
        secret = dict(line.split("\t") for line in credentials.read_text().splitlines())[name]
        response = self.client.post(
            "/api/v1/auth/login", json={"username": name, "password": secret}
        )
        assert response.status_code == 200
        self.client.headers["X-CSRF-Token"] = response.json()["csrf_token"]

    def send(self, path, body=None, status=200, *, key=None, version=None, method="POST"):
        headers = {"Idempotency-Key": key or str(uuid4())}
        if version is None and body and "expected_version" in body:
            version = body["expected_version"]
        if version:
            headers["If-Match"] = f'"{version}"'
        response = self.client.request(
            "GET" if body is None else method, PM + path, json=body, headers=headers
        )
        assert response.status_code == status, (
            path,
            response.status_code,
            response.json().get("title"),
        )
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["data_origin"] == "synthetic"
        return response.json()

    def command(self, **fields):
        data = self.send("/feed")
        return {"run_id": data["run_id"], "expected_version": data["version"], **fields}


class Bridge(Client):
    """Exercise the separate client against the actual protected HTTP handlers."""

    def __init__(self, site):
        self.session = Session(site, "ingest_service")
        self.calls = []
        self.pause_at = None

    def checkpoint(self):
        return self.session.send("/feed/checkpoint")

    def request(self, method, path, body=None, *, key=None):
        self.calls.append((path, body))
        if path.endswith(self.pause_at or "never"):
            raise InterruptedError
        return self.session.send(path.removeprefix(PM), body, key=key, method=method)


def scalar(site, statement):
    with db.connect(site[0].state.db_path) as c:
        return c.exec_driver_sql(statement).scalar()


def process(site):
    worker = Worker(site[0].state.db_path)
    worker.register("pm.batch", ledger.batch_handler())
    assert worker.once()
    assert scalar(site, "SELECT count(*) FROM core_task WHERE status!='succeeded'") == 0


def test_roles_control_replay_and_conflicting_writes(site):
    app, _ = site
    anonymous = TestClient(app)
    assert anonymous.get(PM + "/feed").status_code == 401
    assert anonymous.post(PM + "/feed/start", json={}).status_code == 401
    planner = Session(site, "pm_planner")
    cmd = planner.command()
    uid = cmd["run_id"]
    for role in ["pm_leader", "pm_technician", "pm_reviewer"]:
        other = Session(site, role)
        assert not other.send("/feed")["can_control"]
        other.send("/feed/start", cmd, 403)
        other.send(f"/runs/{uid}", status=403)
        other.send("/feed/reset", {**cmd, "confirm": True}, 403)
    admin = Session(site, "platform_admin")
    minimal = admin.send("/feed?admin=true")
    assert minimal["can_reset"] and not {"clock", "fixture", "last_contact", "speed"}.intersection(
        minimal
    )
    admin.send("/feed/start", cmd, 403)
    admin.send("/updates", status=403)
    admin.send("/feed/reset", {**cmd, "confirm": False}, 422)
    planner.send("/feed/next", cmd, 403)
    planner.send("/feed/batches/1/ack", cmd, 403)
    assert planner.send(f"/runs/{uid}")["scenarios"] == []
    planner.send("/runs/unknown", status=404)
    planner.send("/feed/start", {**cmd, "run_id": str(uuid4())}, 409)
    planner.send("/feed/speed", {**cmd, "speed": 3}, 422, method="PUT")
    planner.send("/feed/speed", {**cmd, "speed": True}, 422, method="PUT")
    aud = Session(site, "security_auditor")
    aud.send("/feed", status=403)

    def race(speed):
        client = Session(site, "pm_planner")
        return client.client.put(
            PM + "/feed/speed",
            json={**cmd, "speed": speed},
            headers={"Idempotency-Key": str(uuid4()), "If-Match": '"1"'},
        ).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(race, [2, 4])) == [200, 409]
    assert scalar(site, "SELECT count(*) FROM demo_event WHERE kind='feed.speed'") == 1
    body = planner.command(enabled=False)
    receipt = planner.send("/feed/pause-points", body, method="PUT", key="toggle")
    assert not receipt["pause_points"]
    assert receipt == planner.send("/feed/pause-points", body, method="PUT", key="toggle")
    planner.send("/feed/pause-points", {**body, "enabled": True}, 409, method="PUT", key="toggle")
    for action in ["start", "start", "pause", "pause"]:
        planner.send("/feed/" + action, planner.command())
    timeline = planner.send(f"/runs/{uid}/events?limit=2")
    assert timeline["total"] == 4 and len(timeline["items"]) == 2
    remaining = planner.send(f"/runs/{uid}/events?after_seq=" + timeline["next_cursor"])
    assert [r["seq"] for r in remaining["items"]] == [3, 4]
    assert "script" not in json.dumps(remaining)


def test_loading_dataset_preserves_simulation_clock(site):
    planner = Session(site, "pm_planner")
    before = planner.send("/feed")
    loaded = planner.send("/feed/dataset", planner.command(domain="land"), method="PUT")
    assert loaded["loaded_dataset"] == "land"
    for field in ("run_id", "clock", "state", "committed_seq", "processed_seq"):
        assert loaded[field] == before[field]
    assert "quick_assessment" not in loaded
    assert planner.send("/feed")["loaded_dataset"] == "land"
    assert planner.send(f"/runs/{loaded['run_id']}")["scenarios"] == []
    planner.send("/feed/dataset", planner.command(domain="marine"), 409, method="PUT")
    planner.send("/feed/start", planner.command())
    planner.send("/feed/dataset", planner.command(domain="land"), 409, method="PUT")


def test_refresh_playback_clears_selection_without_replacing_the_run(site):
    planner = Session(site, "pm_planner")
    loaded = planner.send("/feed/dataset", planner.command(domain="land"), method="PUT")
    refreshed = planner.send("/feed/playback/refresh", planner.command())
    assert "loaded_dataset" not in refreshed
    assert "quick_assessment" not in refreshed
    for field in ("run_id", "fixture", "clock", "state", "committed_seq", "processed_seq"):
        assert refreshed[field] == loaded[field]
    assert planner.client.get("/api/v1/auth/me").status_code == 200
    assert "loaded_dataset" not in planner.send("/feed")
    assert planner.send("/feed/playback/refresh", planner.command()) == refreshed


def test_scenario_overlap_future_and_terminal_fence(site):
    user = Session(site, "pm_planner")
    manifest = json.loads(scalar(site, "SELECT manifest_json FROM demo_run"))
    component = manifest["components"][0]
    path = "/runs/" + user.command()["run_id"] + "/scenarios"
    params = {
        "component_id": component["component_id"],
        "profile_id": component["profile_id"],
        "code": "S05",
        "variant": "default",
        "channels": ["V"],
        "days": 7,
        "severity": 1.0,
        "start_at": iso(fixtures.START + HOUR),
    }
    for change in (
        {"code": "S15"},
        {"start_at": iso(fixtures.START)},
        {"channels": ["unsupported"]},
        {"days": 8},
        {"profile_id": "mismatch"},
        {"severity": 0.24},
    ):
        user.send(path, user.command(**{**params, **change}), 422)
    created = user.send(path, user.command(**params), 201)
    user.send(path, user.command(**params), 409)
    commands = "/scenarios/" + created["id"] + "/commands"
    version = 1
    for action, state in (
        ("start", "running"),
        ("pause", "paused"),
        ("resume", "running"),
        ("stop", "stopped"),
    ):
        result = user.send(commands, user.command(action=action), version=version)
        assert result["state"] == state and result["version"] == version + 1
        version += 1
        if state == "running":
            selected = scalar(
                site, "SELECT json_extract(checkpoint_json,'$.selected_component') FROM demo_run"
            )
            assert selected == component["component_id"]
    user.send(commands, user.command(action="start"), 409, version=version)
    user.send(path, user.command(**params), 201)
    assert (
        scalar(
            site,
            "SELECT json_extract(details_json,'$.variant') FROM demo_event WHERE kind='scenario.create'",
        )
        == "default"
    )


def test_scoped_poll_cursor_retention_and_no_background_touch(site):
    planner = Session(site, "pm_planner")

    def restrict(c):
        c.exec_driver_sql("""UPDATE core_role_assignment SET revoked_at=1,revoke_reason='test'
            WHERE role_code='PM_PLANNER' AND asset_group_id<>(SELECT id FROM pm_asset_group WHERE code='FLEET-NORTH')""")

    db.write(planner.path, restrict)
    assert not planner.send("/feed")["can_control"]
    planner.send("/feed/start", planner.command(), 403)
    planner.send("/feed/reset", planner.command(confirm=True), 403)
    first = planner.send("/updates")
    before = scalar(site, "SELECT last_seen_at FROM core_session ORDER BY created_at DESC LIMIT 1")

    def notify(c):
        for group, name in c.exec_driver_sql("SELECT id,code FROM pm_asset_group"):
            for _ in range(2):
                runs.notice(c, "asset", name, [group])

    db.write(planner.path, notify)
    page = planner.send("/updates?after=" + first["after"])
    assert page["items"] == [{"topic": "asset", "object_id": "FLEET-NORTH"}]
    assert (
        scalar(site, "SELECT last_seen_at FROM core_session ORDER BY created_at DESC LIMIT 1")
        == before
    )
    assert planner.send("/updates?after=" + page["after"])["items"] == []
    leader = Session(site, "pm_leader")
    assert leader.send("/updates?after=" + page["after"])["reload"]
    assert planner.send("/updates?after=invalid")["reload"]
    db.write(planner.path, lambda c: c.exec_driver_sql("DELETE FROM core_change_event"))
    assert planner.send("/updates?after=" + page["after"])["reload"]


def test_story_holds_on_selected_first_alert_only_and_explicit_resume(site):
    user = Session(site, "pm_planner")
    user.send("/feed/pause-points", user.command(enabled=True), method="PUT")
    user.send("/feed/start", user.command())
    api = Bridge(site)

    def alerts(c):
        manifest = fixtures.load_manifest(c)
        components = {item["key"]: item for item in manifest["components"]}
        for i, name in enumerate(["LV-01:L01", "LV-07:L01", "LV-07:L01"]):
            item = components[name]
            when = fixtures.START + (1 + 2 * i) * HOUR
            ref = f"story-{i}"
            c.exec_driver_sql(
                """INSERT INTO pm_local_record
                   SELECT ?,?,reporting_group_id,?,'warning','warning',?,?,
                   (SELECT id FROM core_import_batch LIMIT 1) FROM pm_asset WHERE id=?""",
                (ref, ref, item["component_id"], when, when, item["asset_id"]),
            )
            c.exec_driver_sql(
                """INSERT INTO pm_alert(id,asset_id,component_id,local_record_id,urgency,
                   urgency_score,urgency_reasons_json,first_identified_at,visible_at)
                   VALUES(?,?,?,?,'high',2,'[]',?,?)""",
                (ref, item["asset_id"], item["component_id"], ref, when, when),
            )

    db.write(user.path, alerts)
    assert api.tick()
    process(site)
    assert user.send("/feed")["state"] == "running"
    assert api.tick()
    process(site)
    assert user.send("/feed")["state"] == "paused"
    assert not api.tick()
    user.send("/feed/start", user.command())
    assert api.tick()
    process(site)
    assert user.send("/feed")["state"] == "running"

    def handoff(c):
        # Exercise the P7 handoff with real rows. A booking alone is not downtime.
        q = c.exec_driver_sql
        cp = runs.checkpoint(runs.current(c))
        comp = cp["selected_component"]
        uid = q("SELECT id FROM core_user WHERE username='pm_planner'").scalar_one()
        option = q("SELECT id FROM pm_action_option LIMIT 1").scalar_one()
        decision, start, end = [fixtures.START + i * HOUR for i in (6, 7, 8)]
        q(
            """INSERT INTO pm_recommendation(id,alert_id,version_no,what_changed_json,
             evidence_gaps_json,action_option_id,alternatives_json,timing_reason,created_at)
             VALUES('rec','story-1',1,'{}','[]',?,'[]','test',?)""",
            (option, decision),
        )
        q(
            """INSERT INTO pm_action_decision(id,recommendation_id,action_option_id,
             is_override,snapshot_json,decided_by,decided_at)
             VALUES('decision','rec',?,0,'{"action_kind":"replacement"}',?,?)""",
            (option, uid, decision),
        )
        q(
            """INSERT INTO pm_job(id,code,asset_id,component_id,alert_id,action_decision_id,
             owner_user_id,duration_min) SELECT 'job','test',asset_id,component_id,id,
             'decision',?,60 FROM pm_alert WHERE id='story-1'""",
            (uid,),
        )
        q(
            """INSERT INTO pm_booking(id,job_id,start_at,end_at,confirmed_by,confirmed_at)
             VALUES('booking','job',?,?,?,?)""",
            (start, end, uid, decision),
        )
        assert not ledger.work_events(c, end + HOUR)
        assert ledger._boundaries(c, decision, end + HOUR, cp) == start
        assert ledger._holds(c, cp, decision)
        assert not ledger._holds(c, cp, start - 1)
        assert ledger._holds(c, cp, start)
        assert not ledger._holds(c, cp, start)
        q("UPDATE pm_job SET status='completed', started_at=?,completed_at=?", (start, end))
        q(
            """INSERT INTO pm_job_completion(id,job_id,finding,work_performed,
             downtime_start_at,downtime_end_at,recorded_by,recorded_at)
             VALUES('completion','job','no_issue_found','tested',?,?,?,?)""",
            (start, end, uid, end),
        )
        assert not ledger._holds(c, cp, end - 1)
        assert ledger._holds(c, cp, end)
        assert not ledger._holds(c, cp, end)
        assert ledger.work_events(c, start) == []
        events = [
            {"component_id": comp, "effective_at": start, "kind": "start"},
            {"component_id": comp, "effective_at": end, "kind": "replacement"},
        ]
        assert ledger.work_events(c, end) == events[:1]
        assert ledger.work_events(c, end + 1) == events

    db.write(user.path, handoff)


@pytest.mark.parametrize("speed", [1, 2, 4])
def test_hourly_reconciliation_backpressure_and_pause(site, speed):
    user = Session(site, "pm_planner")
    user.send("/feed/speed", user.command(speed=speed), method="PUT")
    user.send("/feed/start", user.command())
    api = Bridge(site)
    assert api.tick()
    count = 2 * speed
    assert scalar(site, "SELECT expected FROM demo_batch") == count * 60
    assert scalar(site, "SELECT received FROM demo_batch") == count * 59
    assert scalar(site, "SELECT missing FROM demo_batch") == count
    assert not api.tick()
    process(site)
    user.send("/feed/pause", user.command())
    assert not api.tick()
    assert user.send("/feed")["clock"] == iso(fixtures.START + count * HOUR)
    assert api.checkpoint()["processed_seq"] == 1
    assert scalar(site, "SELECT count(*) FROM pm_observation") == 84960 + 59 * count
    assert (
        scalar(
            site,
            """SELECT count(*) FROM pm_observation o JOIN demo_batch b
        ON b.import_id=o.import_batch_id WHERE received_at-observed_at=3600000""",
        )
        == 59 * count
    )


def test_split_and_resume_reserved_batch_exactly_once(site, monkeypatch):
    user = Session(site, "pm_planner")
    user.send("/feed/speed", user.command(speed=4), method="PUT")
    user.send("/feed/start", user.command())
    db.write(
        user.path,
        lambda c: c.exec_driver_sql(
            "UPDATE demo_run SET checkpoint_json=?",
            (json.dumps({"next_action_at": fixtures.START + 3 * HOUR}),),
        ),
    )
    api = Bridge(site)
    api.pause_at = "/readings"
    with pytest.raises(InterruptedError):
        api.tick()
    raw = api.calls[-1][1]
    assert len(raw["rows"]) == 177 and len(raw["gaps"]) == 3
    assert scalar(site, "SELECT state FROM demo_batch") == "reserved"
    api.session.send("/readings", {**raw, "rows": [*raw["rows"][:-1], raw["rows"][0]]}, 422)
    api.session.send("/readings", {**raw, "token": "obsolete"}, 409)
    user.send("/feed/reset", user.command(confirm=True), 409)
    assert user.send("/feed/pause", user.command())["pending"] == "pause"
    api.pause_at = "/ack"
    with pytest.raises(InterruptedError):
        api.tick()
    ack = api.calls[-1][1]
    assert scalar(site, "SELECT state FROM demo_batch") == "staged"
    assert scalar(site, "SELECT COUNT(*) FROM pm_observation") == 84960
    assert user.send("/feed")["clock"] == iso(fixtures.START)
    for invalid in (
        {"expected": 181},
        {"missing": 0},
        {"token": "stale"},
        {"digest": "0" * 64},
        {"end_at": iso(fixtures.START + 4 * HOUR)},
        {"import_id": "wrong"},
    ):
        api.session.send("/feed/batches/1/ack", {**ack, **invalid}, 409)
    api.session.send("/feed/batches/2/ack", ack, 409)
    with monkeypatch.context() as m:
        m.setattr(ledger, "enqueue", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError()))
        api.session.send("/feed/batches/1/ack", ack, 500)
    assert scalar(site, "SELECT COUNT(*) FROM pm_observation") == 84960
    assert scalar(site, "SELECT state FROM demo_batch") == "staged"
    api = Bridge(site)
    assert api.tick()
    committed = api.calls[-1][1]
    assert user.send("/feed")["state"] == "paused"
    db.write(user.path, lambda c: c.exec_driver_sql("DELETE FROM core_idempotency"))
    response = api.session.send("/feed/batches/1/ack", committed)
    assert response["clock"] == iso(fixtures.START + 3 * HOUR)
    api.session.send("/feed/batches/1/ack", {**committed, "missing": 2}, 409)
    assert scalar(site, "SELECT count(*) FROM core_task") == 1
    process(site)
    user.send("/feed/start", user.command())
    assert api.tick()
    assert scalar(site, "SELECT expected FROM demo_batch WHERE seq=2") == 5 * 60
    process(site)
    assert api.checkpoint()["processed_seq"] == 2
    assert parse_instant(user.send("/feed")["clock"]) == fixtures.START + 8 * HOUR


def test_expired_lease_is_reissued_without_skipping(site):
    user = Session(site, "pm_planner")
    user.send("/feed/start", user.command())
    api = Bridge(site)
    api.pause_at = "/readings"
    with pytest.raises(InterruptedError):
        api.tick()
    payload = api.calls[-1][1]
    db.write(
        user.path,
        lambda c: c.exec_driver_sql(
            "UPDATE demo_batch SET payload_json=json_set(payload_json,'$.expires',1)"
        ),
    )
    api.session.send("/readings", payload, 409)
    renewed = Bridge(site)
    assert renewed.tick()
    assert scalar(site, "SELECT token FROM demo_batch") != payload["token"]
    process(site)


def test_atomic_reset_replay_and_recovery(site, monkeypatch):
    user = Session(site, "pm_planner")
    admin = Session(site, "platform_admin")
    orig = admin.command()
    digest = scalar(site, "SELECT json_extract(manifest_json,'$.history.digest') FROM demo_run")
    user.send("/feed/start", user.command())
    with monkeypatch.context() as m:

        def full(*args):
            raise OSError("device unavailable")

        m.setattr(backup, "backup", full)
        user.send("/feed/reset", user.command(confirm=True), 503)
    assert user.send("/feed")["state"] == "paused"
    assert orig["run_id"] == user.command()["run_id"]
    with monkeypatch.context() as m:
        m.setattr(backup, "verify_archive", lambda *args: (_ for _ in ()).throw(ValueError()))
        admin.send("/feed/reset", admin.command(confirm=True), 503)
    admin.send("/feed/reset", admin.command(confirm=True, fixture="unknown"), 422)
    with monkeypatch.context() as m:
        original = reset._candidate

        def check_drain(*args):
            assert user.client.get(PM + "/feed").status_code == 503
            original(*args)

        m.setattr(reset, "_candidate", check_drain)
        assert admin.send("/feed/reset", admin.command(confirm=True)) == {
            "data_origin": "synthetic",
            "signed_out": True,
        }
    user.send("/feed", status=401)
    admin.send("/feed", status=401)
    assert scalar(site, "SELECT count(*) FROM core_session") == 0
    assert scalar(site, "SELECT run_no FROM core_feed") == 2
    assert scalar(site, "SELECT count(*) FROM core_task") == 0
    assert scalar(site, "SELECT count(*) FROM pm_observation") == 84960
    assert (
        scalar(site, "SELECT json_extract(manifest_json,'$.history.digest') FROM demo_run")
        == digest
    )
    name = scalar(
        site, "SELECT json_extract(new_json,'$.archive') FROM core_audit_event ORDER BY seq LIMIT 1"
    )
    assert backup.verify_archive(user.path.parent / "archive" / name)["run_id"] == orig["run_id"]
    fresh = Session(site, "pm_planner")
    assert fresh.command()["run_id"] != orig["run_id"]
    fresh.send("/feed/start", orig, 409)


def test_process_exits_at_three_publication_boundaries(site):
    # Kill a real interpreter while an HTTP handler owns the write. No exception
    # cleanup or mock rollback can manufacture the expected durable state.
    user = Session(site, "pm_planner")
    user.send("/feed/start", user.command())
    child = """
import os,sys
sys.path.insert(0,'backend/tests')
from pathlib import Path
from test_simulator_api import Bridge,create_app,ledger
app=create_app(Path(sys.argv[1]))
client=Bridge((app,Path(sys.argv[2])))
point=sys.argv[3]
send=client.request
def request(method,path,*a,**kw):
    if point=='before-stage' and path.endswith('/readings'):
        os._exit(29)
    result=send(method,path,*a,**kw)
    if point=='lost-ack' and path.endswith('/ack'):
        os._exit(29)
    return result
client.request=request
if point=='before-commit':
    ledger.enqueue=lambda *a,**kw:os._exit(29)
client.tick()
"""
    for point, state in [
        ("before-stage", "reserved"),
        ("before-commit", "staged"),
        ("lost-ack", "committed"),
    ]:
        proc = subprocess.run(
            [sys.executable, "-c", child, str(user.path), str(site[1]), point],
            check=False,
            timeout=100,
        )
        assert proc.returncode == 29
        assert scalar(site, "SELECT state FROM demo_batch") == state
        count = 118 if state == "committed" else 0
        assert scalar(site, "SELECT count(*) FROM pm_observation") == 84960 + count
    assert scalar(site, "SELECT count(*) FROM core_task") == 1
    assert scalar(site, "SELECT count(*) FROM demo_event WHERE kind='batch.committed'") == 1
    assert not Bridge(site).tick()
    process(site)
    assert user.send("/feed")["processed_seq"] == 1


def test_status_is_private_until_matching_ack(site, monkeypatch):
    planner = Session(site, "pm_planner")
    manifest = json.loads(scalar(site, "SELECT manifest_json FROM demo_run"))
    event = {
        "component_id": manifest["components"][0]["component_id"],
        "kind": "start",
        "effective_at": fixtures.START,
    }
    monkeypatch.setattr(ledger, "work_events", lambda c, end: [event])
    planner.send("/feed/start", planner.command())
    client = Bridge(site)
    baseline = scalar(site, "SELECT count(*) FROM pm_availability_record")
    client.pause_at = "/availability"
    with pytest.raises(InterruptedError):
        client.tick()
    assert scalar(site, "SELECT count(*) FROM pm_availability_record") == baseline
    client.pause_at = "/ack"
    with pytest.raises(InterruptedError):
        client.tick()
    assert scalar(site, "SELECT count(*) FROM pm_availability_record") == baseline
    assert Bridge(site).tick()
    assert scalar(site, "SELECT count(*) FROM pm_availability_record") == baseline + 1
    process(site)


def test_create_run_and_bootstrap_replay(site, tmp_path):
    from aimi.core.identity import seed_accounts

    initial = json.loads(scalar(site, "SELECT manifest_json FROM demo_run"))
    other = tmp_path / "clean.db"
    credentials = tmp_path / "fresh.txt"
    db.initialize(other)
    seed_accounts(other, credentials)
    client = Session((create_app(other), credentials), "pm_planner")
    body = {
        "fixture": "june",
        "seed": initial["seed"],
        "profile_ids": [item["profile_id"] for item in initial["profiles"].values()],
        "script_digest": initial["script_digest"],
    }
    run = client.send("/runs", body, 201, key="create")
    assert client.send("/runs", body, 201, key="create") == run
    client.send("/runs", {**body, "seed": 23}, 409, key="create")
    client.send("/runs", body, 409)
    assert client.send("/runs/" + run["id"]) == run


def test_cli_archive_switch_and_rebuild_check(site, monkeypatch):
    from aimi.cli import main
    from aimi.cli import reset as cli_reset

    path = site[0].state.db_path

    def command(*args):
        monkeypatch.setattr(sys, "argv", ["aimi", *args, "--home", str(path.parent)])
        return main.main()

    assert command("demo", "prepare", "--fixture", "factory") == 1
    assert command("rebuild-projections", "--check") == 0
    db.write(path, lambda c: c.exec_driver_sql("DELETE FROM pm_asset_state"))
    assert command("rebuild-projections", "--check") == 1
    assert scalar(site, "SELECT count(*) FROM pm_asset_state") == 0
    assert command("rebuild-projections") == 0
    assert command("rebuild-projections", "--check") == 0
    credentials = dict(line.split("\t") for line in site[1].read_text().splitlines())
    monkeypatch.setattr(cli_reset, "getpass", lambda _: credentials["platform_admin"])
    assert (
        command(
            "demo", "prepare", "--fixture", "factory", "--username", "platform_admin", "--confirm"
        )
        == 0
    )
    assert scalar(site, "SELECT count(*) FROM pm_asset") == 5
    assert scalar(site, "SELECT count(*) FROM core_session") == 0
    planner = Session(site, "pm_planner")
    assert planner.send("/feed")["can_control"]
    assert planner.send("/assets")["total"] == 5
    assert command("demo", "reset", "--username", "platform_admin", "--confirm") == 0
    assert scalar(site, "SELECT run_no FROM core_feed") == 3
    planner.send("/feed", status=401)


@pytest.mark.parametrize(
    "name,assets,slots",
    [
        ("june", 12, 60),
        ("land-extra", 4, 8),
        ("factory", 5, 10),
        ("air", 5, 10),
        ("marine", 3, 10),
    ],
)
def test_full_fixture_run_at_each_speed_with_reconnect(site, name, assets, slots):
    if name != "june":
        admin = Session(site, "platform_admin")
        admin.send("/feed/reset", admin.command(confirm=True, fixture=name))
    operator = Session(site, "pm_planner")
    assert operator.send("/assets")["total"] == assets
    service = Bridge(site)
    operator.send("/feed/start", operator.command())
    end = fixtures.START
    for seq, speed in enumerate((1, 2, 4), 1):
        operator.send("/feed/speed", operator.command(speed=speed), method="PUT")
        assert service.tick()
        process(site)
        end += 2 * speed * HOUR
        snapshot = operator.send("/feed")
        assert snapshot["clock"] == iso(end)
        assert snapshot["processed_seq"] == snapshot["committed_seq"] == seq
        assert snapshot["fixture"] == name
        assert (
            scalar(site, "SELECT expected FROM demo_batch ORDER BY seq DESC LIMIT 1")
            == 2 * speed * slots
        )
        assert scalar(site, "SELECT missing FROM demo_batch ORDER BY seq DESC LIMIT 1") == (
            2 * speed if name == "june" else 0
        )
    operator.send("/feed/pause", operator.command())
    assert not Bridge(site).tick()
    with db.connect(operator.path) as c:
        from aimi.pm import condition

        assert not condition.rebuild(c, end, check=True)
        assert c.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
        assert not c.exec_driver_sql("PRAGMA foreign_key_check").first()


def test_shared_work_status_is_staged_once_per_asset_transition(site, monkeypatch):
    planner = Session(site, "pm_planner")
    manifest = json.loads(scalar(site, "SELECT manifest_json FROM demo_run"))
    components = manifest["components"][:2]
    assert components[0]["asset_id"] == components[1]["asset_id"]
    events = [
        {
            "component_id": comp["component_id"],
            "kind": kind,
            "effective_at": fixtures.START + i * 2 * HOUR,
        }
        for i, kind in enumerate(("start", "inspection"))
        for comp in components
    ]
    monkeypatch.setattr(
        ledger, "work_events", lambda c, end: [e for e in events if e["effective_at"] < end]
    )
    before = scalar(site, "SELECT count(*) FROM pm_availability_record")
    planner.send("/feed/start", planner.command())
    api = Bridge(site)
    for seq in (1, 2):
        assert api.tick()
        process(site)
        assert scalar(site, "SELECT count(*) FROM pm_availability_record") == before + seq
    assert planner.send("/feed")["processed_seq"] == 2


def test_master_edits_refresh_the_parent_without_modifying_frozen_run(site):
    planner = Session(site, "pm_planner")
    admin = Session(site, "platform_admin")
    template = admin.send("/master/assets")["items"][0]["values"]
    values = {**template, "tag": "QA-DRAFT", "name": "Independent equipment"}
    values.pop("in_scope", None)
    cursor = planner.send("/updates")["after"]

    def create(resource, **fields):
        return admin.send("/master/" + resource, {"values": fields}, 201)["id"]

    def changed(parent):
        nonlocal cursor
        update = planner.send("/updates?after=" + cursor)
        cursor = update["after"]
        assert {"topic": "asset", "object_id": parent} in update["items"]

    aid = create("assets", **values)
    changed(aid)
    kind = create("component_types", code="QA-FREE", name="Free component")
    cid = create("components", name="Free", asset_id=aid, component_type_id=kind)
    changed(aid)
    signal_type = admin.send("/master/signal_types")["items"][0]["id"]
    create("signals", component_id=cid, signal_type_id=signal_type, issue_group="primary")
    changed(aid)
    assert planner.send("/assets/" + aid)["components"][0]["id"] == cid
    original = planner.send("/assets?tag=LV-07")["items"][0]["id"]
    admin.send(
        "/master/components",
        {"values": {"asset_id": original, "component_type_id": kind, "name": "extra"}},
        409,
    )
    planner.send("/feed/start", planner.command())
    assert Bridge(site).tick()
    process(site)
    assert scalar(site, "SELECT expected FROM demo_batch") == 120
    assert scalar(site, "SELECT received FROM demo_batch") == 118
