"""Failure injection and repeatability checks on disposable, local files."""

import json
import sqlite3
from contextlib import closing

import pytest
from aimi.cli.migrate import migrate
from aimi.core import backup, db
from aimi.core.db import schema
from test_db_maintenance import prepare


@pytest.mark.parametrize("change", ["missing-null", "number-type", "sidecar"])
def test_unsealed_or_incomplete_archive_rejected(tmp_path, change):
    path = tmp_path / "demo.db"
    db.initialize(path)
    saved = backup.backup(path)
    manifest = saved.with_suffix(".json")
    info = json.loads(manifest.read_text())
    if change == "missing-null":
        del info["run_id"]
    elif change == "number-type":
        info["schema"] = 3.0
    else:
        saved.with_name(saved.name + "-journal").write_bytes(b"dirty")
    manifest.write_text(json.dumps(info))
    with pytest.raises(ValueError, match="ARCHIVE_"):
        backup.verify_archive(saved)


def test_unrecognized_database_cannot_rotate_good_copies(tmp_path):
    source = tmp_path / "real.db"
    db.initialize(source)
    retained = [backup.backup(source) for _ in range(5)]
    foreign = tmp_path / "foreign.db"
    with closing(sqlite3.connect(foreign)) as unrelated:
        unrelated.execute("CREATE TABLE other(payload TEXT) STRICT")
        unrelated.execute("PRAGMA user_version=3")
    with pytest.raises(ValueError, match="SCHEMA_SIGNATURE_MISMATCH"):
        migrate(foreign)
    assert all(file.exists() for file in retained)
    assert set((tmp_path / "archive").glob("*.db")) == set(retained)


def test_metadata_and_restored_clock_use_last_confirmed_period(tmp_path):
    path = tmp_path / "source.db"
    prepare(path, 3)
    db.write(path, lambda c: c.exec_driver_sql("UPDATE demo_run SET checkpoint_json='{}'"))
    saved = backup.backup(path)
    assert backup.verify_archive(saved)["checkpoint"] == {"batch_no": 7, "confirmed_at": 800}
    target = tmp_path / "target.db"
    first = backup.restore(saved, target)
    second = backup.restore(saved, target)
    assert first and second and first != second
    with db.connect(target) as c:
        assert c.exec_driver_sql(
            "SELECT run_no,state,batch_no,batch_to_at,batch_confirmed FROM core_feed"
        ).one() == (3, "paused", 7, 800, 1)
        assert c.exec_driver_sql("SELECT id FROM demo_run").scalar() == second
        assert c.exec_driver_sql("SELECT count(*) FROM core_session").scalar() == 0
        assert c.exec_driver_sql("SELECT DISTINCT run_id FROM demo_event").scalar() == second
        schema.check_integrity(c, 3)
    assert backup.verify_archive(saved)["run_id"] == "x"


def test_changed_checkpoint_in_staged_restore_cannot_replace_live_file(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    prepare(source, 3)
    saved = backup.backup(source)
    target = tmp_path / "target.db"
    db.initialize(target)
    original = backup._sqlite_copy

    def wrong_checkpoint(src, dest):
        original(src, dest)
        if dest.name == "restore.db":
            db.write(
                dest,
                lambda c: c.exec_driver_sql(
                    """UPDATE demo_run SET checkpoint_json='{"sequence":12}'"""
                ),
            )

    monkeypatch.setattr(backup, "_sqlite_copy", wrong_checkpoint)
    with pytest.raises(ValueError, match="RESTORE_VERIFICATION_FAILED"):
        backup.restore(saved, target)
    with db.connect(target) as c:
        assert c.exec_driver_sql("SELECT count(*) FROM demo_run").scalar() == 0


def test_failure_during_restore_preserves_selected_archive_and_retention(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    prepare(source, 3)
    prior = [backup.backup(source) for _ in range(5)]

    def failed_install(*args):
        raise OSError("replacement blocked")

    monkeypatch.setattr(backup, "_replace", failed_install)
    with pytest.raises(OSError, match="replacement blocked"):
        backup.restore(prior[0], source)
    assert prior[0].exists()
    assert backup.verify_archive(prior[0])["run_id"] == "x"
    assert len(list(prior[0].parent.glob("aimi-*.db"))) == 5


@pytest.mark.parametrize("version", [0, 2, 3, 99])
def test_unknown_or_partial_signature_does_not_change_the_source(tmp_path, version):
    source = tmp_path / "legacy.db"
    with closing(sqlite3.connect(source)) as c:
        c.execute("CREATE TABLE core_user (id TEXT PRIMARY KEY) STRICT")
        c.execute(f"PRAGMA user_version={version}")
    with pytest.raises(ValueError, match="SCHEMA_SIGNATURE_MISMATCH|UNSUPPORTED_SCHEMA"):
        migrate(source)
    with db.connect(source) as c:
        assert c.exec_driver_sql("PRAGMA user_version").scalar() == version
        assert set(schema.signature(c)) == {("table", "core_user")}


def test_empty_unversioned_file_accepts_fresh_migration(tmp_path):
    path = tmp_path / "empty.db"
    with db.connect(path) as c:
        c.exec_driver_sql("VACUUM")
    assert path.stat().st_size > 0
    assert migrate(path)["after"]["version"] == 3


def test_unmarked_baseline_preserves_original_version_in_report(tmp_path):
    path = tmp_path / "unmarked.db"
    prepare(path, 2)
    db.write(path, lambda c: c.exec_driver_sql("PRAGMA user_version=0"))
    report = migrate(path)
    assert report["before"]["version"] == 0
    assert report["after"]["version"] == 3
    assert report["legacy_checkpoint"] == {"batch_no": 7, "confirmed_at": 800}
    assert backup.verify_archive(tmp_path / "archive" / report["archive"])["schema"] == 0
