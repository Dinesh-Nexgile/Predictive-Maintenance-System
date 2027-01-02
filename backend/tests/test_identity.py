"""P1 integration, failure, concurrency and access regressions against real SQLite."""

import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from aimi.api import create_app
from aimi.core import auth, db, history, logs, permissions
from aimi.core.errors import Problem
from aimi.core.identity import create_admin, seed_accounts
from aimi.core.settings import DEFAULT
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

API = "/api/v1"
LOGIN = API + "/auth/login"
ME = API + "/auth/me"
PASSWORD = API + "/auth/password"
LOGOUT = API + "/auth/logout"
USERS = API + "/admin/users"
SETTINGS = API + "/admin/settings/urgency"
AUDIT = API + "/admin/audit"
HISTORY = API + "/pm/history"
ADMIN = "platform_admin"
AUDITOR = "security_auditor"
REVIEWER = "pm_reviewer"
PLANNER = "pm_planner"


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    root = tmp_path_factory.mktemp("accounts")
    path = root / "initial.db"
    file = root / "demo-accounts.txt"
    db.initialize(path)
    seed_accounts(path, file)
    return path, dict(line.split("\t") for line in file.read_text().splitlines())


@pytest.fixture
def env(tmp_path: Path, seeded):
    source, passwords = seeded
    path = tmp_path / "instance.db"
    with db.connect(source) as src, db.connect(path) as dest:
        src.connection.driver_connection.backup(dest.connection.driver_connection)
    return create_app(path), path, passwords.copy()


def signed(env, name=ADMIN):
    app, _, credentials = env
    client = TestClient(app)
    result = client.post(LOGIN, json={"username": name, "password": credentials[name]})
    assert result.status_code == 200
    body = result.json()
    client.headers["X-CSRF-Token"] = body["csrf_token"]
    return client


def scalar(path, sql, *parameters):
    with db.connect(path) as c:
        return c.exec_driver_sql(sql, parameters).scalar_one()


def issue(client, method, endpoint, body, version=None, key=None):
    headers = {"Idempotency-Key": key or str(uuid4())}
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    return client.request(method, endpoint, json=body, headers=headers)


def problem(result, status, code):
    assert result.status_code == status, result.text
    assert result.headers["content-type"].startswith("application/problem+json")
    assert result.json()["code"] == code
    assert result.json()["data_origin"] == "synthetic"
    assert result.headers["X-Correlation-ID"] == result.json()["correlation_id"]


def test_seed_repeat_admin_creation_and_hashes(env):
    _, path, credentials = env
    assert set(credentials) == {r.lower() for r in permissions.MATRIX}
    assert len(set(credentials.values())) == 7
    assert all(len(p) >= 10 for p in credentials.values())
    session = signed(env)
    token = session.cookies.get(auth.COOKIE)
    assert len(token) >= 43
    csrf = session.headers["X-CSRF-Token"]
    with db.connect(path) as c:
        assert all(
            s.startswith("$argon2id$")
            for s in c.exec_driver_sql("SELECT password_hash FROM core_user").scalars()
        )
        row = c.exec_driver_sql("SELECT * FROM core_session").one()
        assert row.token_hash == auth.digest(token) and row.csrf_hash == auth.digest(csrf)
        assert csrf not in repr(row) and token not in repr(row)
    before = scalar(path, "SELECT count(*) FROM core_audit_event")
    seed_accounts(path, path.parent / "accounts.txt")
    assert not (path.parent / "accounts.txt").exists()
    assert scalar(path, "SELECT count(*) FROM core_audit_event") == before
    view = session.get(ME).json()
    assert view["account_created_at"] == auth.iso(scalar(path, "SELECT created_at FROM core_user WHERE username=?", ADMIN))
    assert view["signed_in_at"] == auth.iso(row.created_at)
    assert view["groups"] == []
    credentials["second_admin"] = secrets.token_urlsafe(24)
    create_admin(path, "second_admin", credentials["second_admin"])
    assert signed(env, "second_admin").get(USERS).status_code == 200
    with pytest.raises(Problem, match="INVALID_TRANSITION"):
        create_admin(path, "SECOND_ADMIN", credentials["second_admin"])


def test_login_lockout_equivalent_failures_extension_and_csrf(env, monkeypatch):
    app, path, credentials = env
    at = 1780000000000
    monkeypatch.setattr(auth, "now_ms", lambda: at)
    client = TestClient(app)
    secret = secrets.token_urlsafe()
    for step in range(1, 6):
        replies = []
        for name in [ADMIN, "unknown"]:
            result = client.post(LOGIN, json={"username": name, "password": secret})
            if step == 5:
                problem(result, 429, "TOO_MANY_ATTEMPTS")
                assert result.headers["Retry-After"] == "60"
            else:
                problem(result, 401, "SESSION_EXPIRED")
            replies.append(result.json()["title"])
        assert replies[0] == replies[1]
    correct = {"username": ADMIN, "password": credentials[ADMIN]}
    at += 59_999
    assert client.post(LOGIN, json=correct).headers["Retry-After"] == "1"
    at += 1
    app.state.second_factor = lambda request, name: False
    problem(client.post(LOGIN, json=correct), 401, "SESSION_EXPIRED")
    assert scalar(path, "SELECT count(*) FROM core_session") == 0
    app.state.second_factor = lambda request, name: True
    login = client.post(LOGIN, json=correct)
    assert "HttpOnly" in login.headers["set-cookie"]
    assert "samesite=strict" in login.headers["set-cookie"].lower()
    problem(client.post(LOGOUT), 403, "CSRF_FAILED")
    problem(client.post(LOGOUT, headers={"X-CSRF-Token": "x"}), 403, "CSRF_FAILED")
    token = client.cookies.get(auth.COOKIE)
    assert client.get(ME).json()["csrf_token"] == login.json()["csrf_token"]
    assert (
        client.post(LOGOUT, headers={"X-CSRF-Token": login.json()["csrf_token"]}).status_code == 200
    )
    client.cookies.set(auth.COOKIE, token)
    problem(client.get(ME), 401, "SESSION_EXPIRED")


def test_real_idle_absolute_boundaries_and_revocation_survive_restart(env, monkeypatch):
    _, path, _ = env
    at = 1780000000000
    monkeypatch.setattr(auth, "now_ms", lambda: at)
    session = signed(env)
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            """INSERT INTO core_feed(id,scenario_code,scenario_seed,batch_from_at,batch_to_at)
        VALUES(1,'test',1,1,9999999999999)"""
        ),
    )
    at += auth.IDLE_MS - 1
    assert session.get(ME).status_code == 200
    at += auth.IDLE_MS
    problem(session.get(ME), 401, "SESSION_EXPIRED")
    session = signed(env)
    for _ in range(12):
        at += auth.IDLE_MS - 1
        assert session.get(ME).status_code == 200
    at += 12
    restarted = TestClient(create_app(path))
    restarted.cookies.set(auth.COOKIE, session.cookies.get(auth.COOKIE))
    problem(restarted.get(ME), 401, "SESSION_EXPIRED")


def test_create_user_password_required_and_revocation(env):
    _, path, passwords = env
    client = signed(env)
    new_name = "junior"
    passwords[new_name] = secrets.token_urlsafe(20)
    payload = {"username": new_name, "display_name": "Junior", "password": passwords[new_name]}
    problem(client.post(USERS, json={**payload, "password": "short"}), 422, "VALIDATION_FAILED")
    problem(client.post(USERS, json={**payload, "status": "active"}), 422, "VALIDATION_FAILED")
    first = issue(client, "POST", USERS, payload, key="add")
    assert first.status_code == 201 and first.headers["ETag"] == '"1"'
    assert first.json() == issue(client, "POST", USERS, payload, key="add").json()
    problem(
        issue(client, "POST", USERS, {**payload, "username": "new"}, key="add"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    uid = first.json()["id"]
    grant = {"role_code": "SECURITY_AUDITOR"}
    assert issue(client, "POST", f"{USERS}/{uid}/role-assignments", grant, 1).status_code == 201
    one, two = signed(env, new_name), signed(env, new_name)
    assert one.get(ME).json()["permissions"] == []
    problem(one.get(AUDIT), 403, "PERMISSION_DENIED")
    password = {"current_password": passwords[new_name], "new_password": secrets.token_urlsafe(20)}
    problem(
        one.post(PASSWORD, json={**password, "new_password": "short"}), 422, "VALIDATION_FAILED"
    )
    problem(
        one.post(PASSWORD, json={**password, "current_password": "bad"}), 403, "PERMISSION_DENIED"
    )
    assert one.post(PASSWORD, json=password).status_code == 200
    for session in [one, two]:
        problem(session.get(ME), 401, "SESSION_EXPIRED")
    passwords[new_name] = password["new_password"]
    assert signed(env, new_name).get(AUDIT).status_code == 200
    assert (
        scalar(
            path,
            "SELECT count(*) FROM core_audit_event WHERE object_id=? AND action='user.create'",
            uid,
        )
        == 1
    )
    with db.connect(path) as c:
        replies = str(c.exec_driver_sql("SELECT response_json FROM core_idempotency").all())
        assert password["current_password"] not in replies


def account(client, name):
    page = client.get(USERS).json()
    return next(u for u in page["items"] if u["username"] == name)


def test_edit_disable_replay_and_groups(env):
    client, one, two = signed(env), signed(env, REVIEWER), signed(env, REVIEWER)
    user = account(client, REVIEWER)
    page = client.get(USERS, params={"limit": 3}).json()
    assert len(page["groups"]) == 2 and len(page["roles"]) == 7
    next_page = client.get(USERS, params={"cursor": page["next_cursor"]}).json()
    assert page["total"] == 7 == len(page["items"]) + len(next_page["items"])
    assert not {x["id"] for x in page["items"]}.intersection(x["id"] for x in next_page["items"])
    endpoint = USERS + "/" + user["id"]
    problem(client.patch(endpoint, json={}), 422, "VALIDATION_FAILED")
    problem(client.patch(endpoint, json={"status": "disabled"}), 409, "VERSION_CONFLICT")
    change = {"status": "disabled", "display_name": "Off duty"}
    result = issue(client, "PATCH", endpoint, change, 1, "disable")
    assert result.json()["version"] == 2
    assert result.json() == issue(client, "PATCH", endpoint, change, 1, "disable").json()
    problem(
        issue(client, "PATCH", endpoint, {"status": "active"}, 1, "disable"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    for session in (one, two):
        problem(session.get(ME), 401, "SESSION_EXPIRED")
    problem(
        TestClient(env[0]).post(LOGIN, json={"username": REVIEWER, "password": env[2][REVIEWER]}),
        401,
        "SESSION_EXPIRED",
    )
    problem(issue(client, "PATCH", USERS + "/bad", change, 1), 404, "NOT_FOUND")
    problem(issue(client, "PATCH", endpoint, change, 1), 409, "VERSION_CONFLICT")


def test_every_protected_route_rejects_anonymous_and_unauthorized_before_parsing(env):
    guest = TestClient(env[0])
    reviewer = signed(env, REVIEWER)
    admin = signed(env)
    for method, route in [
        ("GET", USERS),
        ("POST", USERS),
        ("PATCH", USERS + "/missing"),
        ("POST", USERS + "/missing/role-assignments"),
        ("POST", API + "/admin/role-assignments/missing/revoke"),
        ("GET", AUDIT),
        ("GET", SETTINGS),
        ("PUT", SETTINGS),
        ("GET", HISTORY),
        ("GET", ME),
        ("POST", LOGOUT),
        ("POST", PASSWORD),
    ]:
        problem(guest.request(method, route), 401, "SESSION_EXPIRED")
        if "/admin/" in route:
            problem(reviewer.request(method, route), 403, "PERMISSION_DENIED")
        if route in (HISTORY, AUDIT):
            problem(admin.get(route), 403, "PERMISSION_DENIED")
    problem(admin.get(USERS, params={"limit": 201}), 422, "VALIDATION_FAILED")
    problem(reviewer.get(HISTORY, params={"cursor": "-1"}), 422, "VALIDATION_FAILED")


def test_permission_seed_drift_retires_admin_feed_and_invalidates_only_affected_users(env):
    _, path, _ = env
    admin, reader = signed(env), signed(env, REVIEWER)
    with db.connect(path) as c:
        expected = {(r, p) for r, perms in permissions.MATRIX.items() for p in perms}
        assert len(expected) == 35
        assert set(c.exec_driver_sql("SELECT * FROM core_role_permission")) == expected
        uid = admin.get(ME).json()["user"]["id"]
        assert permissions.require_run(c, uid, ["other"], reset=True).permission == "pm.feed.reset"
        for forbidden in ["pm.asset.read", "pm.history.read", "pm.feed.control"]:
            with pytest.raises(Problem, match="PERMISSION_DENIED"):
                permissions.require(c, uid, forbidden)
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            "INSERT INTO core_role_permission VALUES ('PLATFORM_ADMIN','pm.feed.control')"
        ),
    )
    assert db.write(path, permissions.seed_permissions)
    assert not db.write(path, permissions.seed_permissions)
    assert scalar(path, "SELECT count(*) FROM core_audit_event WHERE action='role.seed'") == 2
    problem(admin.get(ME), 401, "SESSION_EXPIRED")
    assert reader.get(ME).status_code == 200
    assert "pm.model.activate" not in reader.get(ME).json()["permissions"]


def test_grants_revoke_mixed_scopes_and_session_invalidation(env):
    _, path, _ = env
    admin, reviewer = signed(env), signed(env, REVIEWER)
    user = account(admin, REVIEWER)
    groups = admin.get(USERS).json()["groups"]
    north, south = (g["id"] for g in groups)
    target = f"{USERS}/{user['id']}/role-assignments"
    grant = {"role_code": "PM_PLANNER", "asset_group_id": north}
    problem(issue(admin, "POST", target, {"role_code": "UNKNOWN"}, 1), 422, "VALIDATION_FAILED")
    problem(issue(admin, "POST", target, {"role_code": "PM_PLANNER"}, 1), 422, "VALIDATION_FAILED")
    problem(
        issue(admin, "POST", target, {**grant, "role_code": "PLATFORM_ADMIN"}, 1),
        422,
        "VALIDATION_FAILED",
    )
    problem(issue(admin, "POST", target, {**grant, "asset_group_id": "bad"}, 1), 404, "NOT_FOUND")
    problem(issue(admin, "POST", USERS + "/bad/role-assignments", grant, 1), 404, "NOT_FOUND")
    result = issue(admin, "POST", target, grant, 1, "assign")
    assert result.status_code == 201 and result.json()["version"] == 2
    assert issue(admin, "POST", target, grant, 1, "assign").json() == result.json()
    problem(issue(admin, "POST", target, grant, 2), 409, "INVALID_TRANSITION")
    problem(
        issue(admin, "POST", target, {**grant, "asset_group_id": south}, 1, "assign"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    problem(reviewer.get(ME), 401, "SESSION_EXPIRED")
    reviewer = signed(env, REVIEWER)
    view = reviewer.get(ME).json()
    scopes = view["scopes"]
    assert set(scopes["pm.asset.read"]) == {north, south}
    assert scopes["pm.action.approve"] == [north]
    assert {group["id"] for group in view["groups"]} == {north, south}
    assert {group["code"] for group in view["groups"]} == {"FLEET-NORTH", "FLEET-SOUTH"}
    with db.connect(path) as c:
        uid = user["id"]
        permissions.require_run(c, uid, [north])
        permissions.require_run(c, uid, [north], reset=True)
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            permissions.require_run(c, uid, [north, south], reset=True)
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            permissions.require(c, uid, "pm.action.approve").require_all([south])
    grant_id = next(a["id"] for a in result.json()["assignments"] if a["role_code"] == "PM_PLANNER")
    target = f"{API}/admin/role-assignments/{grant_id}/revoke"
    for body in [{}, {"reason": "   "}]:
        problem(issue(admin, "POST", target, body, 2), 422, "REASON_REQUIRED")
    reason = {"reason": " End of rotation "}
    revoked = issue(admin, "POST", target, reason, 2, "revoke")
    assert revoked.status_code == 200 and revoked.json()["version"] == 3
    assert issue(admin, "POST", target, reason, 2, "revoke").json() == revoked.json()
    problem(
        issue(admin, "POST", target, {"reason": "other"}, 2, "revoke"), 409, "IDEMPOTENCY_MISMATCH"
    )
    problem(issue(admin, "POST", target.replace(grant_id, "bad"), reason, 3), 404, "NOT_FOUND")
    problem(reviewer.get(ME), 401, "SESSION_EXPIRED")
    assert (
        scalar(path, "SELECT revoke_reason FROM core_role_assignment WHERE id=?", grant_id)
        == "End of rotation"
    )


def test_sql_scope_precedes_aggregate_filtered_history_and_snapshot_visibility(env):
    _, path, _ = env
    admin = signed(env)
    user = account(admin, REVIEWER)
    groups = admin.get(USERS).json()["groups"]
    north, south = (g["id"] for g in groups)
    assignment = next(a["id"] for a in user["assignments"] if a["asset_group_id"] == south)
    revoke = f"{API}/admin/role-assignments/{assignment}/revoke"
    assert issue(admin, "POST", revoke, {"reason": "North only"}, 1).status_code == 200
    reviewer, auditor, planner = signed(env, REVIEWER), signed(env, AUDITOR), signed(env, PLANNER)
    planner_id = planner.get(ME).json()["user"]["id"]
    ctx = history.Actor(planner_id, ("PM_PLANNER",), 1780000000000, "corr1", "127.0.0.1")

    def events(c):
        c.exec_driver_sql("INSERT INTO pm_site VALUES('S','S','Sample','Asia/Kolkata')")
        c.exec_driver_sql(
            "INSERT INTO pm_reporting_group(id,code,name,site_id) VALUES ('R','R','Report','S')"
        )
        c.exec_driver_sql("INSERT INTO pm_equipment_type VALUES ('T','T','Test')")
        c.exec_driver_sql(
            """INSERT INTO pm_asset(id,tag,name,asset_group_id,site_id,equipment_type_id,
                reporting_group_id,asset_class,operational_importance)
                VALUES('private','P','Private',?,'S','T','R','vehicle',1)""",
            (south,),
        )
        allowed = permissions.require(c, planner_id, "pm.schedule.confirm")
        history.record(
            c, ctx, "action.approve", "job", "J", group=north, after={"asset_id": "A"}, notify=True
        )
        history.record_groups(
            c,
            ctx,
            allowed,
            "job.reschedule",
            "job",
            "J",
            {
                north: ({"date": "June 9"}, {"date": "June 11", "asset_id": "A"}),
                south: ({"date": "June 8"}, {"asset_id": "private"}),
            },
            reason="Kit arrival",
            require_reason=True,
        )

    db.write(path, events)
    with db.connect(path) as c:
        reader = permissions.require(c, user["id"], "pm.asset.read")
        assert permissions.asset_ids(c, reader) == []
        for hidden in ("private", "unknown"):
            with pytest.raises(Problem, match="NOT_FOUND"):
                permissions.require_asset(c, reader, hidden)
        assert permissions.outside_constraint(True) == "A constraint outside your scope applies."
        assert permissions.outside_constraint(False) is None
    result = reviewer.get(HISTORY, params={"job": "J", "asset": "A", "limit": 1}).json()
    assert result["total"] == 2
    item = result["items"][0]
    assert item["previous"]["date"] == "June 9"
    assert item["new"]["date"] == "June 11"
    assert item["reason"] == "Kit arrival"
    assert item["new"]["actor_roles"] == ["PM_PLANNER"]
    again = reviewer.get(HISTORY, params={"cursor": result["next_cursor"], "actor": PLANNER}).json()
    assert again["items"][0]["action"] == "action.approve"
    assert again["next_cursor"] is None
    assert reviewer.get(HISTORY, params={"asset": "private"}).json()["total"] == 0
    assert reviewer.get(HISTORY, params={"action": "reschedule"}).json()["total"] == 1
    assert (
        auditor.get(AUDIT, params={"action": "reschedule", "actor": planner_id}).json()["total"]
        == 2
    )
    assert "private" not in reviewer.get(HISTORY).text
    for sql in ["DELETE FROM core_audit_event", "UPDATE core_audit_event SET reason='bad'"]:
        with pytest.raises(IntegrityError):
            db.write(path, lambda c, statement=sql: c.exec_driver_sql(statement))


def test_settings_invalid_stale_replay_and_injected_audit_failure(env):
    _, path, _ = env
    client = signed(env)
    initial = client.get(SETTINGS)
    assert initial.json()["value"] == DEFAULT.model_dump()
    assert initial.headers["ETag"] == '"1"'
    unknown = API + "/admin/settings/reserved"
    problem(client.get(unknown), 404, "NOT_FOUND")
    body = {"value": {**DEFAULT.model_dump(), "high": 13}, "reason": "Testing"}
    problem(issue(client, "PUT", unknown, body, 1), 404, "NOT_FOUND")
    for invalid in [0, 8, 16, "14", False]:
        problem(
            issue(
                client, "PUT", SETTINGS, {**body, "value": {**body["value"], "high": invalid}}, 1
            ),
            422,
            "VALIDATION_FAILED",
        )
    problem(issue(client, "PUT", SETTINGS, {**body, "reason": " "}, 1), 422, "REASON_REQUIRED")
    problem(issue(client, "PUT", SETTINGS, body), 409, "VERSION_CONFLICT")
    baseline = scalar(path, "SELECT count(*) FROM core_change_event")
    db.write(
        path,
        lambda c: c.exec_driver_sql("""
        CREATE TRIGGER reject_audit BEFORE INSERT ON core_audit_event
        WHEN NEW.action='setting.update' BEGIN SELECT RAISE(ABORT, 'deliberate'); END"""),
    )
    failed = issue(client, "PUT", SETTINGS, body, 1, "setting")
    problem(failed, 500, "INTERNAL_ERROR")
    assert "deliberate" not in failed.text
    assert client.get(SETTINGS).json() == initial.json()
    assert scalar(path, "SELECT count(*) FROM core_change_event") == baseline
    assert scalar(path, "SELECT count(*) FROM core_idempotency") == 0
    db.write(path, lambda c: c.exec_driver_sql("DROP TRIGGER reject_audit"))
    accepted = issue(client, "PUT", SETTINGS, body, 1, "setting")
    assert accepted.status_code == 200 and accepted.headers["ETag"] == '"2"'
    assert issue(client, "PUT", SETTINGS, body, 1, "setting").json() == accepted.json()
    problem(
        issue(client, "PUT", SETTINGS, {**body, "reason": "other"}, 1, "setting"),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    problem(issue(client, "PUT", SETTINGS, body, 1), 409, "VERSION_CONFLICT")
    assert scalar(path, "SELECT count(*) FROM core_change_event") == baseline + 1
    assert scalar(path, "SELECT count(*) FROM core_audit_event WHERE action='setting.update'") == 1


@pytest.mark.parametrize("mutation", ["setting", "user", "grant", "revoke", "create"])
def test_concurrent_admin_commands_have_one_effect(env, mutation):
    _, path, _ = env
    left, right = signed(env), signed(env)
    target = account(left, REVIEWER)
    user = USERS + "/" + target["id"]
    grant = target["assignments"][0]
    method, route, body, action = {
        "setting": (
            "PUT",
            SETTINGS,
            {"value": DEFAULT.model_dump(), "reason": "Test"},
            "setting.update",
        ),
        "user": ("PATCH", user, {"display_name": "Changed"}, "user.update"),
        "grant": (
            "POST",
            user + "/role-assignments",
            {"role_code": "SECURITY_AUDITOR"},
            "role.grant",
        ),
        "revoke": (
            "POST",
            API + "/admin/role-assignments/" + grant["id"] + "/revoke",
            {"reason": "Test"},
            "role.revoke",
        ),
        "create": (
            "POST",
            USERS,
            {"username": "created", "display_name": "New", "password": secrets.token_urlsafe()},
            "user.create",
        ),
    }[mutation]
    count = "SELECT count(*) FROM core_audit_event WHERE action=?"
    before = scalar(path, count, action)
    barrier = Barrier(2)

    def send(client):
        barrier.wait(timeout=15)
        return issue(client, method, route, body, 1).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(send, [left, right]))
    assert codes[0] in {200, 201} and codes[1] == 409
    assert scalar(path, count, action) == before + 1


def test_security_events_correlated_without_credentials(env, monkeypatch):
    _, path, _ = env
    events = []
    monkeypatch.setattr(logs, "event", lambda event, **fields: events.append([event, fields]))
    admin = signed(env)
    bad = secrets.token_urlsafe()
    for _ in range(5):
        TestClient(env[0]).post(LOGIN, json={"username": "nobody", "password": bad})
    admin.get(AUDIT)
    user = account(admin, REVIEWER)
    issue(
        admin,
        "POST",
        USERS + "/" + user["id"] + "/role-assignments",
        {"role_code": "SECURITY_AUDITOR"},
        1,
    )
    with db.connect(path) as c:
        rows = [dict(x) for x in c.exec_driver_sql("SELECT * FROM core_audit_event").mappings()]
        with pytest.raises(ValueError, match="Credential field"):
            history.record(
                c, history.system(), "bad", "user", "bad", after={"nested": {"password": bad}}
            )
    for event in ["auth.failed", "auth.lockout", "access.denied", "role.grant"]:
        recorded = next(fields for kind, fields in events if kind == event)
        assert any(
            row["correlation_id"] == recorded["correlation_id"] and row["action"] == event
            for row in rows
        )
    combined = json.dumps([events, rows])
    for secret in [
        bad,
        admin.headers["X-CSRF-Token"],
        admin.cookies.get(auth.COOKIE),
        *env[2].values(),
    ]:
        assert secret not in combined


def test_technician_write_scope_requires_both_group_and_current_assignment(env):
    """Exercise authorization on a real FK chain before P7 owns the completion UI."""
    _, path, _ = env
    session = signed(env, "pm_technician")
    assert session.get(ME).json()["user"]["version"] == 1

    def exercise(c):
        users = dict(c.exec_driver_sql("SELECT username,id FROM core_user").all())
        groups = dict(c.exec_driver_sql("SELECT code,id FROM pm_asset_group").all())
        technician = users["pm_technician"]
        planner = users[PLANNER]
        north = groups["FLEET-NORTH"]
        south = groups["FLEET-SOUTH"]
        c.exec_driver_sql("INSERT INTO pm_site VALUES ('S','S','Site','Asia/Kolkata')")
        c.exec_driver_sql(
            "INSERT INTO pm_reporting_group(id,code,name,site_id) VALUES ('R','R','Region','S')"
        )
        c.exec_driver_sql("INSERT INTO pm_equipment_type VALUES ('E','E','Truck')")
        c.exec_driver_sql(
            """INSERT INTO pm_asset(id,tag,name,asset_group_id,site_id,
            equipment_type_id,reporting_group_id,asset_class,operational_importance)
            VALUES ('A','A','Truck',?,'S','E','R','vehicle',1)""",
            (north,),
        )
        c.exec_driver_sql("INSERT INTO pm_component_type VALUES ('T','T','Pump')")
        c.exec_driver_sql(
            "INSERT INTO pm_component(id,asset_id,component_type_id,name) VALUES ('C','A','T','Pump')"
        )
        c.exec_driver_sql(
            """INSERT INTO core_import_batch(id,kind,file_name,sha256,accepted_count,
            rejected_count,problems_json,imported_by,imported_at)
            VALUES('B','pm_site','site.csv','digest',1,0,'[]',?,1)""",
            (planner,),
        )
        c.exec_driver_sql("""INSERT INTO pm_local_record(id,external_ref,reporting_group_id,
            component_id,kind,body,occurred_at,visible_at,import_batch_id)
            VALUES('L','ref','R','C','warning','Sample',1,1,'B')""")
        c.exec_driver_sql("""INSERT INTO pm_alert(id,asset_id,component_id,local_record_id,urgency,
            urgency_score,urgency_reasons_json,first_identified_at,visible_at)
            VALUES('W','A','C','L','medium',10,'[]',1,1)""")
        c.exec_driver_sql("""INSERT INTO pm_action_option(id,name,duration_min,interruption_min,
            implications,usual_parts_json,usual_skills_json) VALUES('O','Inspect',60,60,'','[]','[]')""")
        c.exec_driver_sql("""INSERT INTO pm_recommendation(id,alert_id,version_no,what_changed_json,
            evidence_gaps_json,action_option_id,alternatives_json,timing_reason,created_at)
            VALUES('REC','W',1,'{}','[]','O','[]','Sample',1)""")
        c.exec_driver_sql(
            """INSERT INTO pm_action_decision(id,recommendation_id,action_option_id,
            is_override,snapshot_json,decided_by,decided_at) VALUES('D','REC','O',0,'{}',?,1)""",
            (planner,),
        )
        c.exec_driver_sql(
            """INSERT INTO pm_job(id,code,asset_id,component_id,alert_id,
            action_decision_id,owner_user_id,duration_min) VALUES('J','J','A','C','W','D',?,60)""",
            (planner,),
        )
        assignment = permissions.require(c, technician, "pm.job.execute")
        with pytest.raises(Problem, match="NOT_ASSIGNED"):
            permissions.require_assignment(c, assignment, "J")
        c.exec_driver_sql("UPDATE pm_job SET technician_user_id=? WHERE id='J'", (technician,))
        permissions.require_assignment(c, assignment, "J")
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            permissions.require_assignment(c, permissions.require(c, planner, "pm.asset.read"), "J")
        ctx = history.system()
        grant_id = c.exec_driver_sql(
            "SELECT id FROM core_role_assignment WHERE user_id=? AND asset_group_id=?",
            (technician, north),
        ).scalar_one()
        permissions.revoke_assignment(c, ctx, grant_id, "Scope change")
        assignment = permissions.require(c, technician, "pm.job.execute")
        assert assignment.groups == {south}
        for key in ("J", "missing"):
            with pytest.raises(Problem, match="NOT_FOUND"):
                permissions.require_assignment(c, assignment, key)
        assert not c.exec_driver_sql("PRAGMA foreign_key_check").all()

    db.write(path, exercise)
    problem(session.get(ME), 401, "SESSION_EXPIRED")


def test_qa_recover_seed_after_failed_publication(tmp_path, monkeypatch):
    """An interrupted credential publication must not strand seven active accounts."""
    import os

    from aimi.core import identity_accounts

    path = tmp_path / "instance.db"
    destination = tmp_path / "demo-accounts.txt"
    db.initialize(path)
    replace = os.replace

    def interrupted(source, target):
        if target == destination:
            raise PermissionError("Credential destination unavailable")
        replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(identity_accounts.os, "replace", interrupted)
        with pytest.raises(PermissionError):
            seed_accounts(path, destination)
    assert not destination.exists()
    seed_accounts(path, destination)
    assert destination.is_file()
    entries = dict(line.split("\t") for line in destination.read_text().splitlines())
    assert len(entries) == 7
    with db.connect(path) as c:
        rows = c.exec_driver_sql("SELECT username,password_hash FROM core_user").all()
        assert len(rows) == len(entries)
        assert all(auth.verify(encoded, entries[username]) for username, encoded in rows)
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM core_audit_event WHERE action='user.create'"
            ).scalar()
            == 7
        )


def test_qa_duplicate_csrf_header_is_ambiguous(env):
    client = signed(env)
    csrf = client.headers.pop("X-CSRF-Token")
    result = client.post(LOGOUT, headers=[("X-CSRF-Token", csrf), ("X-CSRF-Token", "stale")])
    problem(result, 403, "CSRF_FAILED")
    assert client.get(ME).status_code == 200


def test_qa_grant_checks_stored_role_kind(env):
    _, path, _ = env
    admin = signed(env)
    user = account(admin, REVIEWER)
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            "UPDATE core_role SET scope_kind='global' WHERE code='PM_PLANNER'"
        ),
    )
    result = issue(
        admin,
        "POST",
        f"{USERS}/{user['id']}/role-assignments",
        {"role_code": "PM_PLANNER", "asset_group_id": user["assignments"][0]["asset_group_id"]},
        1,
    )
    problem(result, 422, "VALIDATION_FAILED")
    assert account(admin, REVIEWER) == user


def test_qa_wrong_permission_cannot_list_assets(env):
    _, path, _ = env
    with db.connect(path) as c:
        uid = c.exec_driver_sql(
            "SELECT id FROM core_user WHERE username='ingest_service'"
        ).scalar_one()
        scope = permissions.require(c, uid, "pm.feed.run")
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            permissions.asset_ids(c, scope)


def test_qa_keyset_pages_and_filters(env):
    _, path, _ = env
    admin = signed(env)
    bad = admin.get(USERS, params={"cursor": "not a username"})
    problem(bad, 422, "VALIDATION_FAILED")
    cursor = None
    visible = []
    while True:
        params = {"limit": 2}
        if cursor is not None:
            params.update(cursor=cursor)
        response = admin.get(USERS, params=params).json()
        visible.extend(record["username"] for record in response["items"])
        assert response["total"] == 7
        cursor = response["next_cursor"]
        if cursor is None:
            break
        assert len(visible) <= 7
    assert visible == sorted(env[2])
    reader = signed(env, REVIEWER)
    group = admin.get(USERS).json()["groups"][0]["id"]
    actor = history.system()

    def add(c, name):
        history.record(
            c,
            actor,
            "schedule.changed",
            "booking",
            name,
            group=group,
            before={"asset_id": "old", "job_id": "prior"},
            after={"asset_id": "new", "job_id": "current"},
        )

    db.write(path, lambda c: [add(c, str(i)) for i in range(4)])
    filters = {"limit": 2, "action": "schedule", "asset": "new", "job": "current"}
    first = reader.get(HISTORY, params=filters).json()
    db.write(path, lambda c: add(c, "later"))
    second = reader.get(HISTORY, params={**filters, "cursor": first["next_cursor"]}).json()
    assert first["total"] == 4 and second["total"] == 5
    assert [item["object_id"] for item in first["items"] + second["items"]] == ["3", "2", "1", "0"]
    assert second["next_cursor"] is None


def test_decision_view_excludes_routine_activity_before_paging(env):
    _, path, _ = env
    reader = signed(env, REVIEWER)
    group = signed(env).get(USERS).json()["groups"][0]["id"]

    def add(c):
        for action, kind in [
            ("booking.confirm", "booking"),
            ("assessment.publish", "component"),
            ("job.completed", "job"),
            ("feed.pause", "feed"),
        ]:
            history.record(c, history.system(), action, kind, action, group=group)

    db.write(path, add)
    filters = {"limit": 1, "decisions_only": True}
    first = reader.get(HISTORY, params=filters).json()
    second = reader.get(HISTORY, params={**filters, "cursor": first["next_cursor"]}).json()
    assert first["total"] == second["total"] == 2
    assert [item["action"] for item in first["items"] + second["items"]] == [
        "job.completed", "booking.confirm",
    ]
    assert second["next_cursor"] is None
    assert reader.get(HISTORY).json()["total"] == 4


def test_qa_role_audit_failure_preserves_sessions_and_allows_retry(env):
    _, path, _ = env
    admin, reviewer = signed(env), signed(env, REVIEWER)
    user = account(admin, REVIEWER)
    target = USERS + "/" + user["id"] + "/role-assignments"
    body = {"role_code": "SECURITY_AUDITOR"}
    db.write(
        path,
        lambda c: c.exec_driver_sql("""
        CREATE TRIGGER fail_grant BEFORE INSERT ON core_audit_event
        WHEN NEW.action='role.grant' BEGIN SELECT RAISE(ABORT,'test'); END"""),
    )
    before = scalar(path, "SELECT count(*) FROM core_change_event")
    problem(issue(admin, "POST", target, body, 1, "grant"), 500, "INTERNAL_ERROR")
    assert reviewer.get(ME).status_code == 200
    assert account(admin, REVIEWER) == user
    assert scalar(path, "SELECT count(*) FROM core_change_event") == before
    db.write(path, lambda c: c.exec_driver_sql("DROP TRIGGER fail_grant"))
    assert issue(admin, "POST", target, body, 1, "grant").status_code == 201
    problem(reviewer.get(ME), 401, "SESSION_EXPIRED")
    assert signed(env, REVIEWER).get(AUDIT).status_code == 200


def test_qa_same_key_account_race_has_one_identity_and_one_audit(env):
    _, path, _ = env
    clients = [signed(env), signed(env)]
    gate = Barrier(2)
    data = {"username": "race", "display_name": "Concurrent", "password": secrets.token_urlsafe(18)}

    def submit(client):
        gate.wait(timeout=15)
        return issue(client, "POST", USERS, data, key="same-request")

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.map(submit, clients)
    assert left.status_code == right.status_code == 201
    assert left.json() == right.json()
    assert scalar(path, "SELECT count(*) FROM core_user WHERE username='RACE'") == 1
    assert (
        scalar(
            path,
            "SELECT count(*) FROM core_audit_event WHERE action='user.create' AND object_id=?",
            left.json()["id"],
        )
        == 1
    )
    problem(
        issue(clients[0], "POST", USERS, {**data, "username": "RACE"}), 409, "INVALID_TRANSITION"
    )


def test_qa_legacy_migration_seeds_missing_settings_only_with_p1(tmp_path):
    from aimi.cli.migrate import migrate, needs_refresh

    path = tmp_path / "v31.db"
    migrate(path)
    db.write(path, permissions.seed_permissions)
    assert scalar(path, "SELECT count(*) FROM core_setting") == 0
    with db.connect(path) as c:
        assert needs_refresh(c)
    migrate(path, seed_permissions=permissions.seed_permissions)
    assert scalar(path, "SELECT count(*) FROM core_setting WHERE key='urgency'") == 1
    with db.connect(path) as c:
        assert not needs_refresh(c)
    custom = DEFAULT.model_copy(update={"high": 13}).model_dump_json()
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            "UPDATE core_setting SET value_json=?,version=version+1 WHERE key='urgency'", (custom,)
        ),
    )
    migrate(path, seed_permissions=permissions.seed_permissions)
    assert scalar(path, "SELECT value_json FROM core_setting WHERE key='urgency'") == custom
    assert scalar(path, "SELECT count(*) FROM core_audit_event WHERE action='setting.seed'") == 1
