"""P2 catalogue dry run, publication, access control and immutability."""

import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import pytest
from aimi.api import create_app
from aimi.core import db, history, identity, permissions
from aimi.core.errors import Problem
from aimi.pm import catalogue as cat
from aimi.pm import fixtures, master
from fastapi.testclient import TestClient

URL = "/api/v1/pm/profiles"


def test_portable_v32_catalogue_and_checksum(tmp_path):
    result = cat.validate_catalogue()
    assert result["valid"] and not result["errors"]
    assert result["digest"] == cat.REFERENCE_DIGEST
    assert result["file_sha256"] == hashlib.sha256(cat.CATALOGUE.read_bytes()).hexdigest()
    assert result["counts"] == {
        "profiles": 20,
        "signals": 41,
        "modes": 40,
        "groups": 7,
        "sites": 3,
        "journeys": 4,
        "fixtures": {
            name: {"distinct_parents": n, "hourly_slots": h}
            for name, n, h in (
                ("june", 12, 60),
                ("land-extra", 4, 8),
                ("factory", 5, 10),
                ("air", 5, 10),
                ("marine", 3, 10),
            )
        },
    }
    path = tmp_path / "copy.json"
    data = cat.reference()
    path.write_text(json.dumps(data, sort_keys=True), "utf8")
    copy = cat.validate_catalogue(path)
    assert copy["digest"] == result["digest"] and copy["file_sha256"] != result["file_sha256"]
    assert {p["code"] for p in data["profiles"]} == {
        f"{domain}0{i}" for domain in "LMAN" for i in range(1, 6)
    }
    assert list(tmp_path.iterdir()) == [path]


def test_cli_dry_run_without_database(tmp_path, monkeypatch, capsys):
    from aimi.cli.main import main

    home = tmp_path / "unused"
    for path, status in ((cat.CATALOGUE, 0), (tmp_path / "absent.json", 1)):
        monkeypatch.setattr(
            "sys.argv", ["aimi", "demo", "validate-catalogue", str(path), "--home", str(home)]
        )
        assert main() == status
        report = json.loads(capsys.readouterr().out)
        assert report["valid"] == (status == 0) and not home.exists()


@pytest.mark.parametrize(
    "broken", [b"", b"\xff", b"[]", b'{"a":null,"a":false}', b'{"a":NaN}', b'{"a":1e999}']
)
def test_malformed_json(tmp_path, broken):
    path = tmp_path / "bad.json"
    path.write_bytes(broken)
    result = cat.validate_catalogue(path)
    assert not result["valid"] and result["errors"] and path.read_bytes() == broken


def test_reports_all_invalid_sections_without_mutation(tmp_path):
    data = deepcopy(cat.reference())
    data["defaults"]["epsilon"] = 0
    data["defaults"]["shift_local"] = "07:00"
    data["groups"]["FLEET-NORTH"]["tags"].append("LV-11")
    data["contexts"]["LT-02"]["offset_by_signal"]["D"] = 10
    data["fixtures"]["june"]["parent_profiles"]["LV-07"] = ["A01"]
    pump, fan = data["profiles"][:2]
    pump["signals"][1].update(threshold=200, unit="bar")
    pump["signals"][0].update(low=3.0, slot="alternate")
    pump["domain"] = "air"
    del fan["corrective_action"]["kit"]
    data["profiles"][2]["hours_per_day"] = 0
    data["profiles"][3]["hidden_event"] = "invalid"
    data["profiles"][4]["modes"]["alternate_drift"] = ""
    data["profiles"][5]["corrective_action"]["duration_min"] = -3
    data["profiles"][6]["corrective_action"]["quantity"] = 0
    data["profiles"][7]["signals"][0]["required"] = False
    data["profiles"].append(deepcopy(pump))
    path = tmp_path / "many.json"
    path.write_text(cat.canonical(data), "utf8")
    report = cat.validate_catalogue(path)
    assert not report["valid"]
    fields = " ".join(e["field"] for e in report["errors"])
    for key in (
        "epsilon",
        "shift_local",
        "FLEET-NORTH",
        "LT-02",
        "LV-07",
        "L01.signals[1].threshold",
        "unit",
        "slot",
        "high",
        "domain",
        "kit",
        "hours_per_day",
        "hidden_event",
        "alternate_drift",
        "duration_min",
        "quantity",
        "required",
        "profiles[20].code",
    ):
        assert key in fields


def test_injected_resolver_and_atomic_rollback(tmp_path):
    path = tmp_path / "sample.db"
    db.initialize(path)
    calls = []

    def resolver(c, resource, code):
        calls.append((resource, code))
        if code == "P":
            raise Problem(422, "VALIDATION_FAILED")
        return master.resolve(c, resource, code)

    pump = cat.reference()["profiles"][0]
    with pytest.raises(Problem):
        db.write(path, lambda c: cat.publish(c, pump, history.system(), resolver=resolver))
    assert calls == [("component_types", "L01"), ("signal_types", "V"), ("signal_types", "P")]
    with db.connect(path) as c:
        for table in (
            "demo_profile",
            "pm_signal_type",
            "pm_component_type",
            "pm_expected_profile",
            "pm_failure_mode",
        ):
            assert c.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar() == 0


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    root = tmp_path_factory.mktemp("profile-publication")
    path = root / "api.db"
    db.initialize(path)
    credentials = root / "accounts.txt"
    identity.seed_accounts(path, credentials)

    def prepare(c):
        ctx = history.system()
        _, infos = fixtures._catalogue(c, ctx, {"L01", "L02"})
        groups = fixtures.ensure_groups(c, "june")
        fixtures._bind(c, "june", groups, infos, fixtures._recipe("june"))
        assignment = c.exec_driver_sql(
            """SELECT id FROM core_role_assignment WHERE role_code='PM_REVIEWER'
            AND asset_group_id=?""",
            (groups["FLEET-SOUTH"],),
        ).scalar_one()
        permissions.revoke_assignment(c, ctx, assignment, "North test session")

    db.write(path, prepare)
    return path, dict(line.split("\t") for line in credentials.read_text("utf8").splitlines())


def test_equipment_catalogue_previews_unloaded_datasets(prepared):
    path, accounts = prepared
    client = TestClient(create_app(path))
    endpoint = "/api/v1/pm/equipment-catalogue"
    assert client.get(endpoint, params={"domain": "factory"}).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "pm_reviewer", "password": accounts["pm_reviewer"]},
        ).status_code
        == 200
    )
    cases = {
        "land": {"june": 12, "land-extra": 4},
        "factory": {"factory": 5},
        "air": {"air": 5},
        "marine": {"marine": 3},
    }
    profiles = set()
    for domain, expected in cases.items():
        response = client.get(endpoint, params={"domain": domain})
        assert response.status_code == 200
        data = response.json()
        assert data["data_origin"] == "synthetic"
        assert {row["fixture"]: len(row["items"]) for row in data["fixtures"]} == expected
        for dataset in data["fixtures"]:
            assert dataset["sample_at"] == "2026-06-01T01:30:00.000Z"
            for equipment in dataset["items"]:
                assert set(equipment) == {"tag", "name", "components"}
                for part in equipment["components"]:
                    profiles.add(part["profile"])
                    assert len(part["signals"]) >= 2
                    assert all(channel["unit"] for channel in part["signals"])
                    assert all(math.isfinite(channel["value"]) for channel in part["signals"])
    assert len(profiles) == 20
    with db.connect(path) as c:
        assert c.exec_driver_sql("SELECT count(*) FROM pm_asset").scalar() == 12


def test_resolved_modes_evidence_and_inspections(prepared):
    path, _ = prepared

    def verify(c):
        sql = c.exec_driver_sql
        assert sql("SELECT count(*) FROM demo_profile WHERE revision=1").scalar() == 20
        assert sql("SELECT count(*) FROM pm_failure_mode WHERE version_no=1").scalar() == 40
        assert sql("SELECT count(*) FROM pm_component_type").scalar() == 20
        assert (
            sql(
                "SELECT count(*) FROM pm_maintenance_threshold WHERE version_no=1 AND lead_time_days=1"
            ).scalar()
            == 172
        )
        for raw in cat.reference()["profiles"]:
            published = cat.publish(c, raw, history.system())
            assert published.ml_status == "pending"
            config = cat.verified(c, published.profile_id)
            assert config == cat.resolved(raw)
            assert config["evidence_fields"] == cat.reference()["profile_checks"].get(
                raw["code"], []
            )
            skill = raw["corrective_action"]["skill"]
            inspect = sql(
                "SELECT * FROM pm_action_option WHERE id=?",
                (cat.stable("inspect", published.profile_id),),
            ).one()
            assert inspect.duration_min == 60 and json.loads(inspect.usual_parts_json) == {}
            assert json.loads(inspect.usual_skills_json) == {skill: 60}
            rows = sql(
                """SELECT m.*,a.name,a.usual_parts_json,a.usual_skills_json FROM pm_failure_mode m
                         JOIN pm_action_option a ON a.failure_mode_id=m.id
                         WHERE m.component_type_id=? AND m.version_no=1""",
                (published.type_id,),
            ).all()
            assert len(rows) == 2
            for row in rows:
                assert row.suspected_condition == raw["modes"][row.issue_group]
                assert row.confirmation_check == raw["check"]
                assert row.name == raw["corrective_action"]["name"]
                assert json.loads(row.usual_parts_json) == {raw["corrective_action"]["kit"]: 1}
                assert json.loads(row.usual_skills_json) == {
                    skill: raw["corrective_action"]["duration_min"]
                }
        assert (
            sql(
                """SELECT issue_group FROM pm_component_signal WHERE id=?""",
                (cat.stable("channel", "LV-07:L01", "T"),),
            ).scalar()
            == "primary_drift"
        )
        assert (
            sql(
                """SELECT DISTINCT threshold FROM pm_maintenance_threshold WHERE component_type_id=?
                    AND signal_type_id=? AND version_no=1""",
                (cat.stable("type", "L01"), cat.stable("signal", "T")),
            ).scalar_one()
            == 95
        )

    db.write(path, verify)


def client(prepared, user=None):
    path, passwords = prepared
    api = TestClient(create_app(path))
    if user:
        login = api.post("/api/v1/auth/login", json={"username": user, "password": passwords[user]})
        assert login.status_code == 200
        api.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    return api


def post(api, data, key=None):
    return api.post(URL, json={"profile": data}, headers={"Idempotency-Key": key or str(uuid4())})


def test_read_scope_and_security(prepared):
    north = cat.stable("component", "LV-07:L01")
    south = cat.stable("component", "LV-12:L01")
    profile = cat.reference()["profiles"][0]
    guest = client(prepared)
    assert guest.get(URL, params={"component_id": north}).status_code == 401
    assert post(guest, profile).status_code == 401
    reviewer = client(prepared, "pm_reviewer")
    assert post(reviewer, profile).status_code == 403
    assert reviewer.get(URL, params={"component_id": south}).status_code == 404
    assert reviewer.get(URL, params={"component_id": "missing"}).status_code == 404
    assert reviewer.get(URL, params={"component_id": north, "limit": 0}).status_code == 422
    assert reviewer.get(URL).status_code == 422
    body = reviewer.get(URL, params={"component_id": north}).json()
    pump = body["items"][0]
    assert pump["code"] == "L01" and [r["code"] for r in pump["signals"]] == ["V", "P", "T"]
    assert "scenario" not in json.dumps(body)
    admin = client(prepared, "platform_admin")
    assert admin.get(URL, params={"component_id": north}).status_code == 403
    del admin.headers["X-CSRF-Token"]
    assert post(admin, profile).status_code == 403


def test_publication_replays_versions_and_concurrency(prepared):
    path, _ = prepared
    admin = client(prepared, "platform_admin")
    raw = cat.reference()["profiles"][0]
    original = post(admin, raw)
    assert original.status_code == 201, original.text
    assert post(admin, {**raw, "check": "new"}).status_code == 409
    assert post(admin, {**raw, "code": "X01"}).status_code == 422
    assert post(admin, {**raw, "foo": True}).status_code == 422
    updated = {**raw, "revision": 2, "check": "Inspect bearing or seal twice"}
    broken = deepcopy(updated)
    broken["signals"][1]["threshold"] = 200
    assert post(admin, broken).status_code == 422
    key = str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: post(admin, updated, key), range(2)))
    assert [r.status_code for r in results] == [201, 201]
    assert results[0].json() == results[1].json()
    assert results[0].json()["ml_status"] == "pending"
    assert post(admin, updated).json() == results[0].json()
    changed = post(admin, {**updated, "check": "extra"}, key)
    assert changed.status_code == 409 and changed.json()["code"] == "IDEMPOTENCY_MISMATCH"
    assert post(admin, {**updated, "check": "extra"}).status_code == 409
    assert post(admin, {**updated, "revision": 4}).status_code == 409
    with db.connect(path) as c:
        new_id = results[0].json()["profile_id"]
        assert cat.verified(c, original.json()["profile_id"])["check"] == raw["check"]
        assert cat.verified(c, new_id)["check"] == updated["check"]
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM core_audit_event WHERE action='profile.publish' AND object_id=?",
                (new_id,),
            ).scalar()
            == 1
        )
        assert (
            c.exec_driver_sql("SELECT count(*) FROM pm_failure_mode WHERE version_no=2").scalar()
            == 2
        )
    reader = client(prepared, "pm_planner")
    params = {"component_id": cat.stable("component", "LV-07:L01"), "limit": 1}
    page = reader.get(URL, params=params).json()
    assert page["total"] == 2 and page["next_cursor"] == "1"
    last = reader.get(URL, params={**params, "cursor": page["next_cursor"]}).json()
    assert last["next_cursor"] is None and last["items"][0]["revision"] == 2
