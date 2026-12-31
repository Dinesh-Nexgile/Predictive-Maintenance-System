"""Real bounded imports, projection, resource and integrity checks on isolated files."""

import json
from uuid import uuid4

import pytest
from aimi.core import db, history, identity, permissions
from aimi.core.errors import Problem
from aimi.feed.simulation import DAY, HOUR, generate_slice
from aimi.pm import fixtures, runs
from aimi.pm.catalogue import stable

START = fixtures.START


@pytest.fixture(scope="module")
def accounts(tmp_path_factory):
    root = tmp_path_factory.mktemp("fixture-seeds")
    path = root / "accounts.db"
    db.initialize(path)
    identity.seed_accounts(path, root / "demo-accounts.txt")
    return path


def install(accounts, path, name):
    with db.connect(accounts) as source, db.connect(path) as dest:
        source.connection.driver_connection.backup(dest.connection.driver_connection)
    run_id = str(uuid4())

    def setup(c):
        groups = fixtures.ensure_groups(c, name)
        if name != "june":
            uid = c.exec_driver_sql(
                "SELECT id FROM core_user WHERE username='ingest_service'"
            ).scalar_one()
            assigned = set(permissions.scopes_for(c, uid).get("pm.feed.run", []))
            for group in set(groups.values()) - assigned:
                permissions.grant(c, history.system(), uid, "INGEST_SERVICE", group)
        return fixtures.seed(c, name, run_id)

    return db.write(path, setup), run_id


def test_provision_demo_fixtures_preserves_existing_scope_choices(accounts, tmp_path):
    path = tmp_path / "demo.db"
    with db.connect(accounts) as source, db.connect(path) as dest:
        source.connection.driver_connection.backup(dest.connection.driver_connection)

    def check(c):
        planner, ingest, reviewer = (
            c.exec_driver_sql("SELECT id FROM core_user WHERE username=?", (name,)).scalar_one()
            for name in ("pm_planner", "ingest_service", "pm_reviewer")
        )
        actor = history.system()
        c.exec_driver_sql("UPDATE core_user SET status='disabled' WHERE id=?", (reviewer,))
        before = c.exec_driver_sql("SELECT count(*) FROM core_role_assignment").scalar_one()
        fixtures.provision_demo_fixtures(c, actor)
        grants = c.exec_driver_sql("SELECT count(*) FROM core_role_assignment").scalar_one()
        assert grants > before
        assert runs.fixture_options(c, permissions.scopes_for(c, planner)) == list(fixtures.FIXTURES)
        assert len(permissions.require(c, ingest, "pm.feed.run").groups) == len(
            fixtures.fixture_groups(fixtures.ALL_EQUIPMENT)
        )
        assert c.exec_driver_sql(
            "SELECT count(*) FROM core_role_assignment WHERE user_id=?", (reviewer,)
        ).scalar_one() == 2
        fixtures.provision_demo_fixtures(c, actor)
        assert c.exec_driver_sql("SELECT count(*) FROM core_role_assignment").scalar_one() == grants

    db.write(path, check)


@pytest.fixture(scope="module")
def june(accounts, tmp_path_factory):
    path = tmp_path_factory.mktemp("june") / "fleet.db"
    manifest, run_id = install(accounts, path, "june")
    return path, manifest, run_id


def test_june_bindings_readiness_resources_and_masks(june):
    path, m, run_id = june
    assert m["slots_per_hour"] == 60 and len(m["components"]) == 24
    assert fixtures.START == m["start_at"]
    assert m["history"] == {
        "days": 60,
        "slots": 86400,
        "accepted": 84960,
        "missing": 1440,
        "duplicates": 0,
        "chunks": 18,
        "digest": "7229c5fecf7d3421a9806ae2530d8a544fefcf24ddee83a514b9c47e20ed5a4f",
    }
    assert db.write(path, lambda c: fixtures.seed(c, "june", run_id)) == m
    with pytest.raises(Problem):
        db.write(path, lambda c: fixtures.seed(c, "air", str(uuid4())))
    with db.connect(path) as c:
        query = c.exec_driver_sql
        assert fixtures.load_manifest(c) == m
        assert query("PRAGMA foreign_key_check").all() == []
        assert query("SELECT batch_from_at,batch_to_at,state FROM core_feed").one() == (
            START,
            START,
            "paused",
        )
        assert query(
            "SELECT count(*),min(observed_at),max(observed_at) FROM pm_observation"
        ).one() == (84960, START - 60 * DAY, START - HOUR)
        assert query("""SELECT g.code,count(*),sum(s.availability='known_available') FROM pm_asset a
           JOIN pm_asset_state s ON s.asset_id=a.id JOIN pm_asset_group g ON g.id=a.asset_group_id
           GROUP BY g.code ORDER BY g.code""").all() == [
            ("FLEET-NORTH", 10, 9),
            ("FLEET-SOUTH", 2, 2),
        ]
        assert (
            query("""SELECT a.tag FROM pm_asset a JOIN pm_asset_state s ON a.id=s.asset_id
            WHERE s.availability='known_unavailable'""").scalar_one()
            == "LV-10"
        )
        assert query("SELECT min_available FROM pm_minimum_requirement").scalar_one() == 8
        assert (
            query("SELECT operational_importance FROM pm_asset WHERE tag='LV-07'").scalar_one() == 3
        )
        assert (
            query(
                "SELECT count(*) FROM pm_usage_plan WHERE daily_usage=10 AND is_reliable=1"
            ).scalar()
            == 12
        )
        assert query("SELECT count(*) FROM pm_component_signal").scalar() == 60
        assert (
            query(
                """SELECT count(*) FROM pm_observation WHERE component_signal_id=?""",
                (stable("channel", "LV-05:L01", "T"),),
            ).scalar()
            == 0
        )
        assert (
            query(
                """SELECT count(*) FROM pm_observation WHERE component_signal_id=?""",
                (stable("channel", "LV-05:L02", "T"),),
            ).scalar()
            == 1440
        )
        for table, tag, days in [
            ("pm_downtime", "LV-04", [9]),
            ("pm_service_window", "LV-07", [9, 11, 16]),
        ]:
            assert query(f"""SELECT tag,start_at,end_at FROM {table} w JOIN pm_asset a
                    ON w.asset_id=a.id ORDER BY start_at""").all() == [
                (tag, START + (d - 1) * DAY + 2 * HOUR, START + (d - 1) * DAY + 6 * HOUR)
                for d in days
            ]
        assert (
            query("""SELECT on_hand FROM pm_part_stock s JOIN pm_part p
                ON p.id=s.part_id WHERE p.code='pump'""").scalar_one()
            == 1
        )
        assert (
            query("""SELECT capacity_min FROM pm_crew_capacity c JOIN pm_skill s
                ON c.skill_id=s.id WHERE s.code='Mechanic' AND capacity_date='2026-06-11'""").scalar_one()
            == 480
        )
        assert (
            query(
                "SELECT count(*) FROM pm_action_option WHERE name='Replace pump' AND duration_min=180"
            ).scalar()
            == 2
        )
        assert query("SELECT count(*) FROM pm_alert").scalar() == 0
        public = json.dumps(m) + str(query("SELECT config_json FROM demo_profile").all())
        assert all(
            label not in public
            for label in ("offset_hours", "severity", "S02", "act_by", "scenario_code")
        )
    first = generate_slice(m, START, START + 2 * HOUR)
    assert first["expected"] == 120 and len(first["readings"]) == 118 and len(first["gaps"]) == 2
    assert {r["component_signal_id"] for r in first["gaps"]} == {
        stable("channel", "LV-05:L01", "T")
    }
    hot = next(
        r
        for r in first["readings"]
        if r["component_signal_id"] == stable("channel", "LV-03:L02", "T")
        and r["observed_at"] == START + HOUR
    )
    assert hot["context"]["load"] == "high" and 52.5 < hot["value"] < 65


def test_replay_uses_actual_signal_time_uniqueness(june):
    path, m, _ = june

    def replay(c):
        uid = c.exec_driver_sql(
            "SELECT id FROM core_user WHERE username='ingest_service'"
        ).scalar_one()
        report = fixtures.warmup(c, m, uid)
        assert report == {**m["history"], "accepted": 0, "duplicates": 84960}
        assert c.exec_driver_sql("SELECT count(*) FROM pm_observation").scalar() == 84960
        assert fixtures.load_manifest(c) == m

    db.write(path, replay)


def test_tamper_detection_rolls_back(june):
    path, m, _ = june
    for sql in [
        "UPDATE demo_run SET manifest_json=json_set(manifest_json,'$.seed',123)",
        "UPDATE demo_run SET manifest_json=json_set(manifest_json,'$.components[0].asset_group_id','fake')",
        "UPDATE demo_profile SET config_json=json_set(config_json,'$.revision',2)",
        "UPDATE pm_failure_mode SET issue_group='unexpected'",
    ]:

        def corrupt(c, query=sql):
            if query.startswith("UPDATE demo_profile"):
                # Simulate damage below the normal append-only API. The entire
                # transaction including the trigger change must roll back.
                c.exec_driver_sql("DROP TRIGGER demo_profile_no_update")
            c.exec_driver_sql(query)
            fixtures.load_manifest(c)

        with pytest.raises(Problem) as caught:
            db.write(path, corrupt)
        assert caught.value.status == 409
    with db.connect(path) as c:
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM sqlite_schema WHERE name='demo_profile_no_update'"
            ).scalar()
            == 1
        )
        assert fixtures.load_manifest(c) == m


def test_all_equipment_seeds_one_live_run(accounts, tmp_path):
    path = tmp_path / "all-equipment.db"
    manifest, run_id = install(accounts, path, fixtures.ALL_EQUIPMENT)
    assert manifest["slots_per_hour"] == 98
    assert len(manifest["profiles"]) == 20
    assert manifest["history"]["accepted"] + manifest["history"]["missing"] == 98 * 24 * 60
    with db.connect(path) as c:
        assert fixtures.load_manifest(c) == manifest
        assert c.exec_driver_sql("SELECT id FROM demo_run").scalar_one() == run_id
        assets = dict(
            c.exec_driver_sql("SELECT asset_class, count(*) FROM pm_asset GROUP BY asset_class").all()
        )
        assert assets == {"air": 5, "factory": 5, "land": 16, "marine": 3}
        assert not c.exec_driver_sql("PRAGMA foreign_key_check").first()

    batch = generate_slice(manifest, START, START + HOUR)
    assert batch["expected"] == 98
    assert {row["component_signal_id"] for row in batch["readings"]} == {
        signal["component_signal_id"]
        for component in manifest["components"]
        for signal in component["signals"]
    }


@pytest.mark.parametrize(
    "name,count,hourly",
    [("land-extra", 4, 8), ("factory", 5, 10), ("air", 5, 10), ("marine", 3, 10)],
)
def test_isolated_alternate_bindings(accounts, tmp_path, name, count, hourly):
    path = tmp_path / "alternate.db"
    m, _ = install(accounts, path, name)
    assert m["slots_per_hour"] == hourly and m["history"]["accepted"] == hourly * 24 * 60
    assert m["history"]["missing"] == 0
    assert len({x["asset_id"] for x in m["components"]}) == count
    assert all(not x["tag"].startswith("LV-") for x in m["components"])
    with db.connect(path) as c:
        assert fixtures.load_manifest(c) == m
        assert c.exec_driver_sql("SELECT count(*) FROM pm_asset").scalar() == count
        assert c.exec_driver_sql("SELECT count(*) FROM demo_profile").scalar() == 20
        assert m["planning_recipe"] == "odd-even-v1"
        assert c.exec_driver_sql(
            """SELECT count(*),count(DISTINCT asset_id),min(start_at),max(start_at)
            FROM pm_service_window WHERE end_at-start_at=?""",
            (8 * HOUR,),
        ).one() == (121 * count, count, START + 2 * HOUR, START + 120 * DAY + 2 * HOUR)
        for table, fixture, tag in (
            ("pm_commitment", "factory", "M-01"),
            ("pm_downtime", "marine", "N-01"),
        ):
            assert c.exec_driver_sql(f"""SELECT a.tag,w.start_at,w.end_at FROM {table} w
               JOIN pm_asset a ON a.id=w.asset_id ORDER BY w.start_at""").all() == [
                (tag, START + n * DAY + 2 * HOUR, START + n * DAY + 6 * HOUR)
                for n in range(0, 121, 2)
                if name == fixture
            ]
        if name == "air":
            electrician = c.exec_driver_sql("""SELECT c.capacity_min FROM pm_crew_capacity c
                JOIN pm_skill s ON s.id=c.skill_id JOIN pm_asset a ON a.site_id=c.site_id
                WHERE s.code='Electrician' AND a.tag='A-04' ORDER BY c.capacity_date""").scalars()
            assert list(electrician) == [480 if n % 2 else 0 for n in range(121)]
        if name == "factory":
            assert c.exec_driver_sql("""SELECT a.tag,s.code FROM pm_asset a JOIN pm_site s
                ON s.id=a.site_id ORDER BY a.tag""").all() == [
                ("M-01", "DPSU-A"),
                ("M-02", "DPSU-A"),
                ("M-03", "DPSU-B"),
                ("M-04", "DPSU-B"),
                ("M-05", "DPSU-C"),
            ]
    if name == "land-extra":
        standard, altitude = m["components"][:2]
        assert standard["environment"] == "standard" and altitude["environment"] == "high_altitude"
        for a, b in zip(standard["signals"], altitude["signals"], strict=True):
            assert a["code"] == b["code"]
            for key in ("low", "high", "threshold"):
                assert b[key] - a[key] == 2
