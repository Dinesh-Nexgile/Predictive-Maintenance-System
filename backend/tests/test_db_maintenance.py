"""Offline migration, WAL backup, restore, failure and compatibility drills."""

import errno
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from aimi.cli.migrate import migrate, needs_refresh, prediction
from aimi.core import backup, db
from aimi.core.db import schema
from aimi.core.errors import Problem
from aimi.core.permissions import seed_permissions
from sqlalchemy.exc import OperationalError
from test_db import example, insert


def prepare(path, version):
    def seed(c):
        schema.install(c, 0, version)
        raw = c.connection.driver_connection
        for (table,) in raw.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' "
            "AND name NOT GLOB 'sqlite_*' ORDER BY rowid"
        ).fetchall():
            sample = example(raw, table)
            if table == "pm_model_result" and version == 2:
                sample["problem_class"] = "bearing_wear"
            if table == "core_feed":
                sample.update(
                    scenario_seed=42,
                    batch_no=8,
                    batch_from_at=800,
                    batch_to_at=900,
                    batch_confirmed=0,
                    state="running",
                )
            if table == "core_task":
                sample.update(status="running", lease_until_at=900, attempts=1)
            insert(raw, table, sample)
        if version == 3:
            raw.execute(
                "UPDATE demo_report SET state='ready',file_bytes=?,digest=?,scope_json=?",
                (b"data", hashlib.sha256(b"data").hexdigest(), '["x"]'),
            )
            raw.execute(
                "UPDATE demo_batch SET state='committed',received=1,missing=0,import_id='x',"
                "digest=?",
                ("1" * 64,),
            )
            raw.execute("UPDATE demo_run SET checkpoint_json=?", ('{"sequence":1}',))

    db.write(path, seed)


def test_from_legacy_to_current_and_second_open(tmp_path):
    path = tmp_path / "legacy.db"
    prepare(path, 2)
    result = migrate(path, seed_permissions=seed_permissions)
    assert result["schema_changed"] and result["original_counts_verified"]
    assert result["legacy_checkpoint"] == {"batch_no": 7, "confirmed_at": 800}
    assert result["after"]["signature"] == migrate(tmp_path / "fresh.db")["after"]["signature"]
    assert backup.verify_archive(tmp_path / "archive" / result["archive"])["schema"] == 2
    with db.connect(path) as c:
        run, state, seed, manifest = c.exec_driver_sql(
            "SELECT id,state,seed,manifest_json FROM demo_run"
        ).one()
        assert (state, seed) == ("paused", 42)
        assert json.loads(manifest)["imports"][0]["id"] == "x"
        assert json.loads(manifest)["pending_review"]["to_at"] == 900
        assert c.exec_driver_sql("SELECT state,batch_no,batch_to_at FROM core_feed").one() == (
            "paused",
            7,
            800,
        )
        assert c.exec_driver_sql("SELECT status,lease_until_at FROM core_task").one() == (
            "failed",
            None,
        )
        assert c.exec_driver_sql(
            "SELECT profile_id,status,model_accuracy_json FROM pm_model_version"
        ).one() == (None, "retired", "{}")
        assert prediction(c, "x") == "bearing_wear"
        assert c.exec_driver_sql("SELECT problem_class FROM pm_model_result").scalar() is None
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM core_audit_event WHERE action='migration.legacy'"
            ).scalar()
            == 1
        )
        with pytest.raises(ValueError, match="VERSION_MISMATCH"):
            schema.install(c, 2, 3)
    again = migrate(path, seed_permissions=seed_permissions)
    assert not again["schema_changed"] and not again["permissions_changed"]
    assert again["after"] == result["after"]
    with db.connect(path) as c:
        assert c.exec_driver_sql("SELECT id FROM demo_run").scalar() == run
        assert prediction(c, "x") == "bearing_wear"


def test_v31_permission_upgrade_retires_old_grant_and_session(tmp_path):
    path = tmp_path / "prior.db"
    prepare(path, 3)

    def old_grant(c):
        seed_permissions(c)
        c.exec_driver_sql(
            "INSERT INTO core_role_permission VALUES ('PLATFORM_ADMIN','pm.feed.control')"
        )
        c.exec_driver_sql(
            "INSERT INTO core_role_assignment(id,user_id,role_code,granted_at) "
            "VALUES ('grant','x','PLATFORM_ADMIN',1)"
        )
        c.exec_driver_sql("UPDATE core_session SET revoked_at=NULL")

    db.write(path, old_grant)
    with db.connect(path) as c:
        assert needs_refresh(c)
    result = migrate(path, seed_permissions=seed_permissions)
    assert result["permissions_changed"] and not result["schema_changed"]
    assert result["before"]["signature"] == result["after"]["signature"]
    with db.connect(path) as c:
        assert c.exec_driver_sql("SELECT revoked_at FROM core_session").scalar() is not None
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM core_role_permission WHERE role_code="
                "'PLATFORM_ADMIN' AND permission_code='pm.feed.control'"
            ).scalar()
            == 0
        )
        assert c.exec_driver_sql("SELECT count(*) FROM pm_action_decision").scalar() == 1
        assert not needs_refresh(c)
    again = migrate(path, seed_permissions=seed_permissions)
    assert result["after"] == again["after"]


def test_invalid_triples_preserved_for_review(tmp_path):
    path = tmp_path / "legacy.db"
    prepare(path, 2)
    # These V2 constraints are preempted by the stricter V3 BEFORE INSERT triggers.
    with db.connect(path) as c:
        raw = c.connection.driver_connection
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            insert(
                raw,
                "pm_model_result",
                example(raw, "pm_model_result")
                | {"id": "legacy", "problem_class": "primary_drift"},
            )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            insert(
                raw,
                "pm_forecast",
                example(raw, "pm_forecast")
                | {
                    "id": "legacy",
                    "version_no": 2,
                    "method": "formula",
                    "status": "available",
                    "model_result_id": "x",
                    "remaining_early": 3,
                    "remaining_expected": 1,
                    "remaining_late": 2,
                },
            )
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            """INSERT INTO pm_model_result (id,component_id,assessed_at,method,backup_reason,
           remaining_early,inputs_json,formula_json) VALUES ('bad','x',0,'formula','legacy',1,'{}','{}')"""
        ),
    )
    with pytest.raises(ValueError, match="INVALID_RUL"):
        migrate(path)
    (archive,) = (tmp_path / "archive").glob("*.db")
    assert backup.verify_archive(archive)["schema"] == 2
    for original in (archive, path):
        with db.connect(original) as c:
            schema.check_integrity(c, 2)
            assert (
                c.exec_driver_sql(
                    "SELECT remaining_early FROM pm_model_result WHERE id='bad'"
                ).scalar()
                == 1
            )


def test_bad_signature_and_mid_migration_sql_failure(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    prepare(path, 2)

    def fail_on_last_statement(operation, name):
        operation.get_bind().exec_driver_sql("ALTER TABLE pm_model_result ADD COLUMN bad TEXT")
        operation.get_bind().exec_driver_sql("SELECT * FROM missing_table")

    with monkeypatch.context() as m:
        m.setattr(schema, "sql_file", fail_on_last_statement)
        with pytest.raises(OperationalError):
            migrate(path)
    with db.connect(path) as c:
        schema.check_integrity(c, 2)
        assert (
            c.exec_driver_sql("SELECT problem_class FROM pm_model_result").scalar()
            == "bearing_wear"
        )
    migrate(path)
    db.write(path, lambda c: c.exec_driver_sql("DROP TRIGGER demo_profile_no_update"))
    with pytest.raises(ValueError, match="SCHEMA_SIGNATURE_MISMATCH"):
        migrate(path)
    with db.connect(path) as c:
        assert c.exec_driver_sql("PRAGMA user_version").scalar() == 3
        assert prediction(c, "x") == "bearing_wear"


def test_post_commit_reopen_failure_restores_pre_migration_file(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    prepare(path, 2)

    def reject_reopen(_path):
        conn = db.connect(_path)
        if conn.exec_driver_sql("PRAGMA user_version").scalar() == 3:
            conn.close()
            raise OSError("simulated post-commit failure")
        return conn

    monkeypatch.setattr("aimi.cli.migrate.connect", reject_reopen)
    with pytest.raises(OSError, match="post-commit"):
        migrate(path)
    assert len(list((tmp_path / "archive").glob("*.db"))) == 1
    with db.connect(path) as c:
        schema.check_integrity(c, 2)
        assert (
            c.exec_driver_sql("SELECT problem_class FROM pm_model_result").scalar()
            == "bearing_wear"
        )
        assert c.exec_driver_sql("SELECT lease_until_at FROM core_task").scalar() == 900


def test_concurrent_backups_and_atomic_restore_failure(tmp_path, monkeypatch):
    path = tmp_path / "current.db"
    db.initialize(path)
    with ThreadPoolExecutor(max_workers=3) as pool:
        saved = list(pool.map(backup.backup, [path] * 7))
    retained = [a for a in saved if a.exists()]
    assert len(retained) == 5 and len(set(retained)) == 5
    assert all(backup.verify_archive(a)["schema"] == 3 for a in retained)
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            "INSERT INTO core_setting(key,value_json,updated_at) VALUES ('new','1',2)"
        ),
    )

    def fail_replacement(*args):
        raise OSError(errno.ENOSPC, "cannot install candidate")

    monkeypatch.setattr(backup, "_replace", fail_replacement)
    with pytest.raises(OSError, match="cannot install candidate"):
        backup.restore(max(retained), path)
    with db.connect(path) as c:
        schema.check_integrity(c, 3)
        assert c.exec_driver_sql("SELECT value_json FROM core_setting").scalar() == "1"


def test_online_wal_archive_and_restore(tmp_path):
    path = tmp_path / "active.db"
    prepare(path, 3)
    with db.connect(path) as live, ThreadPoolExecutor(max_workers=1) as pool:
        live.exec_driver_sql("PRAGMA wal_autocheckpoint=0")
        live.exec_driver_sql("UPDATE pm_observation SET value=17")
        live.commit()
        assert (tmp_path / "active.db-wal").stat().st_size > 0
        live.exec_driver_sql("UPDATE pm_observation SET value=19")
        saved = pool.submit(backup.backup, path).result(timeout=30)
        live.commit()
    meta = backup.verify_archive(saved)
    assert meta["run_id"] == "x" and meta["checkpoint"] == {"sequence": 1}
    with backup._snapshot(saved) as copy:
        assert copy.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    run = backup.restore(saved, path)
    assert run and run != "x"
    with db.connect(path) as c:
        schema.check_integrity(c, 3)
        assert c.exec_driver_sql("SELECT id,state FROM demo_run").one() == (run, "paused")
        assert c.exec_driver_sql("SELECT run_no FROM core_feed").scalar() == 2
        for table in ("demo_batch", "demo_event", "demo_report", "demo_scenario"):
            assert c.exec_driver_sql(f"SELECT run_id FROM {table}").scalar() == run
        assert c.exec_driver_sql("SELECT value FROM pm_observation").scalar() == 17
        assert c.exec_driver_sql("SELECT id FROM pm_action_decision").scalar() == "x"
        assert c.exec_driver_sql("SELECT file_bytes FROM demo_report").scalar() == b"data"
        assert c.exec_driver_sql("SELECT count(*) FROM core_session").scalar() == 0
        assert c.exec_driver_sql("SELECT count(*) FROM core_task").scalar() == 0
        assert (
            c.exec_driver_sql(
                "SELECT object_id FROM core_audit_event WHERE action='restore'"
            ).scalar()
            == saved.name
        )
    assert backup.verify_archive(saved)["run_id"] == "x"


def test_rotation_skips_old_copies_until_eviction_is_possible(tmp_path, monkeypatch):
    path = tmp_path / "active.db"
    db.initialize(path)
    saved = backup.backup(path)
    inspected = []
    original = backup.verify_archive

    def inspect_archive(file):
        inspected.append(file)
        return original(file)

    monkeypatch.setattr(backup, "verify_archive", inspect_archive)
    for _ in range(backup.KEEP - 1):
        backup.backup(path)
    assert saved not in inspected
    assert saved.exists()
    backup.backup(path)
    assert saved in inspected
    assert not saved.exists()


def test_retention_damage_and_full_disk(tmp_path, monkeypatch):
    path = tmp_path / "active.db"
    db.initialize(path)
    saved = [backup.backup(path) for _ in range(5)]
    folder = saved[0].parent
    (folder / "unrelated.db").write_bytes(b"unrelated")

    def no_space(*args):
        raise OSError(errno.ENOSPC, "disk full")

    with monkeypatch.context() as m:
        m.setattr(backup, "_sqlite_copy", no_space)
        with pytest.raises(OSError, match="disk full"):
            backup.backup(path)
    assert all(backup.verify_archive(p)["schema"] == 3 for p in saved)
    saved.append(backup.backup(path))
    assert not saved[0].exists()
    assert sorted(folder.glob("aimi-*.db")) == saved[1:]
    assert all(backup.verify_archive(p)["schema"] == 3 for p in saved[1:])
    assert (folder / "unrelated.db").read_bytes() == b"unrelated"
    saved[-1].write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="ARCHIVE_CHECKSUM_FAILED"):
        backup.restore(saved[-1], path)
    db.initialize(path)


def test_archived_scope_uses_live_grants(tmp_path):
    path = tmp_path / "active.db"
    prepare(path, 3)

    def grant(c):
        seed_permissions(c)
        c.exec_driver_sql(
            "INSERT INTO core_role_assignment(id,user_id,role_code,asset_group_id,"
            "granted_at) VALUES ('role','x','PM_REVIEWER','x',1)"
        )

    db.write(path, grant)
    saved = backup.backup(path)
    with db.connect(path) as c:
        assert backup.archived_report(saved, "x", "x", current=c) == b"data"
        with pytest.raises(Problem, match="NOT_FOUND"):
            backup.archived_report(saved, "x", "other", current=c)
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            "UPDATE core_role_assignment SET revoked_at=2,revoke_reason='changed' WHERE id='role'"
        ),
    )
    with db.connect(path) as c, pytest.raises(Problem, match="NOT_FOUND"):
        backup.archived_report(saved, "x", "x", current=c)
