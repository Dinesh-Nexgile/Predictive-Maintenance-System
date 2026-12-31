"""Verified WAL-aware archives. Restoration requires the supervisor's maintenance lock."""

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from filelock import FileLock
from sqlalchemy import Connection

from aimi.core.db import PathLike, check_version, configure, connect, local_path, write
from aimi.core.db.schema import check_integrity, expected_signature, signature
from aimi.core.errors import Problem

KEEP = 5
_ARCHIVE = re.compile(r"aimi-[0-9]{20}-[0-9a-f]{32}\.db")


def _digest(path: Path) -> str:
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def _sqlite_copy(source: sqlite3.Connection, target: Path) -> None:
    with closing(sqlite3.connect(target)) as dest:
        configure(dest)
        # Copies are private until verified and published. Write directly to the
        # staged file so checkpointing a full-size WAL cannot exhaust the disk.
        if dest.execute("PRAGMA journal_mode = DELETE").fetchone()[0] != "delete":
            raise ValueError("BACKUP_JOURNAL_MODE")
        source.backup(dest, pages=128, sleep=0.05)


@contextmanager
def _snapshot(path: Path) -> Iterator[sqlite3.Connection]:
    # Only sealed, closed copies are ever read in immutable mode. Live files
    # always go through db.connect, which sees committed WAL frames.
    if not path.is_file() or any(
        path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")
    ):
        raise ValueError("ARCHIVE_NOT_SEALED")
    uri = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA query_only=ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        # An unrelated SQLite file can pass integrity_check. It must never
        # count against the five known-good installation archives.
        if version not in (0, 2, 3):
            raise ValueError("UNSUPPORTED_SCHEMA")
        if signature(db) != expected_signature(version or 2):
            raise ValueError("SCHEMA_SIGNATURE_MISMATCH")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("BACKUP_INTEGRITY_FAILED")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("BACKUP_FOREIGN_KEY_FAILED")
        yield db


def _metadata(db: sqlite3.Connection) -> dict:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    run = None
    if "demo_run" in tables:
        run = db.execute("SELECT id, checkpoint_json FROM demo_run").fetchone()
    checkpoint = json.loads(run[1]) if run else {}
    if "core_feed" in tables:
        feed = db.execute(
            "SELECT batch_no,batch_confirmed,batch_from_at,batch_to_at FROM core_feed"
        ).fetchone()
        if feed:
            confirmed = {
                "batch_no": max(0, feed[0] - int(not feed[1])),
                "confirmed_at": feed[3] if feed[1] else feed[2],
            }
            if not isinstance(checkpoint, dict) or any(
                key in checkpoint and checkpoint[key] != value for key, value in confirmed.items()
            ):
                raise ValueError("ARCHIVE_CHECKPOINT_MISMATCH")
            checkpoint = checkpoint or confirmed
    return {"schema": version, "run_id": run[0] if run else None, "checkpoint": checkpoint}


def verify_archive(archive: PathLike) -> dict:
    check_version()
    file = local_path(archive)
    info = json.loads(file.with_suffix(".json").read_text(encoding="utf-8"))
    if not isinstance(info, dict) or info.get("sha256") != _digest(file):
        raise ValueError("ARCHIVE_CHECKSUM_FAILED")
    with _snapshot(file) as db:
        expected = _metadata(db)
        # Compare typed JSON, including required null fields. Python's equality
        # considers 3.0 equal to 3 and False equal to 0.
        if not info.keys() >= expected.keys() or json.dumps(
            {k: info[k] for k in expected}, sort_keys=True
        ) != json.dumps(expected, sort_keys=True):
            raise ValueError("ARCHIVE_METADATA_MISMATCH")
    return info


def _rotate(folder: Path) -> None:
    files = sorted(folder.glob("aimi-*.db"), reverse=True)
    # No file can be evicted at or below the limit. The published copy
    # already passed _snapshot. Never reuse a previous verification to delete.
    if len(files) <= KEEP:
        return
    verified = 0
    for file in files:
        if not _ARCHIVE.fullmatch(file.name) or file.is_symlink():
            continue
        try:
            verify_archive(file)
        except OSError, sqlite3.Error, ValueError:
            # Never delete an unrelated, unrecognised or damaged file.
            continue
        verified += 1
        if verified > KEEP:
            file.unlink()
            file.with_suffix(".json").unlink(missing_ok=True)


def _replace(candidate: Path, target: Path) -> None:
    if any(Path(str(target) + ext).exists() for ext in ("-wal", "-shm", "-journal")):
        raise ValueError("DATABASE_BUSY")
    candidate.replace(target)


def recover_upgrade(archive: Path, target: Path) -> None:
    """Undo a failed post-commit migration check before accepting any new work.

    Unlike manual restore, this reinstates the exact old file's contents,
    including the old revision and token. Caller holds the maintenance lock.
    """
    meta = verify_archive(archive)
    with tempfile.TemporaryDirectory(prefix=".undo-", dir=target.parent) as work:
        candidate = Path(work) / "previous.db"
        with _snapshot(archive) as old:
            _sqlite_copy(old, candidate)
        with _snapshot(candidate) as db:
            if _metadata(db) != {k: meta[k] for k in ("schema", "run_id", "checkpoint")}:
                raise ValueError("RESTORE_VERIFICATION_FAILED")
        _replace(candidate, target)


def backup(path: PathLike) -> Path:
    """Snapshot the committed database, with a manifest from the copy itself."""
    return _publish_backup(local_path(path))


def _publish_backup(source: Path, replacement: Path | None = None) -> Path:
    """Publish the verified copy before installing an optional restore candidate."""
    if not source.is_file():
        raise FileNotFoundError("DATABASE_MISSING")
    folder = local_path(source.parent / "archive")
    if folder.parent != source.parent:
        raise ValueError("INVALID_ARCHIVE_LOCATION")
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pending-", dir=folder) as work:
        copy = Path(work) / "copy.db"
        with connect(source) as live:
            _sqlite_copy(live.connection.driver_connection, copy)
        with _snapshot(copy) as snapshot:
            manifest = _metadata(snapshot)
        manifest["sha256"] = _digest(copy)
        info = copy.with_suffix(".json")
        with info.open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        # Independent snapshots may proceed together. Serialize only publication
        # and rotation, including for callers outside the application supervisor.
        with FileLock(str(folder / ".retention.lock"), timeout=30):
            final = folder / f"aimi-{time.time_ns():020d}-{uuid4().hex}.db"
            info.replace(final.with_suffix(".json"))
            try:
                copy.replace(final)
                if replacement is not None:
                    # Do not evict the selected archive until replacement succeeds.
                    _replace(replacement, source)
            except BaseException:
                final.unlink(missing_ok=True)
                final.with_suffix(".json").unlink(missing_ok=True)
                raise
            _rotate(folder)
    return final


def archived_report(
    archive: PathLike,
    report_id: str,
    requester: str,
    *,
    current: Connection,
) -> bytes:
    """Authorize against the live database only, even if the archive records greater access."""
    from aimi.core.permissions import scopes_for

    verify_archive(archive)
    with _snapshot(local_path(archive)) as db:
        row = db.execute(
            "SELECT kind,scope_json FROM demo_report WHERE id=? AND requester_id=? AND state='ready'",
            (report_id, requester),
        ).fetchone()
        if not row:
            raise Problem(404, "NOT_FOUND")
        scope = json.loads(row[1])
        if isinstance(scope, dict):
            scope = scope.get("scope_ids")
        grants = scopes_for(current, requester)
        if (
            not isinstance(scope, list)
            or not scope
            or not all(isinstance(i, str) and i for i in scope)
            or not set(scope) <= set(grants.get("pm.asset.read", ()))
            or (row[0] == "history" and not set(scope) <= set(grants.get("pm.history.read", ())))
        ):
            raise Problem(404, "NOT_FOUND")
        data, digest = db.execute(
            "SELECT file_bytes,digest FROM demo_report WHERE id=?", (report_id,)
        ).fetchone()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("REPORT_CHECKSUM_FAILED")
        return data


def _restore_tasks(db: Connection, run_id: str) -> None:
    """Renew durable worker inputs without reviving a lease from the source run."""
    tasks = db.exec_driver_sql(
        """SELECT * FROM core_task
           WHERE status IN ('queued','running') AND run_id=(SELECT id FROM demo_run)
             AND json_type(payload_json,'$.version')='integer'
             AND json_extract(payload_json,'$.version')>=1
             AND json_type(payload_json,'$.input')='object'
           ORDER BY json_extract(payload_json,'$.version') DESC,rowid DESC"""
    ).all()
    db.exec_driver_sql("DELETE FROM core_task WHERE status IN ('queued','running')")
    renewed = set()
    for task in tasks:
        key = task.dedupe_key
        if key is not None:
            # A processing task may already have a newer queued successor.
            # Keep its most recent revision under the new run's namespace.
            if key in renewed:
                continue
            renewed.add(key)
            prior, kind, resource = json.loads(key)
            if prior != task.run_id or kind != task.kind:
                raise ValueError("RESTORE_VERIFICATION_FAILED")
            key = json.dumps([run_id, kind, resource])
        payload = json.loads(task.payload_json)
        payload.pop("lease", None)
        db.exec_driver_sql(
            """INSERT INTO core_task
               (id,kind,payload_json,dedupe_key,not_before_at,created_at,run_id)
               VALUES(?,?,?,?,?,?,?)""",
            (
                task.id,
                task.kind,
                json.dumps(payload),
                key,
                task.not_before_at,
                task.created_at,
                run_id,
            ),
        )


def _paused_checkpoint(checkpoint: dict) -> dict:
    """Only committed work survives. Restored sessions cannot authorize future commands."""
    saved = deepcopy(checkpoint)
    saved.pop("pending", None)
    playback = saved.get("playback", {})
    if playback.get("state") in {"running", "paused"}:
        playback.update(state="paused", message="Archive restored. Sign in and renew consent.")
        playback.pop("intent", None)
        playback.pop("hold_reserved", None)
        marks = playback.get("marks", {})
        if "booking" not in marks:
            marks.pop("evaluate", None)
        saved.pop("next_action_at", None)
    return saved


def _rebind_copy(db: Connection, run_id: str, checkpoint: dict) -> None:
    """Rebuild run links on an isolated, schema-verified replacement only.

    Copy protected rows into the replacement with their new foreign key rather
    than attempting to UPDATE append-only events, reports or batch records.
    """
    db.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
    # An open reservation belongs to a revoked lease. Restoring it while
    # paused would queue Start behind an interval that can never finish.
    staged = (
        db.exec_driver_sql("DELETE FROM demo_batch WHERE state<>'committed' RETURNING import_id")
        .scalars()
        .all()
    )
    for import_id in staged:
        if import_id is not None:
            db.exec_driver_sql("DELETE FROM core_import_batch WHERE id=?", (import_id,))
    _restore_tasks(db, run_id)
    for table in ("demo_batch", "demo_report", "demo_event"):
        definitions = (
            db.exec_driver_sql(
                "SELECT sql FROM sqlite_schema WHERE tbl_name=? AND sql IS NOT NULL "
                "ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END",
                (table,),
            )
            .scalars()
            .all()
        )
        columns = [r[1] for r in db.exec_driver_sql(f"PRAGMA table_info({table})")]
        columns[columns.index("run_id")] = "?"
        db.exec_driver_sql(f"ALTER TABLE {table} RENAME TO restore_source")
        db.exec_driver_sql(definitions[0])
        db.exec_driver_sql(
            f"INSERT INTO {table} SELECT {','.join(columns)} FROM restore_source", (run_id,)
        )
        db.exec_driver_sql("DROP TABLE restore_source")
        for definition in definitions[1:]:
            db.exec_driver_sql(definition)
    db.exec_driver_sql("UPDATE demo_scenario SET run_id=?", (run_id,))
    db.exec_driver_sql(
        "UPDATE demo_scenario SET state='paused', version=version+1 WHERE state='running'"
    )
    db.exec_driver_sql("UPDATE core_task SET run_id=? WHERE run_id IS NOT NULL", (run_id,))
    db.exec_driver_sql(
        "UPDATE demo_run SET id=?,state='paused',version=version+1,checkpoint_json=?",
        (run_id, json.dumps(checkpoint)),
    )


def restore(archive: PathLike, path: PathLike, *, actor_id: str | None = None) -> str | None:
    """Restore a V3 backup after writers have drained. Return the new run ID, if initialized."""
    source, target = local_path(archive), local_path(path)
    if source == target or _ARCHIVE.fullmatch(target.name):
        raise ValueError("INVALID_RESTORE_TARGET")
    meta = verify_archive(source)
    if meta["schema"] != 3:
        raise ValueError("MIGRATION_REQUIRED")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=target.parent) as folder:
        candidate = Path(folder) / "restore.db"
        with _snapshot(source) as snapshot:
            _sqlite_copy(snapshot, candidate)
        with _snapshot(candidate) as staged:
            if _metadata(staged) != {k: meta[k] for k in ("schema", "run_id", "checkpoint")}:
                raise ValueError("RESTORE_VERIFICATION_FAILED")
        run_id = str(uuid4()) if meta["run_id"] else None
        checkpoint = _paused_checkpoint(meta["checkpoint"])
        previous = 0
        if target.is_file():
            with connect(target) as db:
                previous = db.exec_driver_sql("SELECT run_no FROM core_feed").scalar() or 0
                if db.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)").one()[0]:
                    raise ValueError("DATABASE_BUSY")

        def prepare(db: Connection) -> None:
            check_integrity(db, 3)
            db.exec_driver_sql("DELETE FROM core_session")
            db.exec_driver_sql("DELETE FROM core_idempotency")
            if run_id:
                _rebind_copy(db, run_id, checkpoint)
            else:
                db.exec_driver_sql("DELETE FROM core_task WHERE status IN ('queued','running')")
            db.exec_driver_sql(
                "UPDATE core_feed SET state='paused',run_no=max(run_no,?)+1,"
                "batch_no=max(0,batch_no-(1-batch_confirmed)),"
                "batch_to_at=CASE WHEN batch_confirmed THEN batch_to_at ELSE batch_from_at END,"
                "items_sent=CASE WHEN batch_confirmed THEN items_sent ELSE 0 END,batch_confirmed=1,"
                "last_contact_real_at=NULL,version=version+1",
                (previous,),
            )
            db.exec_driver_sql(
                "INSERT INTO core_audit_event (occurred_at,actor_user_id,action,object_type,"
                "object_id,new_json,correlation_id,synthetic_at) VALUES (?,?,'restore','archive',"
                "?,?,?,(SELECT batch_to_at FROM core_feed))",
                (
                    time.time_ns() // 1_000_000,
                    actor_id,
                    source.name,
                    json.dumps(
                        {
                            "original_run": meta["run_id"],
                            "run_id": run_id,
                            "actor_roles": ["system"] if actor_id is None else [],
                        }
                    ),
                    str(uuid4()),
                ),
            )
            check_integrity(db, 3)

        write(candidate, prepare)
        with _snapshot(candidate) as prepared:
            actual = _metadata(prepared)
            if actual["run_id"] != run_id or actual["checkpoint"] != checkpoint:
                raise ValueError("RESTORE_VERIFICATION_FAILED")
        if target.is_file():
            _publish_backup(target, candidate)
        else:
            _replace(candidate, target)
    return run_id
