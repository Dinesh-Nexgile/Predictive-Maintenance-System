"""On-disk schema contract. All inputs below are synthetic and isolated per case."""

import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from aimi.core import db
from aimi.core.db.schema import check_integrity
from aimi.core.errors import Problem
from sqlalchemy.exc import IntegrityError


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "temporary #1.db"
    db.initialize(path)
    return path


def test_current_schema_and_session_settings(path):
    db.initialize(path)
    for _ in range(2):
        with db.connect(path) as c:
            check_integrity(c, 3)
            for setting, value in {
                "busy_timeout": 5000,
                "journal_mode": "wal",
                "synchronous": 2,
                "foreign_keys": 1,
                "trusted_schema": 0,
                "recursive_triggers": 1,
            }.items():
                assert c.exec_driver_sql("PRAGMA " + setting).scalar() == value
            assert (
                c.exec_driver_sql(
                    "SELECT count(*) FROM pragma_table_list WHERE schema='main' AND strict"
                ).scalar()
                == 81
            )
            assert (
                c.exec_driver_sql(
                    "SELECT count(*) FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL"
                ).scalar()
                == 42
            )
            assert (
                c.exec_driver_sql(
                    "SELECT count(*) FROM sqlite_schema WHERE type='trigger'"
                ).scalar()
                == 43
            )


@pytest.mark.parametrize("version", [(3, 52, 0), (3, 51, 2), (3, 49, 1)])
def test_rejects_loaded_library(monkeypatch, tmp_path, version):
    monkeypatch.setattr(sqlite3, "sqlite_version_info", version)
    with pytest.raises(RuntimeError, match="UNSUPPORTED_SQLITE"):
        db.initialize(tmp_path / "test.db")


@pytest.mark.parametrize(
    "path", [r"\\server\drive\aimi.db", "//host/share", "file:foo", ":memory:"]
)
def test_rejects_nonlocal(path):
    with pytest.raises(ValueError, match="LOCAL_DISK_REQUIRED"):
        db.connect(path)


def test_discard_partial_transaction(path):
    def operation(c):
        c.exec_driver_sql("INSERT INTO core_setting(key,value_json,updated_at) VALUES ('a','{}',0)")
        c.exec_driver_sql(
            "INSERT INTO core_audit_event (occurred_at,action,object_type,object_id,"
            "correlation_id) VALUES (0,'a','a','a','a')"
        )
        c.exec_driver_sql(
            "INSERT INTO core_task(id,kind,payload_json,not_before_at,created_at) "
            "VALUES ('a','a','{}',0,0)"
        )
        c.exec_driver_sql(
            "INSERT INTO core_change_event(occurred_at,topic,object_id) VALUES (0,'a','a')"
        )
        c.exec_driver_sql("INSERT INTO core_setting(key,value_json,updated_at) VALUES ('b','!',0)")

    with pytest.raises(IntegrityError, match="CHECK constraint"):
        db.write(path, operation)
    with db.connect(path) as c:
        for table in ("core_setting", "core_audit_event", "core_task", "core_change_event"):
            assert c.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar() == 0


def test_concurrent_writers_and_bounded_busy(path, monkeypatch):
    def bump(c):
        return c.exec_driver_sql(
            "INSERT INTO core_setting(key,value_json,updated_at) VALUES ('a','{}',0) "
            "ON CONFLICT(key) DO UPDATE SET version=version+1 RETURNING version"
        ).scalar_one()

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(lambda _: db.write(path, bump), range(8))) == list(range(1, 9))
    original = db.connect
    attempts = []

    def impatient(file):
        c = original(file)
        attempts.append(1)
        c.exec_driver_sql("PRAGMA busy_timeout=5")
        return c

    with original(path) as other:
        other.exec_driver_sql("BEGIN IMMEDIATE")
        monkeypatch.setattr(db, "connect", impatient)
        with pytest.raises(Problem, match="DATABASE_BUSY") as failure:
            db.write(path, bump)
        assert failure.value.status == 503 and len(attempts) == 4
    assert db.write(path, bump) == 9


# One minimal valid row per table. Each dependency points at the preceding
# fixture's text key "x" or integer key 1. Nullable fields default to NULL.
EXAMPLES = {
    "core_role": {"scope_kind": "global"},
    "core_task": {"dedupe_key": "x"},
    "core_import_batch": {"kind": "pm_readings"},
    "pm_freshness_rule": {"asset_class": "x"},
    "pm_expected_profile": {"expected_high": 2},
    "pm_maintenance_threshold": {"direction": "above"},
    "pm_availability_record": {"status": "unknown"},
    "pm_assessment": {"condition": "healthy", "basis": "current"},
    "pm_asset_state": {"condition": "healthy", "availability": "unknown"},
    "pm_model_version": {"warning_level": 0.5, "status": "active", "activated_at": 1},
    "pm_model_result": {"method": "formula", "backup_reason": "x"},
    "pm_anomaly": {"status": "active", "severity": "watch", "method": "formula"},
    "pm_anomaly_history": {"change": "opened"},
    "pm_forecast": {
        "status": "unavailable",
        "change_cause": "first",
        "unavailable_reason": "missing",
        "next_review_action": "wait",
    },
    "pm_local_record": {"kind": "warning"},
    "pm_alert": {"urgency": "urgent", "anomaly_id": "x"},
    "pm_action_decision": {"is_override": 0},
    "pm_minimum_requirement": {"site_id": "x"},
    "pm_schedule_evaluation": {"result": "recommended"},
    "pm_job_completion": {"finding": "not_verified"},
    "pm_cost_line": {"kind": "parts", "job_id": "x"},
    "pm_outcome": {"status": "resolved"},
    "pm_cost_assumption_set": {"alternative": "breakdown"},
    "pm_shared_finding_asset": {"result": "unassessed"},
    "pm_prediction_review": {"alert_id": "x"},
    "demo_profile": {"domain": "land", "digest": "1" * 64},
    "demo_run": {"state": "paused", "script_digest": "1" * 64},
    "demo_scenario": {"code": "S01", "days": 7, "state": "paused"},
    "demo_batch": {"state": "reserved"},
    "demo_report": {"kind": "health", "format": "csv", "state": "queued"},
}


def example(raw, table):
    row = {}
    for col in raw.execute(f"PRAGMA table_info({table})"):
        _, name, dtype, required, default, pk = col
        if (required or pk) and default is None:
            if name.endswith("_json"):
                row[name] = "{}"
            elif name == "end_at":
                row[name] = 2
            else:
                row[name] = "x" if dtype == "TEXT" else 1
    return row | EXAMPLES.get(table, {})


def insert(raw, table, fields):
    marks = ",".join("?" for _ in fields)
    raw.execute(
        f"INSERT INTO {table} ({','.join(fields)}) VALUES ({marks})", tuple(fields.values())
    )


# Mutations that need more than one field to hit a conditional CHECK.
SPECIAL = {
    "pm_model_result": [{"method": "model", "problem_class": "normal"}],
    "pm_forecast": [
        {"status": "available", "remaining_early": 1, "remaining_expected": 2, "remaining_late": 3}
    ],
    "pm_cost_assumption_set": [{"alternative": "fixed_interval", "interval_days": 0}],
    "pm_alert": [
        {"state": "closed", "closure_reason": "other"},
        {"state": "closed", "closure_reason": "duplicate", "duplicate_of_id": "x"},
    ],
    "pm_prediction_review": [{"forecast_result": "within"}],
    "demo_batch": [
        {"state": "staged", "received": 1, "missing": 0, "digest": "0" * 64, "import_id": "x"}
    ],
}


def exercise_checks(raw, table, sample):
    mutations = list(SPECIAL.get(table, []))
    for _, name, dtype, *_ in raw.execute(f"PRAGMA table_info({table})"):
        values = [None, -1, 2, 0, 1] if dtype in ("INTEGER", "REAL") else [None, "!", ""]
        if name == "state":
            values.extend(("closed", "ready", "failed", "committed"))
        if name == "status":
            values.append("available")
        mutations.extend({name: v} for v in values)
    rejected = set()
    for change in mutations:
        raw.execute("SAVEPOINT mutation")
        try:
            insert(raw, table, sample | change)
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorname == "SQLITE_CONSTRAINT_CHECK":
                rejected.add(str(exc))
        finally:
            raw.execute("ROLLBACK TO mutation")
            raw.execute("RELEASE mutation")
    return len(rejected)


def exercise_keys(raw, table, sample):
    for _, _, _, key, *_ in raw.execute(f"PRAGMA foreign_key_list({table})"):
        invalid = {key: -99 if key == "observation_id" else "missing"}
        if key == "supersedes_id":
            invalid["correction_reason"] = "reason"
        if key == "overridden_by":
            invalid["override_reason"] = "reason"
        if key == "duplicate_of_id":
            invalid.update(state="closed", closure_reason="duplicate")
        if table == "pm_minimum_requirement" and key != "site_id":
            invalid["site_id"] = None
        if table == "pm_cost_line" and key == "shared_stop_id":
            invalid["job_id"] = None
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            insert(raw, table, sample | invalid)


def test_all_table_constraints_and_immutable_rows(path):
    with db.connect(path) as c:
        c.exec_driver_sql("BEGIN IMMEDIATE")
        raw = c.connection.driver_connection
        missing = {}
        tables = raw.execute(
            "SELECT name,sql FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*' "
            "ORDER BY rowid"
        ).fetchall()
        for table, sql in tables:
            sample = example(raw, table)
            raw.execute("SAVEPOINT valid_row")
            insert(raw, table, sample)
            raw.execute("ROLLBACK TO valid_row")
            raw.execute("RELEASE valid_row")
            exercise_keys(raw, table, sample)
            expected = len(re.findall(r"\bCHECK\s*\(", sql, re.IGNORECASE))
            tested = exercise_checks(raw, table, sample)
            if tested != expected:
                missing[table] = (tested, expected)
            insert(raw, table, sample)
        assert raw.execute("PRAGMA foreign_key_check").fetchall() == []
        for (table,) in raw.execute(
            "SELECT tbl_name FROM sqlite_schema WHERE type='trigger' AND name LIKE '%_no_update'"
        ).fetchall():
            if table in ("demo_batch", "demo_report"):
                continue
            column = next(raw.execute(f"PRAGMA table_info({table})"))[1]
            for sql in (f"UPDATE {table} SET {column}={column}", f"DELETE FROM {table}"):
                with pytest.raises(sqlite3.IntegrityError, match="APPEND_ONLY"):
                    raw.execute(sql)
        # New V3 BEFORE INSERT guards now reject these before baseline checks run.
        assert missing == {"pm_model_result": (7, 9), "pm_forecast": (7, 8)}


def test_classes_bounds_partial_indexes_and_transitions(path):
    with db.connect(path) as c:
        c.exec_driver_sql("BEGIN IMMEDIATE")
        raw = c.connection.driver_connection
        for (table,) in raw.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' "
            "AND name NOT GLOB 'sqlite_*' ORDER BY rowid"
        ).fetchall():
            insert(raw, table, example(raw, table))
        for table, values in [
            ("core_role_assignment", {"id": "y"}),
            ("core_task", {"id": "y"}),
            ("pm_anomaly", {"id": "y"}),
            ("pm_model_version", {"id": "y", "version_no": 2}),
            ("pm_alert", {"id": "y"}),
            ("demo_batch", {"seq": 2, "token": "y"}),
        ]:
            with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
                insert(raw, table, example(raw, table) | values)
        with pytest.raises(sqlite3.IntegrityError, match="cannot store"):
            raw.execute("UPDATE core_user SET failed_login_count='wrong'")
        with pytest.raises(sqlite3.IntegrityError, match="APPEND_ONLY"):
            raw.execute("INSERT OR REPLACE INTO core_audit_event SELECT * FROM core_audit_event")
        raw.execute("INSERT INTO pm_component_type VALUES ('other','other','other')")
        raw.execute("UPDATE pm_failure_mode SET issue_group=''")
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            insert(
                raw,
                "pm_model_result",
                example(raw, "pm_model_result")
                | {"id": "y", "problem_class": "", "failure_mode_id": "x"},
            )
        with pytest.raises(sqlite3.IntegrityError, match="CLASS_PROFILE_MISMATCH"):
            insert(
                raw,
                "pm_model_result",
                example(raw, "pm_model_result") | {"id": "y", "legacy_class": "bearing_wear"},
            )
        with pytest.raises(sqlite3.IntegrityError, match="CLASS_PROFILE_MISMATCH"):
            insert(
                raw,
                "pm_model_result",
                example(raw, "pm_model_result") | {"id": "y", "method": "model"},
            )
        raw.execute("UPDATE pm_failure_mode SET issue_group='x'")
        raw.execute("UPDATE pm_failure_mode SET component_type_id='other'")
        with pytest.raises(sqlite3.IntegrityError, match="CLASS_PROFILE_MISMATCH"):
            insert(
                raw,
                "pm_model_result",
                example(raw, "pm_model_result")
                | {"id": "y", "problem_class": "x", "failure_mode_id": "x"},
            )
        for table in ("pm_model_result", "pm_forecast"):
            for values in ((None, 2, 3), (-1, 2, 3), (3, 2, 1), (1, 2, float("inf"))):
                with pytest.raises(sqlite3.IntegrityError, match="INVALID_RUL"):
                    insert(
                        raw,
                        table,
                        example(raw, table)
                        | dict(
                            zip(
                                ("remaining_early", "remaining_expected", "remaining_late"),
                                values,
                                strict=True,
                            )
                        ),
                    )
        with pytest.raises(sqlite3.IntegrityError, match="INVALID_RUL"):
            insert(raw, "pm_forecast", example(raw, "pm_forecast") | {"status": "available"})
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            raw.execute("UPDATE demo_report SET state='ready',file_bytes=x''")
        raw.execute(
            "UPDATE demo_report SET state='ready',file_bytes=?,digest=?", (b"file", "1" * 64)
        )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            raw.execute(
                "UPDATE demo_batch SET state='staged',received=1,missing=0,import_id='x',digest=?",
                ("1" * 64,),
            )
        raw.execute(
            "UPDATE demo_batch SET state='staged',received=1,missing=0,import_id='x',"
            "digest=?,payload_json='{}'",
            ("1" * 64,),
        )
        raw.execute("UPDATE demo_batch SET state='committed',payload_json=NULL")
        insert(raw, "demo_batch", example(raw, "demo_batch") | {"seq": 2, "token": "y"})
        for table in ("demo_report", "demo_batch"):
            for sql in (f"UPDATE {table} SET state=state", f"DELETE FROM {table}"):
                with pytest.raises(sqlite3.IntegrityError, match="APPEND_ONLY"):
                    raw.execute(sql)
