"""Alembic revision graph backed by SQLite's native schema version.

Both a clean installation and a V2 upgrade run inside one caller-owned SQL
transaction. A separate non-STRICT alembic_version table would violate §7.
"""

import re
import sqlite3
from functools import cache
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, create_engine

MIGRATIONS = Path(__file__).resolve().parents[3] / "migrations"
COUNTS = {2: (75, 39, 32), 3: (81, 42, 43)}


def sql_file(op: Operations, name: str) -> None:
    # executescript issues an implicit commit. complete_statement also handles
    # the semicolons inside trigger bodies without breaking atomicity.
    pending = ""
    for line in (MIGRATIONS / name).read_text(encoding="utf-8").splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            op.get_bind().exec_driver_sql(pending)
            pending = ""
    if pending.strip():
        raise ValueError("INCOMPLETE_MIGRATION")


def install(db: Connection, source: int, target: int) -> None:
    if (source, target) not in ((0, 2), (0, 3), (2, 3)):
        raise ValueError("UNSUPPORTED_MIGRATION")
    if db.exec_driver_sql("PRAGMA user_version").scalar_one() != source:
        raise ValueError("VERSION_MISMATCH")
    if source == 0 and signature(db):
        raise ValueError("DATABASE_NOT_EMPTY")
    scripts = ScriptDirectory(str(MIGRATIONS))
    op = Operations(MigrationContext.configure(db))
    revisions = scripts.iterate_revisions(str(target), str(source) if source else "base")
    for step in reversed(list(revisions)):
        step.module.upgrade(op)
        if str(db.exec_driver_sql("PRAGMA user_version").scalar_one()) != step.revision:
            raise RuntimeError("REVISION_NOT_APPLIED")


def signature(db: Connection | sqlite3.Connection) -> dict[tuple[str, str], str]:
    """Compare full definitions, including CHECKs, partial indexes and trigger conditions."""
    execute = db.execute if isinstance(db, sqlite3.Connection) else db.exec_driver_sql
    rows = execute("""
        SELECT type, name, sql FROM sqlite_schema
        WHERE name NOT GLOB 'sqlite_*' AND sql IS NOT NULL ORDER BY type, name
    """)
    # Whitespace and comments in a DDL script are immaterial. Preserve string literals.
    return {
        (kind, name): " ".join(re.findall(r"'(?:''|[^'])*'|[\w]+|\S", re.sub(r"--[^\n]*", "", sql)))
        for kind, name, sql in rows
    }


@cache
def expected_signature(version: int) -> dict[tuple[str, str], str]:
    # Build the comparison schema on the same SQLite library, never from the
    # candidate file. This is DDL compilation only, with no application data.
    engine = create_engine("sqlite://")
    try:
        with engine.connect() as db:
            db.exec_driver_sql("BEGIN IMMEDIATE")
            install(db, 0, version)
            return signature(db)
    finally:
        engine.dispose()


def check_integrity(db: Connection, version: int) -> None:
    if version not in COUNTS or db.exec_driver_sql("PRAGMA user_version").scalar_one() != version:
        raise ValueError("UNSUPPORTED_SCHEMA")
    objects = signature(db)
    counts = tuple(
        sum(kind == item for kind, _ in objects) for item in ("table", "index", "trigger")
    )
    if counts != COUNTS[version] or objects != expected_signature(version):
        raise ValueError("SCHEMA_SIGNATURE_MISMATCH")
    if (
        db.exec_driver_sql(
            "SELECT count(*) FROM pragma_table_list WHERE schema='main' "
            "AND name NOT GLOB 'sqlite_*' AND strict=1"
        ).scalar_one()
        != counts[0]
    ):
        raise ValueError("NON_STRICT_TABLE")
    if db.exec_driver_sql("PRAGMA integrity_check").scalars().all() != ["ok"]:
        raise ValueError("INTEGRITY_CHECK_FAILED")
    if db.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise ValueError("FOREIGN_KEY_CHECK_FAILED")
