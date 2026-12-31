"""PM-F15 / DR-10. Real routes, principals and disposable SQLite, independent of endpoint decorators."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from uuid import uuid4

import pytest
import test_identity as accounts
import test_scheduling as cases
from aimi.core import auth, db, permissions
from aimi.core.clock import iso
from aimi.pm import master, planning
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

env = accounts.env
seeded = accounts.seeded
BASE = "/api/v1"
PM = BASE + "/pm"
ADMIN = "platform_admin"
REVIEW = "pm_reviewer"
AUDIT = "security_auditor"
PLAN = "pm_planner"
TECH = "pm_technician"
INGEST = "ingest_service"
LEADER = "pm_leader"
ALL = {ADMIN, REVIEW, AUDIT, PLAN, TECH, INGEST, LEADER}
READ = {PLAN, TECH, LEADER, REVIEW}
# Explicit expectations. A new endpoint or new resource cannot acquire coverage by
# simply trusting its own permission annotation or accepting a generic /pm prefix.
VARIANTS = {
    "master": [
        "sites",
        "fleets",
        "equipment_types",
        "groups",
        "reporting_groups",
        "assets",
        "component_types",
        "components",
        "signal_types",
        "signals",
        "conditions",
        "rules",
        "expected_bands",
        "thresholds",
    ],
    "planning": ["windows", "downtime", "minimums", "commitments"],
    "resources": ["parts", "skills", "stock", "deliveries", "crew"],
}


@dataclass(frozen=True)
class Case:
    method: str
    path: str
    roles: frozenset
    versioned: bool
    resource: str | None = None

    def url(self, target="missing"):
        return re.sub(
            r"\{(\w+)\}",
            lambda m: (
                self.resource if m[1] == "resource" else "999999" if m[1] == "seq" else target
            ),
            self.path,
        )

    @property
    def mutation(self):
        return self.method != "GET"

    @property
    def protected(self):
        return self.path not in ("/health", BASE + "/auth/login")


def register(method, roles, paths, base=PM):
    for path in paths.split():
        template = base + path
        variants = VARIANTS[path.split("/")[1]] if path.endswith("{resource}") else [None]
        for resource in variants:
            yield Case(
                method.removesuffix("*"), template, frozenset(roles), method.endswith("*"), resource
            )


def inventory():
    yield from register("GET", ALL, "/health", "")
    yield from register("POST", ALL, "/auth/login /auth/logout /auth/password", BASE)
    yield from register("GET", ALL, "/auth/me", BASE)
    yield from register("GET", {ADMIN}, "/admin/users /admin/settings/{key}", BASE)
    yield from register("GET", {AUDIT}, "/admin/audit", BASE)
    yield from register("POST", {ADMIN}, "/admin/users", BASE)
    yield from register("PATCH*", {ADMIN}, "/admin/users/{id}", BASE)
    yield from register("PUT*", {ADMIN}, "/admin/settings/{key}", BASE)
    yield from register(
        "POST*",
        {ADMIN},
        "/admin/users/{id}/role-assignments /admin/role-assignments/{id}/revoke",
        BASE,
    )
    yield from register(
        "GET",
        READ,
        """
      /alerts /alerts/{id} /alerts/{id}/recommendations /anomalies/{id}
      /assets /assets/{aid} /assets/{aid}/shared-stop-options /bookings
      /comparison-groups /comparison-groups/{id}/patterns /components/{cid}/forecasts
      /components/{cid}/history /components/{cid}/model-results /components/{cid}/subsystem-status
      /cost-assumptions /cost-comparisons /equipment-catalogue /feed/alert-completion
      /history /jobs /jobs/{jid} /plan-options /plan-options/{id}
      /profiles /readiness /readiness/projection /reporting-groups /reports/{id} /reports/{id}/file
      /resources/conflicts /resources/demand /reviews/forecasts /reviews/missed /reviews/warnings
      /schedule-evaluations /shared-findings /shared-findings/{id} /updates
    """,
    )
    yield from register("GET", READ | {ADMIN}, "/models /models/{id} /feed")
    yield from register("GET", {ADMIN}, "/master/{resource}")
    yield from register("GET", {PLAN, INGEST}, "/site-imports/{id}")
    yield from register(
        "GET",
        {PLAN},
        "/planning/{resource} /resources/{resource} /resources/allocations /runs/{id} /runs/{id}/events /runs/{id}/playback",
    )
    yield from register("GET", {INGEST}, "/feed/checkpoint")
    yield from register("GET", READ, "/live")
    yield from register("POST", {PLAN}, "/live/plan")
    yield from register("POST", {TECH}, "/live/work")
    yield from register("POST", {ADMIN}, "/master/{resource} /profiles /models/{id}/activate")
    yield from register("PATCH*", {ADMIN}, "/master/{resource}")
    yield from register("POST", READ, "/cost-comparisons /reports")
    yield from register(
        "POST",
        {PLAN, INGEST},
        "/readings /site-imports /assets/{aid}/availability /components/{cid}/subsystem-status",
    )
    yield from register("POST", {INGEST}, "/feed/next /feed/batches/{seq}/ack")
    yield from register("POST*", {ADMIN, PLAN}, "/feed/reset")
    yield from register(
        "POST*", {TECH}, "/jobs/{jid}/start /jobs/{jid}/complete /jobs/{jid}/completion-corrections"
    )
    yield from register(
        "POST",
        {PLAN},
        """
       /allocations/{id}/release /assets/{aid}/usage-plans /comparison-groups /cost-assumptions
       /independent-faults /jobs/{jid}/schedule-evaluations /plan-options /planning/{resource}
       /recommendations/{id}/decisions /resources/{resource} /reviews/{id}/corrections /runs
       /runs/{id}/scenarios /shared-findings /shared-stops
    """,
    )
    yield from register(
        "POST*",
        {PLAN},
        """
       /alerts/{id}/close /alerts/{id}/confirm-repair /bookings/{bid}/reschedule
       /feed/pause /feed/playback/refresh /feed/quick-assessment /feed/quick-assessment/repair
       /feed/start /jobs/{jid}/allocations
       /jobs/{jid}/booking /jobs/{jid}/outcome-overrides /plan-options/{id}/apply
       /plan-options/{id}/evaluate /runs/{id}/commands /runs/{id}/playback
       /scenarios/{id}/commands /shared-findings/{id}/follow-ups
    """,
    )
    yield from register(
        "PATCH*",
        {PLAN},
        "/alerts/{id} /jobs/{jid} /plan-options/{id} /planning/{resource} /resources/{resource}",
    )
    yield from register("PUT*", {PLAN}, "/feed/dataset /feed/demo-mode /feed/speed /feed/pause-points")


CASES = tuple(inventory())


def test_census_matches_actual_openapi(env):
    from typing import get_args

    assert set(VARIANTS["master"]) == set(master.RESOURCES)
    assert set(VARIANTS["planning"]) == set(get_args(planning.PlanningKind))
    assert set(VARIANTS["resources"]) == set(get_args(planning.SupplyKind))
    paths = env[0].openapi()["paths"]
    actual = {(method.upper(), path) for path, operations in paths.items() for method in operations}
    assert actual == {(case.method, case.path) for case in CASES}
    assert len({(case.method, case.url()) for case in CASES}) == len(CASES)
    assert set(permissions.MATRIX) == {name.upper() for name in ALL}
    for case in CASES:
        operation = paths[case.path][case.method.lower()]
        headers = {
            p["name"].lower() for p in operation.get("parameters", []) if p["in"] == "header"
        }
        assert case.versioned == ("if-match" in headers), case
        assert case.path == "/health" or case.path.startswith(BASE + "/")
        if case.protected and case.mutation:
            assert "x-csrf-token" in headers, case
            if "/auth/" not in case.path:
                assert "idempotency-key" in headers, case


def verify(response, status=None, code=None):
    key = (response.request.method, response.request.url.path, response.status_code)
    if status is not None:
        assert response.status_code == status, key
    assert response.headers["cache-control"] == "no-store", key
    assert response.headers["x-data-origin"] == "synthetic", key
    assert response.headers["x-correlation-id"]
    if response.status_code >= 400:
        assert response.status_code < 500, key
        assert response.headers["content-type"].startswith("application/problem+json"), key
        body = response.json()
        assert (
            body["status"] == response.status_code
            and body["correlation_id"] == response.headers["x-correlation-id"]
        )
        assert body["data_origin"] == "synthetic"
        if code:
            assert body["code"] == code, (key, body["code"])
        assert all(e["field"] and e["message"] for e in body["errors"])
        assert not any(
            leak in response.text for leak in ("Traceback", "SELECT *", "sqlalchemy", "C:\\Users")
        )
    elif response.headers["content-type"].startswith("application/json"):
        assert response.json()["data_origin"] == "synthetic", key
    return response


def headers(case):
    supplied = {"Idempotency-Key": str(uuid4())} if case.mutation else {}
    if case.versioned:
        supplied["If-Match"] = '"1"'
    return supplied


def challenge(client, case, *, bad_csrf=False, target="missing"):
    extras = headers(case)
    if bad_csrf:
        extras["X-CSRF-Token"] = "wrong"
    opts = {"headers": extras}
    if case.mutation and not case.path.endswith("/logout"):
        opts["json"] = {"unexpected_field": True}
        # Administrative reset has two valid grants. Exercise the complete-run
        # permission branch with a well-typed, nonexistent run. No reset is issued.
        if case.path.endswith("/feed/reset"):
            opts["json"] = {"confirm": False, "run_id": str(uuid4()), "expected_version": 1}
    if case.path.endswith(("/projection", "/demand")):
        opts["params"] = {"from": "2026-06-02", "to": "2026-06-03"}
    if case.path.endswith("/profiles") and not case.mutation:
        opts["params"] = {"component_id": target}
    return client.request(case.method, case.url(target), **opts)


def invalidate(path, client, expired):
    token = auth.digest(client.cookies.get(auth.COOKIE))
    assignment = "last_seen_at=1" if expired else "revoked_at=created_at"
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            f"UPDATE core_session SET {assignment} WHERE token_hash=?", (token,)
        ),
    )


def test_role_session_csrf_and_validation_matrix(env):
    app, path, _ = env
    db.write(path, cases.setup)
    # The full-run planner must cover the entire synthetic run. Narrowed grants
    # and hidden objects are exercised in their own independent fixture.
    cases.execute(
        env,
        "UPDATE pm_asset SET asset_group_id=(SELECT asset_group_id FROM pm_asset WHERE id='a') WHERE id='h'",
    )
    # One portal per identity across all requests. Each request authenticates
    # against a new connection to the same physical store.
    with ExitStack() as stack:
        principals = {name: stack.enter_context(accounts.signed(env, name)) for name in sorted(ALL)}
        guest = stack.enter_context(TestClient(app))
        expired = stack.enter_context(accounts.signed(env, PLAN))
        revoked = stack.enter_context(accounts.signed(env, ADMIN))
        invalidate(path, expired, True)
        invalidate(path, revoked, False)
        for case in CASES:
            if not case.protected:
                verify(challenge(guest, case), 422 if case.mutation else 200)
                continue
            for client in (guest, expired, revoked):
                verify(challenge(client, case), 401, "SESSION_EXPIRED")
            if case.mutation:
                actor = principals[min(case.roles)]
                verify(challenge(actor, case, bad_csrf=True), 403, "CSRF_FAILED")
            for name, client in principals.items():
                if case.path.endswith("/logout"):
                    # Valid logout revokes the session needed by the rest of the matrix.
                    continue
                response = challenge(client, case)
                if name not in case.roles:
                    verify(response, 403, "PERMISSION_DENIED")
                    continue
                verify(response)
                if case.path.endswith("/feed/reset"):
                    assert response.status_code in (404, 409, 422), case
                elif case.mutation:
                    assert response.status_code in (400, 422), (case, name, response.status_code)
                else:
                    assert response.status_code in (200, 404, 409, 422), (
                        case,
                        name,
                        response.status_code,
                    )
        for client in principals.values():
            verify(client.post(BASE + "/auth/logout"), 200)
            verify(client.get(BASE + "/auth/me"), 401, "SESSION_EXPIRED")


def exercise(path, principals, method, url, body, changed, version=None, status=201):
    """Identical-key create, distinct-key edit race, authorized and revoked replay."""
    left, right, revoked = principals
    key = str(uuid4())
    keys = [key, str(uuid4()) if version else key]

    def send(client, key, payload):
        return accounts.issue(client, method, url, payload, version, key)

    before = accounts.scalar(path, "SELECT count(*) FROM core_idempotency")
    with ThreadPoolExecutor(2) as pool:
        pending = [
            pool.submit(send, client, k, body)
            for client, k in zip((left, right), keys, strict=True)
        ]
        results = [future.result() for future in pending]
    winner = next((i for i, r in enumerate(results) if r.status_code == status), None)
    assert winner is not None, (url, [r.status_code for r in results], results[0].text[:300])
    accepted = verify(results[winner], status)
    if version:
        verify(results[1 - winner], 409, "VERSION_CONFLICT")
    else:
        assert verify(results[1 - winner], status).json() == accepted.json()
    chosen = keys[winner]
    replay = verify(send(left, chosen, body), status)
    assert replay.json() == accepted.json()
    assert replay.headers.get("ETag") == accepted.headers.get("ETag")
    verify(send(left, chosen, changed), 409, "IDEMPOTENCY_MISMATCH")
    verify(send(revoked, chosen, body), 401, "SESSION_EXPIRED")
    assert accounts.scalar(path, "SELECT count(*) FROM core_idempotency") == before + 1
    return accepted.json()


def actors(stack, env, role):
    clients = [stack.enter_context(accounts.signed(env, role)) for _ in range(3)]
    invalidate(env[1], clients[-1], False)
    return clients


def test_every_master_variant_replays_and_races(env):
    from test_assets import setup_equipment

    db.write(env[1], setup_equipment)
    ids = {}
    with ExitStack() as stack:
        clients = actors(stack, env, ADMIN)

        def command(kind, values, update):
            url = PM + "/master/" + kind
            original = {"values": values}
            modified = {"values": {**values, **update}}
            item = exercise(env[1], clients, "POST", url, original, modified)
            ids[kind] = item["id"]
            saved = exercise(
                env[1],
                clients,
                "PATCH",
                url,
                {"id": item["id"], "values": update},
                {"id": item["id"], **original},
                version=1,
                status=200,
            )
            assert saved["version"] == 2 and saved["values"].items() >= update.items()
            assert verify(clients[0].get(url), 200).json()["total"] >= 1
            assert (
                accounts.scalar(
                    env[1],
                    "SELECT count(*) FROM core_audit_event WHERE object_id=? AND action IN ('master.create','master.update')",
                    item["id"],
                )
                == 2
            )

        for resource in (
            "sites",
            "fleets",
            "equipment_types",
            "groups",
            "reporting_groups",
            "component_types",
            "signal_types",
            "conditions",
        ):
            values = {"code": "MTX", "name": "Route fixture"}
            if resource == "sites":
                values["timezone"] = "UTC"
            if resource == "reporting_groups":
                values["site_id"] = ids["sites"]
            if resource == "signal_types":
                values["unit"] = "bar"
            if resource == "conditions":
                values.update(match_json={"speed": 120}, priority=126)
            command(resource, values, {"name": "Revised fixture"})
        command(
            "assets",
            {
                "tag": "MTX-01",
                "name": "Test",
                "asset_group_id": ids["groups"],
                "site_id": ids["sites"],
                "fleet_id": ids["fleets"],
                "equipment_type_id": ids["equipment_types"],
                "reporting_group_id": ids["reporting_groups"],
                "asset_class": "land",
                "operational_importance": 2,
            },
            {"name": "Updated"},
        )
        command(
            "components",
            {
                "asset_id": ids["assets"],
                "component_type_id": ids["component_types"],
                "name": "Pump",
            },
            {"name": "Main pump"},
        )
        command(
            "signals",
            {
                "component_id": ids["components"],
                "signal_type_id": ids["signal_types"],
                "issue_group": "pressure",
            },
            {"issue_group": "line pressure"},
        )
        command(
            "rules", {"signal_type_id": ids["signal_types"], "max_age_min": 60}, {"max_age_min": 90}
        )
        refs = {
            "component_type_id": ids["component_types"],
            "signal_type_id": ids["signal_types"],
            "operating_condition_id": ids["conditions"],
        }
        command(
            "expected_bands",
            {**refs, "expected_low": 1, "expected_high": 10},
            {"expected_high": 11},
        )
        command(
            "thresholds",
            {**refs, "threshold": 13, "direction": "above", "lead_time_days": 1},
            {"threshold": 14},
        )
        assert set(ids) == set(VARIANTS["master"])


def test_planning_and_resource_variant_replays_and_races(env):
    db.write(env[1], cases.setup)
    group = accounts.scalar(env[1], "SELECT asset_group_id FROM pm_asset WHERE id='a'")
    cases.execute(env, "UPDATE pm_asset SET asset_group_id=? WHERE id='h'", group)
    visited = []
    with ExitStack() as stack:
        clients = actors(stack, env, PLAN)

        def command(kind, original, update):
            visited.append(kind)
            url = PM + ("/planning/" if kind in VARIANTS["planning"] else "/resources/") + kind
            item = exercise(env[1], clients, "POST", url, original, {**original, **update})
            key = {field: item[field] for field in planning.KEYS.get(kind, ("id",))}
            modified = {**key, **update}
            prior = {**key, **{field: item[field] for field in update}}
            saved = exercise(env[1], clients, "PATCH", url, modified, prior, version=1, status=200)
            assert saved["version"] == 2 and saved.items() >= modified.items()
            assert verify(clients[0].get(url), 200).json()["total"] >= 1
            return item.get("id")

        interval = {
            "asset_id": "a",
            "start_at": iso(cases.LAST),
            "end_at": iso(cases.LAST + cases.H),
        }
        command("windows", {**interval, "note": "Initial"}, {"note": "Changed"})
        command("downtime", {**interval, "reason": "Initial"}, {"reason": "Changed"})
        command(
            "commitments",
            {**interval, "asset_group_id": group, "required_assets": 1, "name": "Initial"},
            {"name": "Changed"},
        )
        command(
            "minimums",
            {"asset_group_id": group, "min_available": 1, "from_date": "2026-06-05"},
            {"min_available": 0},
        )
        part = command("parts", {"code": "MTX", "name": "Initial"}, {"name": "New part"})
        skill = command("skills", {"code": "MTX", "name": "Initial"}, {"name": "New skill"})
        command(
            "deliveries",
            {"part_id": part, "site_id": "s", "quantity": 1, "expected_date": "2026-06-06"},
            {"quantity": 2},
        )
        command(
            "crew",
            {"site_id": "s", "skill_id": skill, "capacity_date": "2026-06-05", "capacity_min": 120},
            {"capacity_min": 180},
        )
        command("stock", {"site_id": "s", "part_id": part, "on_hand": 2}, {"on_hand": 3})
        assert set(visited) == set(VARIANTS["planning"] + VARIANTS["resources"])


def public_problem(client, url):
    data = verify(client.get(PM + url), 404, "NOT_FOUND").json()
    return {k: v for k, v in data.items() if k != "correlation_id"}


def test_innermost_scope_and_mixed_role_commands(env):
    """Reviewer everywhere, planner in North only, no grant on the sentinel group."""
    db.write(env[1], cases.setup)
    group = accounts.scalar(env[1], "SELECT asset_group_id FROM pm_asset WHERE id='a'")
    south = accounts.scalar(env[1], "SELECT asset_group_id FROM pm_asset WHERE id='b'")
    with ExitStack() as stack:
        admin = stack.enter_context(accounts.signed(env))
        old = stack.enter_context(accounts.signed(env, REVIEW))
        uid = old.get(accounts.ME).json()["user"]["id"]
        assignments = f"{accounts.USERS}/{uid}/role-assignments"
        grant = {"role_code": "PM_PLANNER", "asset_group_id": group}
        account = verify(accounts.issue(admin, "POST", assignments, grant, 1), 201).json()
        verify(old.get(accounts.ME), 401, "SESSION_EXPIRED")
        reader = stack.enter_context(accounts.signed(env, REVIEW))
        scopes = reader.get(accounts.ME).json()["scopes"]
        assert set(scopes["pm.asset.read"]) == {group, south}
        assert scopes["pm.plan.edit"] == [group]
        page = verify(reader.get(PM + "/assets?limit=1"), 200).json()
        assert page["total"] == 2 and page["next_cursor"]
        more = verify(
            reader.get(PM + "/assets", params={"limit": 1, "cursor": page["next_cursor"]}), 200
        ).json()
        assert more["total"] == 2 and more["next_cursor"] is None
        assert {page["items"][0]["id"], more["items"][0]["id"]} == {"a", "b"}
        for route in (
            "/assets",
            "/readiness",
            "/resources/demand?from=2026-06-01&to=2026-06-08",
            "/resources/conflicts",
            "/history",
        ):
            response = verify(reader.get(PM + route), 200)
            assert not any(
                term in response.text
                for term in ("M-h", "al-hidden", "status-h", "rec-hidden", "f-hidden")
            )
        for route, target in (
            ("/assets/{}", "h"),
            ("/assets/{}/shared-stop-options", "h"),
            ("/alerts/{}", "al-hidden"),
            ("/alerts/{}/recommendations", "al-hidden"),
            ("/anomalies/{}", "an-hidden"),
            ("/components/{}/forecasts", "hidden"),
            ("/components/{}/history", "hidden"),
            ("/components/{}/model-results", "hidden"),
            ("/jobs/{}", "hidden"),
            ("/profiles?component_id={}", "hidden"),
            ("/resources/conflicts?asset_group_id={}", "hidden"),
            ("/plan-options?asset_group_id={}", "hidden"),
        ):
            assert public_problem(reader, route.format(target)) == public_problem(
                reader, route.format("missing")
            )
        payload = {
            "name": "Scope test",
            "asset_group_id": group,
            "from_date": "2026-06-01",
            "to_date": "2026-06-06",
            "changes": [
                {
                    "kind": "minimum",
                    "from_date": "2026-06-01",
                    "to_date": "2026-06-04",
                    "min_available": 0,
                }
            ],
        }
        route = PM + "/plan-options"
        verify(
            accounts.issue(reader, "POST", route, {**payload, "asset_group_id": south}),
            404,
            "NOT_FOUND",
        )
        key = str(uuid4())
        created = verify(accounts.issue(reader, "POST", route, payload, key=key), 201).json()
        verify(accounts.issue(reader, "POST", route, payload, key=key), 201)
        assignment = next(r for r in account["assignments"] if r["role_code"] == "PM_PLANNER")
        revoke = f"{BASE}/admin/role-assignments/{assignment['id']}/revoke"
        verify(
            accounts.issue(
                admin,
                "POST",
                revoke,
                {"reason": "End temporary planning grant"},
                account["version"],
            ),
            200,
        )
        verify(accounts.issue(reader, "POST", route, payload, key=key), 401, "SESSION_EXPIRED")
        reconnected = stack.enter_context(accounts.signed(env, REVIEW))
        verify(
            accounts.issue(reconnected, "POST", route, payload, key=key), 403, "PERMISSION_DENIED"
        )
        assert verify(reconnected.get(route + "/" + created["id"]), 200).json()["version"] == 1
        assert accounts.scalar(env[1], "SELECT count(*) FROM pm_plan_option") == 1


def test_synthetic_constraint_and_no_history_from_failed_edits(env):
    db.write(env[1], cases.setup)
    with pytest.raises(IntegrityError):
        cases.execute(env, "UPDATE pm_asset SET data_origin='external' WHERE id='a'")
    assert accounts.scalar(env[1], "SELECT data_origin FROM pm_asset WHERE id='a'") == "synthetic"
    with accounts.signed(env, PLAN) as client:
        url = PM + "/planning/windows"
        original = {
            "asset_id": "a",
            "start_at": "2026-06-07T10:00:00+05:30",
            "end_at": "2026-06-07T11:00:00+05:30",
        }
        for fields in ({"start_at": "2026-06-07T10:00:00"}, {"end_at": True}, {"extra": 1}):
            response = verify(
                accounts.issue(client, "POST", url, {**original, **fields}),
                422,
                "VALIDATION_FAILED",
            )
            assert response.json()["errors"]
        created = verify(accounts.issue(client, "POST", url, original), 201)
        assert created.headers["ETag"] == '"1"'
        assert created.json()["start_at"] == "2026-06-07T04:30:00.000Z"
        verify(
            accounts.issue(client, "PATCH", url, {"id": created.json()["id"], "note": "stale"}, 10),
            409,
            "VERSION_CONFLICT",
        )
        assert (
            accounts.scalar(
                env[1],
                "SELECT count(*) FROM core_audit_event WHERE object_id=?",
                created.json()["id"],
            )
            == 1
        )


def test_planner_races_and_scoped_booking_history(env):
    from test_operations import INPUT

    db.write(env[1], cases.setup)
    path = env[1]
    group = accounts.scalar(path, "SELECT asset_group_id FROM pm_asset WHERE id='a'")
    cases.execute(env, "DELETE FROM pm_downtime")
    with ExitStack() as stack:
        clients = actors(stack, env, PLAN)
        planner = clients[0]
        reader = stack.enter_context(accounts.signed(env, REVIEW))
        assumption = {**INPUT, "group_id": group, "equipment_type_id": "t"}
        saved = exercise(
            path,
            clients,
            "POST",
            PM + "/cost-assumptions",
            assumption,
            {**assumption, "reason": "Change"},
        )
        cases.success(cases.write(planner, cases.BOOK, cases.choose(planner), 1))
        period = {"from_date": "2026-06-01", "to_date": "2026-06-06"}
        costs = {**period, "asset_ids": ["a"], "assumption_set_id": saved["id"], "save": True}
        exercise(
            path,
            clients,
            "POST",
            PM + "/cost-comparisons",
            costs,
            {**costs, "to_date": "2026-06-07"},
            status=200,
        )
        base = {
            "name": "Approved option",
            "asset_group_id": group,
            **period,
            "assumption_ids": [saved["id"]],
            "changes": [{"kind": "job_date", "job_id": "j", "candidate_id": "w1"}],
        }
        created = exercise(
            path, clients, "POST", PM + "/plan-options", base, {**base, "name": "Other name"}
        )
        route = PM + "/plan-options/" + created["id"]
        exercise(path, clients, "PATCH", route, {"name": "Updated"}, {"name": "Changed"}, 1, 200)
        compared = exercise(
            path, clients, "POST", route + "/evaluate", {}, {"expected_version": 2}, 2, 200
        )
        assert (
            compared["result"]["approved"]["cost_minor"]
            == compared["result"]["proposed"]["cost_minor"]
        )
        apply = {"approved_job_ids": ["j"], "reason": "Crew available earlier"}
        exercise(
            path,
            clients,
            "POST",
            route + "/apply",
            apply,
            {**apply, "reason": "Another choice"},
            3,
            200,
        )
        history = verify(reader.get(PM + "/history?job=j"), 200).json()
        event = next(r for r in history["items"] if r["action"] == "booking.reschedule")
        assert event["actor"] == PLAN and event["reason"] == apply["reason"]
        assert event["previous"]["start_at"] == iso(cases.SECOND)
        assert event["new"]["start_at"] == iso(cases.FIRST)
        assert "al-hidden" not in json.dumps(history)
        assert accounts.scalar(path, "SELECT count(*) FROM pm_booking_revision") == 2
        booking = history["items"]
        booking_id = next(r["object_id"] for r in booking if r["action"] == "booking.reschedule")
        move = {**cases.choose(planner), "reason": "Return to original workshop date"}
        rebooked = exercise(
            path,
            clients,
            "POST",
            PM + "/bookings/" + booking_id + "/reschedule",
            move,
            {**move, "reason": "Different"},
            2,
            200,
        )
        allocation = next(r for r in rebooked["allocations"] if r["kind"] == "part")
        exercise(
            path,
            clients,
            "POST",
            PM + "/allocations/" + allocation["id"] + "/release",
            {"reason": "Longer lead time"},
            {"reason": "Different"},
            status=200,
        )
        assert (
            accounts.scalar(path, "SELECT review_required FROM pm_booking WHERE id=?", booking_id)
            == 1
        )
        assert (
            accounts.scalar(path, "SELECT count(*) FROM core_audit_event WHERE action='plan.apply'")
            == 1
        )


def test_pm_f15_a1_assignment_and_finding_replay(env, monkeypatch):
    import test_alerts as scenario
    from aimi.core import history
    from aimi.pm import alerts
    from test_jobs import DONE, END

    path = env[1]
    pump = scenario.setup(env, monkeypatch)
    scenario.driver(path, pump, [1.5, 2.3, 2.3, 2.3, 2.3])
    south = accounts.scalar(path, "SELECT id FROM pm_asset_group WHERE code='FLEET-SOUTH'")
    assignment = accounts.scalar(
        path,
        """SELECT id FROM core_role_assignment WHERE role_code='PM_TECHNICIAN'
           AND asset_group_id=? AND revoked_at IS NULL""",
        south,
    )
    db.write(
        path,
        lambda c: permissions.revoke_assignment(
            c, history.system(), assignment, "Restrict the assigned technician to North"
        ),
    )
    with ExitStack() as stack:
        planners = actors(stack, env, PLAN)
        technicians = actors(stack, env, TECH)
        aid = verify(planners[0].get(PM + "/alerts"), 200).json()["items"][0]["id"]
        endpoint = PM + "/alerts/" + aid
        alert = verify(planners[0].get(endpoint), 200).json()
        exercise(
            path,
            planners,
            "PATCH",
            endpoint,
            {"state": "acknowledged"},
            {"next_action": "Inspect"},
            alert["version"],
            200,
        )
        recommendation = alert["recommendations"][0]
        body = {
            "owner_user_id": scenario.staff(path, PLAN),
            "action_option_id": recommendation["action_option_id"],
        }
        result = exercise(
            path,
            planners,
            "POST",
            PM + "/recommendations/" + recommendation["id"] + "/decisions",
            body,
            {**body, "reason": "Changed"},
        )
        db.write(path, lambda c: alerts.booking(c, aid, history.system(), scenario.AT))
        job = PM + "/jobs/" + result["job_id"]
        original = verify(technicians[0].get(job), 200).json()
        verify(
            accounts.issue(technicians[0], "POST", job + "/start", {}, original["version"]),
            403,
            "NOT_ASSIGNED",
        )
        assign = {"technician_user_id": scenario.staff(path, TECH)}
        assigned = exercise(
            path,
            planners,
            "PATCH",
            job,
            assign,
            {"technician_user_id": None},
            original["version"],
            200,
        )
        started = exercise(
            path,
            technicians,
            "POST",
            job + "/start",
            {"started_at": iso(scenario.AT)},
            {},
            assigned["version"],
            200,
        )
        scenario.tick(path, END)
        done = exercise(
            path,
            technicians,
            "POST",
            job + "/complete",
            DONE,
            {**DONE, "work_performed": "Different"},
            started["version"],
            200,
        )
        assert done["completions"][0]["finding"] == DONE["finding"]
        assert accounts.scalar(path, "SELECT count(*) FROM pm_job_completion") == 1
        tech = technicians[0]
        assert verify(tech.get(PM + "/assets"), 200).json()["total"] == 10
        for route in ("/assets", "/reporting-groups", "/readiness", "/jobs", "/history"):
            response = verify(tech.get(PM + route), 200)
            assert not any(value in response.text for value in (south, "LV-11", "LV-12"))
        hidden = accounts.scalar(path, "SELECT id FROM pm_asset WHERE tag='LV-11'")
        assert public_problem(tech, "/assets/" + hidden) == public_problem(tech, "/assets/missing")
        warnings = verify(planners[0].get(PM + "/reviews/warnings"), 200).json()
        review = next(item for item in warnings["items"] if item["alert_id"] == aid)
        correction = {"warning_result": "different_or_absent", "reason": "Independent review"}
        exercise(
            path,
            planners,
            "POST",
            PM + "/reviews/" + review["review_id"] + "/corrections",
            correction,
            {**correction, "reason": "Different"},
        )
        fault = {
            "component_id": pump["component_id"],
            "description": "Unrelated leak",
            "occurred_at": iso(END),
        }
        issue = exercise(
            path,
            planners,
            "POST",
            PM + "/independent-faults",
            fault,
            {**fault, "description": "Updated"},
        )
        assert issue["prior_alert_id"] == aid
        group = {
            "name": "Similar pumps",
            "group_ids": [pump["asset_group_id"]],
            "component_type_id": pump["type_id"],
            "from_date": "2026-06-01",
            "to_date": "2026-06-01",
        }
        exercise(
            path,
            planners,
            "POST",
            PM + "/comparison-groups",
            group,
            {**group, "name": "Another group"},
        )
        amendment = {
            **DONE,
            "supersedes_id": done["completions"][0]["id"],
            "correction_reason": "Completed record reviewed",
            "finding_detail": "Confirmed by inspection",
        }
        corrected = exercise(
            path,
            technicians,
            "POST",
            job + "/completion-corrections",
            amendment,
            {**amendment, "correction_reason": "Different"},
            done["version"],
            200,
        )
        assert corrected["completions"][0]["supersedes_id"] == done["completions"][0]["id"]
        run_id = accounts.scalar(path, "SELECT id FROM demo_run")
        records = verify(planners[0].get(PM + "/runs/" + run_id + "/events"), 200).json()
        assert any(
            r["kind"] == "work.completed"
            and r["object_id"] == result["job_id"]
            and r["actor_id"] == assign["technician_user_id"]
            for r in records["items"]
        )
        assert (
            accounts.scalar(
                path, "SELECT count(*) FROM core_audit_event WHERE action='job.completed'"
            )
            == 1
        )
