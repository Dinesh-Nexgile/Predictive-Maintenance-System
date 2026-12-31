"""Supervised playback integration over the same protected ASGI handlers as the browser."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
import test_simulator_api as simulator
from aimi.api import create_app
from aimi.core import db
from aimi.pm import playback_control, playback_driver, runs
from fastapi.testclient import TestClient
from test_simulator_api import PM, Session, scalar

site = simulator.site
seeded = simulator.seeded


def form(site, planner, mode="quick"):
    run = planner.command()
    path = "/runs/" + run["run_id"]
    current = planner.send(path + "/playback")
    fields = {
        k: current[k]
        for k in ("fixture", "journey", "script_digest", "planner_id", "technician_id")
    }
    secret = dict(line.split("\t") for line in site[1].read_text().splitlines())["pm_technician"]
    return path, dict(run, **fields, mode=mode, consent=True, technician_password=secret)


def wait_until(test, seconds=25):
    until = time.monotonic() + seconds
    while not test():
        if time.monotonic() >= until:
            pytest.fail("Timed out waiting for supervised action")
        time.sleep(0.08)


@pytest.fixture
def controlled(site, monkeypatch):
    planner = Session(site, "pm_planner")
    path, data = form(site, planner)
    launches = []
    monkeypatch.setattr(playback_driver, "launch", lambda *args: launches.append(args[2]))
    return planner, path, data, launches


def test_scope_body_and_version(site, controlled):
    planner, path, data, launches = controlled
    anonymous = TestClient(site[0])
    leader = Session(site, "pm_leader")
    for suffix in ("/playback", "/commands"):
        assert anonymous.post(PM + path + suffix, json={}).status_code == 401
        leader.send(path + suffix, {}, 403)
    assert anonymous.get(PM + path + "/playback").status_code == 401
    leader.send(path + "/playback", status=403)
    planner.send("/runs/" + str(uuid4()) + "/playback", status=404)
    for changed, status in [
        ({"consent": False}, 422),
        ({"consent": 1}, 422),
        ({"technician_password": ""}, 422),
        ({"fixture": "air"}, 409),
        ({"journey": "J2"}, 409),
        ({"script_digest": "0" * 64}, 409),
        ({"run_id": str(uuid4())}, 409),
        ({"expected_version": 900}, 409),
        ({"technician_id": data["planner_id"]}, 403),
        ({"planner_id": data["technician_id"]}, 403),
        ({"actor": "system"}, 422),
        ({"mode": "custom"}, 422),
    ]:
        planner.send(path + "/playback", dict(data, **changed), status)
    planner.send(path + "/playback", data, 409, version=999)
    planner.send(path + "/commands", planner.command(action="force"), 422)
    assert not launches


def test_playback_explains_simulator_start_and_advance(site, controlled):
    planner, path, _, launches = controlled
    status = path + "/playback"
    assert planner.send(status)["state"] == "ready"
    planner.send("/feed/start", planner.command())
    running = planner.send(status)
    assert running["state"] == "unavailable"
    assert "Pause it and refresh" in running["message"]

    assert simulator.Bridge(site).tick()
    planner.send("/feed/pause", planner.command())
    advanced = planner.send(status)
    assert advanced["state"] == "unavailable"
    assert "already advanced" in advanced["message"]
    assert not launches


def test_distinct_keys_race_one_version_and_loss_of_one_group_blocks_replay(site, controlled):
    planner, path, data, launches = controlled
    keys = [str(uuid4()), str(uuid4())]

    def race(suffix, body):
        def send(key):
            return planner.client.post(
                PM + path + suffix,
                headers={"Idempotency-Key": key, "If-Match": f'"{body["expected_version"]}"'},
                json=body,
            ).status_code

        with ThreadPoolExecutor(2) as pool:
            statuses = list(pool.map(send, keys))
        assert sorted(statuses) == [200, 409]
        return keys[statuses.index(200)]

    first = race("/playback", data)
    assert len(launches) == 1
    pause = planner.command(action="pause")
    held = race("/commands", pause)
    assert scalar(site, "SELECT count(*) FROM demo_event WHERE kind='playback.pause'") == 1
    assert scalar(site, "SELECT count(*) FROM core_audit_event WHERE action='playback.start'") == 1
    db.write(
        planner.path,
        lambda c: c.exec_driver_sql(
            """UPDATE core_role_assignment SET revoked_at=granted_at+1,revoke_reason='scope test'
               WHERE user_id=?
               AND asset_group_id=(SELECT id FROM pm_asset_group WHERE code='FLEET-SOUTH')""",
            (data["planner_id"],),
        ),
    )
    planner.send(path + "/playback", status=403)
    planner.send(path + "/playback", data, 403, key=first)
    planner.send(path + "/commands", pause, 403, key=held)
    assert len(launches) == 1


def test_concurrent_consent_authorized_replay_manual_and_restart(site, controlled):
    planner, path, data, launches = controlled
    key = str(uuid4())
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(lambda _: planner.send(path + "/playback", data, key=key), range(2))
        )
    assert results[0] == results[1] and len(launches) == 1
    for changed in (dict(data, mode="technical"), dict(data, technician_password="bad")):
        assert (
            planner.send(path + "/playback", changed, 409, key=key)["code"]
            == "IDEMPOTENCY_MISMATCH"
        )
    assert (
        scalar(
            site,
            "SELECT count(*) FROM demo_event WHERE kind='playback.start' AND presenter_id=actor_id",
        )
        == 1
    )
    for table, field in (
        ("demo_event", "details_json"),
        ("demo_run", "checkpoint_json"),
        ("core_idempotency", "response_json"),
    ):
        with db.connect(site[0].state.db_path) as c:
            assert not c.exec_driver_sql(
                f"SELECT count(*) FROM {table} WHERE instr({field},?)>0",
                (data["technician_password"],),
            ).scalar()
    planner.send("/feed/speed", planner.command(speed=4), method="PUT")
    held = planner.send(path + "/playback")
    assert held["state"] == "paused" and "manual" in held["message"]
    planner.send(path + "/commands", planner.command(action="resume"), 422)
    resume = planner.command(
        action="resume", consent=True, technician_password=data["technician_password"]
    )
    planner.send(path + "/commands", resume, key=key)
    planner.send(path + "/commands", resume, key=key)
    assert len(set(launches)) == 2
    new = Session((create_app(site[0].state.db_path), site[1]), "pm_planner")
    assert new.send(path + "/playback")["message"] == playback_control.RESTART
    new.send(path + "/commands", new.command(action="resume"), 422)
    assert new.send(path + "/commands", new.command(action="stop"))["state"] == "stopped"
    new.send(
        path + "/commands", new.command(action="resume", consent=True, technician_password="x"), 409
    )
    new.send(
        path + "/playback", dict(data, expected_version=new.command()["expected_version"]), 409
    )


def test_control_conflict_stop_and_replay_requires_a_new_session(site, controlled):
    planner, path, data, _ = controlled
    planner.send(path + "/playback", data)
    planner.send(
        path + "/commands", planner.command(action="replay", reason="test", confirm=True), 409
    )
    body = planner.command(action="pause")
    key = str(uuid4())
    assert planner.send(path + "/commands", body, key=key) == planner.send(
        path + "/commands", body, key=key
    )
    planner.send(path + "/commands", dict(body, action="stop"), 409, key=key)
    planner.send(path + "/commands", dict(body, action="stop"), 409)
    planner.send(path + "/commands", planner.command(action="stop"))
    planner.send(path + "/commands", planner.command(action="replay", confirm=True), 422)
    planner.send(path + "/commands", planner.command(action="replay", reason="repeat"), 422)
    receipt = planner.send(
        path + "/commands", planner.command(action="replay", confirm=True, reason="repeat")
    )
    assert receipt["signed_out"]
    assert planner.client.get(PM + "/feed").status_code == 401
    fresh = Session(site, "pm_planner")
    assert fresh.command()["run_id"] != data["run_id"]
    _, new = form(site, fresh)
    assert new["script_digest"] == data["script_digest"]
    assert list((site[0].state.db_path.parent / "archive").glob("aimi-*.db"))
    assert scalar(site, "SELECT count(*) FROM core_audit_event WHERE action='feed.reset'") == 1


def test_actor_login_pause_and_renewed_consent(site, monkeypatch):
    planner = Session(site, "pm_planner")
    path, data = form(site, planner)
    monkeypatch.setitem(playback_driver.REVIEWS, "quick", (0,) * 6)
    monkeypatch.setattr(playback_driver, "TIMEOUT", 1)
    planner.send(path + "/playback", dict(data, technician_password="wrong"))
    current = lambda: planner.send(path + "/playback")
    wait_until(lambda: current()["state"] == "paused")
    assert "SESSION_EXPIRED" in current()["message"]
    planner.send(
        path + "/commands",
        planner.command(
            action="resume", consent=True, technician_password=data["technician_password"]
        ),
    )
    wait_until(lambda: current()["state"] == "paused")
    assert "No processed interval" in current()["message"]
    assert planner.send("/feed")["state"] == "paused"
    wait_until(lambda: not site[0].state.playback_sessions)


def test_actor_revocation_at_reserved_boundary(site, monkeypatch):
    from test_simulator_api import Bridge, process

    planner = Session(site, "pm_planner")
    path, data = form(site, planner)
    bridge = Bridge(site)
    monkeypatch.setitem(playback_driver.REVIEWS, "quick", (0,) * 6)
    planner.send(path + "/playback", data)
    wait_until(lambda: planner.send("/feed")["state"] == "running")
    batch = bridge.session.send("/feed/next", planner.command())
    db.write(
        site[0].state.db_path,
        lambda c: c.exec_driver_sql(
            "UPDATE core_session SET revoked_at=1 WHERE user_id=?", (data["technician_id"],)
        ),
    )
    wait_until(lambda: planner.send(path + "/playback")["state"] == "paused")
    assert "Sign in" in planner.send(path + "/playback")["message"]
    bridge.submit(batch)
    process(site)
    assert planner.send("/feed")["state"] == "paused"
    assert not bridge.tick()
    with db.connect(site[0].state.db_path) as c:
        p = runs.checkpoint(runs.current(c))["playback"]
        assert "intent" not in p and not p.get("hold_reserved")
        assert all(
            row.presenter_id == data["planner_id"]
            and json.loads(row.details_json)["key"] == row.event_key
            for row in c.exec_driver_sql("SELECT * FROM demo_event WHERE kind LIKE 'playback.%'")
        )


def test_lost_response_reconciles_after_cache_expiry(site, controlled):
    """Use a genuine committed route, then interrupt transport and remove its short-lived cache."""
    import asyncio

    from aimi.core import auth

    planner, path, data, launches = controlled
    technician = Session(site, "pm_technician")
    planner.send(path + "/playback", data)
    app = site[0]
    generation = launches[0]
    tokens = {
        "planner": planner.client.cookies[auth.COOKIE],
        "technician": technician.client.cookies[auth.COOKIE],
    }
    app.state.playback_sessions[generation] = tokens
    driver = playback_driver.Driver(app, data["run_id"], generation)

    async def dispatch():
        async with playback_driver._client(app) as actor:
            actor.cookies.set(auth.COOKIE, tokens["planner"])
            actor.headers["X-CSRF-Token"] = auth.csrf(tokens["planner"])
            driver.clients = {"planner": actor}
            deliver = actor.request

            async def lose(*args, **kwargs):
                response = await deliver(*args, **kwargs)
                assert response.status_code == 200
                raise InterruptedError

            actor.request = lose
            with pytest.raises(InterruptedError):
                await driver.write(
                    "speed", "/feed/speed", {"speed": 4}, run_command=True, method="PUT"
                )
            db.write(driver.path, lambda c: c.exec_driver_sql("DELETE FROM core_idempotency"))
            assert await driver.write(
                "speed", "/feed/speed", {"speed": 4}, run_command=True, method="PUT"
            )

    try:
        asyncio.run(dispatch())
        assert planner.send("/feed")["speed"] == 4
        assert scalar(site, "SELECT count(*) FROM demo_event WHERE kind='feed.speed'") == 1
        assert scalar(site, "SELECT count(*) FROM demo_event WHERE kind='playback.speed'") == 1
    finally:
        del app.state.playback_sessions[generation]
