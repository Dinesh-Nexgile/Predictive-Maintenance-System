"""Offline, one-way migration and compatibility checks under the CLI maintenance lock."""

import hashlib
import json
import time
from collections.abc import Callable
from uuid import uuid4

from sqlalchemy import Connection

from aimi.core.backup import backup, recover_upgrade
from aimi.core.db import PathLike, check_version, connect, local_path, write
from aimi.core.db.schema import check_integrity, expected_signature, install, signature


def _inspect(db: Connection) -> dict:
    schema = signature(db)
    counts = {}
    for kind, name in schema:
        if kind == "table":
            # Only known table names are queried after checking the schema signature.
            counts[name] = db.exec_driver_sql(f'SELECT count(*) FROM "{name}"').scalar_one()
    return {
        "version": db.exec_driver_sql("PRAGMA user_version").scalar_one(),
        "tables": counts,
        "indexes": sum(kind == "index" for kind, _ in schema),
        "triggers": sum(kind == "trigger" for kind, _ in schema),
        "signature": hashlib.sha256(json.dumps(sorted(schema.items())).encode()).hexdigest(),
    }


def _validate_legacy(db: Connection) -> None:
    for table in ("pm_model_result", "pm_forecast"):
        available = "status='available' OR " if table == "pm_forecast" else ""
        bad = db.exec_driver_sql(f"""
            SELECT 1 FROM {table} WHERE ({available}
                remaining_early IS NOT NULL OR remaining_expected IS NOT NULL
                OR remaining_late IS NOT NULL)
            AND (remaining_early IS NULL OR remaining_expected IS NULL OR remaining_late IS NULL
                 OR remaining_early < 0 OR remaining_expected < remaining_early
                 OR remaining_late < remaining_expected OR remaining_late > 1.7976931348623157e308)
            LIMIT 1
        """).first()
        if bad:
            raise ValueError("INVALID_RUL")


def prediction(db: Connection, result_id: str) -> str | None:
    """Preserve the original historical class code, including deprecated names."""
    return db.exec_driver_sql(
        "SELECT coalesce(problem_class,legacy_class) FROM pm_model_result WHERE id=?",
        (result_id,),
    ).scalar()


def _audit(db: Connection, action: str, identifier: str, info: dict) -> None:
    db.exec_driver_sql(
        """INSERT INTO core_audit_event
           (occurred_at,synthetic_at,action,object_type,object_id,new_json,correlation_id)
           VALUES (?,(SELECT batch_to_at FROM core_feed),?,'migration',?,?,?)""",
        (
            time.time_ns() // 1_000_000,
            action,
            identifier,
            json.dumps({**info, "actor_roles": ["system"]}),
            str(uuid4()),
        ),
    )


def legacy_run(db: Connection, archive: str, *, source: str) -> dict:
    """Retain original import evidence, and fence unacknowledged work for manual review."""
    feed = db.exec_driver_sql("SELECT * FROM core_feed").mappings().first()
    pending = bool(feed and not feed["batch_confirmed"])
    confirmed_at = feed["batch_from_at" if pending else "batch_to_at"] if feed else None
    batch = max(0, feed["batch_no"] - int(pending)) if feed else 0
    checkpoint = {"batch_no": batch, "confirmed_at": confirmed_at}
    imports = db.exec_driver_sql(
        """SELECT id,kind,sha256,accepted_count,rejected_count,imported_at
           FROM core_import_batch ORDER BY imported_at,id"""
    ).mappings()
    now = time.time_ns() // 1_000_000
    run = str(uuid4())
    retired = db.exec_driver_sql(
        """UPDATE core_task SET status='failed',error='LEGACY_REVIEW_REQUIRED',
           lease_until_at=NULL,finished_at=? WHERE status IN ('queued','running')""",
        (now,),
    ).rowcount
    manifest = {
        "source": source,
        "archive": archive,
        "imports": [dict(r) for r in imports],
        "checkpoint": checkpoint,
        "retired_tasks": retired,
        "pending_review": (
            {
                "batch_no": feed["batch_no"],
                "from_at": feed["batch_from_at"],
                "to_at": feed["batch_to_at"],
                "sent": feed["items_sent"],
            }
            if pending
            else None
        ),
    }
    # A feed with no run has no per-slot ledger. Keep the pending interval in the
    # manifest, never advance to an unacknowledged time, and allow no auto-resume.
    db.exec_driver_sql(
        """UPDATE core_feed SET state='paused',batch_no=?,batch_to_at=?,batch_confirmed=1,
           items_sent=CASE WHEN batch_confirmed=0 THEN 0 ELSE items_sent END,
           last_contact_real_at=NULL,version=version+1""",
        (batch, confirmed_at),
    )
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    db.exec_driver_sql(
        """INSERT INTO demo_run (id,seed,fixture,manifest_json,script_digest,state,
           checkpoint_json,started_at) VALUES (?,?,'legacy',?,?,'paused',?,?)""",
        (
            run,
            feed["scenario_seed"] if feed else 0,
            encoded,
            hashlib.sha256(encoded.encode()).hexdigest(),
            json.dumps(checkpoint),
            now,
        ),
    )
    _audit(db, "migration.legacy", run, manifest)
    return checkpoint


_INCOMPATIBLE = """
           status<>'retired' AND NOT EXISTS (
             SELECT 1 FROM demo_profile p WHERE p.id=pm_model_version.profile_id
             AND p.type_id=pm_model_version.component_type_id
           )"""


def needs_refresh(db: Connection) -> bool:
    """Check the current data revision before deciding to migrate a V3 file."""
    from aimi.core.permissions import permissions_need_refresh

    return (
        permissions_need_refresh(db)
        or db.exec_driver_sql("SELECT 1 FROM core_setting WHERE key='urgency'").first() is None
        or db.exec_driver_sql(
            "SELECT 1 FROM pm_model_version WHERE " + _INCOMPATIBLE + " LIMIT 1"
        ).first()
        is not None
    )


def _retire(db: Connection) -> int:
    changed = db.exec_driver_sql(
        "UPDATE pm_model_version SET status='retired' WHERE " + _INCOMPATIBLE
    ).rowcount
    if changed:
        _audit(db, "migration.retire", "3.2", {"incompatible_models": changed})
    return changed


def migrate(
    path: PathLike,
    *,
    seed_permissions: Callable[[Connection], bool] | None = None,
    adopt_feed: bool = False,
) -> dict:
    """Check V3/V3.1 without DDL, or upgrade V2 exactly once.

    The CLI supplies the P1 permission revision. All checks, DDL, data changes and
    audit writes commit together. No replacement of an open live file on error.
    """
    check_version()
    path = local_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    archive = None
    if path.is_file() and path.stat().st_size:
        # A previously opened, empty SQLite file can occupy several pages.
        # It has no application schema or data to preserve as an archive.
        with connect(path) as stored:
            empty = stored.exec_driver_sql("PRAGMA user_version").scalar() == 0 and not signature(
                stored
            )
        if not empty:
            archive = backup(path)

    def apply(db: Connection) -> dict:
        source = db.exec_driver_sql("PRAGMA user_version").scalar_one()
        declared_version = source
        # Some V2 installations used bare §§7.3–7.4 without a version marker.
        # Only the complete V2 signature, never a partial database, qualifies.
        if source == 0 and signature(db):
            if signature(db) != expected_signature(2):
                raise ValueError("SCHEMA_SIGNATURE_MISMATCH")
            db.exec_driver_sql("PRAGMA user_version=2")
            source = 2
        if source:
            check_integrity(db, source)
        before = _inspect(db)
        before["version"] = declared_version
        if source == 2:
            _validate_legacy(db)
        if source != 3:
            install(db, source, 3)
        check_integrity(db, 3)
        # Compare before adding the new run, grant revision or migration evidence.
        migrated = _inspect(db)
        for table, count in before["tables"].items():
            if count != migrated["tables"].get(table):
                raise ValueError("ROW_COUNT_MISMATCH")
        standalone = (
            adopt_feed
            and source == 3
            and before["tables"]["core_feed"]
            and not before["tables"]["demo_run"]
        )
        checkpoint = None
        if source == 2 or standalone:
            checkpoint = legacy_run(db, archive.name, source=f"V{source}")
        retired = _retire(db)
        refreshed = seed_permissions(db) if seed_permissions else False
        if seed_permissions is not None:
            from aimi.core import history, settings

            settings.seed(db, history.system())
        check_integrity(db, 3)
        return {
            "before": before,
            "after": _inspect(db),
            "schema_changed": source != 3,
            "archive": archive.name if archive else None,
            "legacy_checkpoint": checkpoint,
            "models_retired": retired,
            "permissions_changed": refreshed,
            "original_counts_verified": True,
            "foreign_key_check": [],
            "integrity_check": "ok",
            "sqlite": db.exec_driver_sql("SELECT sqlite_version()").scalar_one(),
        }

    report = write(path, apply)
    try:
        with connect(path) as reopened:
            check_integrity(reopened, 3)
    except Exception:
        if archive is not None:
            recover_upgrade(archive, path)
        raise
    return report
