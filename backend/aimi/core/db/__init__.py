"""The only connection factory for the local application database."""

import ctypes
import os
import sqlite3
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from sqlalchemy import URL, Connection, Engine, create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from .schema import check_integrity, install, signature

PathLike = str | os.PathLike[str]
MINIMUM_SQLITE = (3, 51, 3)


def check_version() -> None:
    actual = sqlite3.sqlite_version_info
    if actual < MINIMUM_SQLITE or actual == (3, 52, 0):
        raise RuntimeError("UNSUPPORTED_SQLITE")


def local_path(path: PathLike) -> Path:
    raw = os.fspath(path)
    if raw.startswith(("\\\\", "//", "file:")) or raw in ("", ":memory:"):
        raise ValueError("LOCAL_DISK_REQUIRED")
    resolved = Path(path).resolve()
    if os.name == "nt":
        drive_type = ctypes.windll.kernel32.GetDriveTypeW
        drive_type.argtypes = (ctypes.c_wchar_p,)
        drive_type.restype = ctypes.c_uint
        # Only local fixed, removable or RAM volumes. Check the resolved drive
        # as well so that symlinks and mapped network drives cannot bypass this.
        if resolved.drive.startswith("\\\\") or drive_type(resolved.anchor) not in (2, 3, 6):
            raise ValueError("LOCAL_DISK_REQUIRED")
    elif Path("/proc/self/mountinfo").exists():
        for mount in Path("/proc/self/mountinfo").read_text().splitlines():
            entry, _, fs = mount.partition(" - ")
            if fs.split()[0] in {"nfs", "nfs4", "cifs", "smb3", "9p", "fuse.sshfs"} and (
                resolved.is_relative_to(entry.split()[4].replace(r"\040", " "))
            ):
                raise ValueError("LOCAL_DISK_REQUIRED")
    return resolved


def configure(db: sqlite3.Connection, _pool_record=None) -> None:
    """Run before any transaction, including on connections opened for maintenance."""
    try:
        db.execute("PRAGMA busy_timeout = 5000")
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA journal_mode = WAL").fetchone()
        db.execute("PRAGMA synchronous = FULL")
        # Also prevent the implicit delete in REPLACE from bypassing history triggers.
        db.execute("PRAGMA recursive_triggers = ON")
        expected = {
            "busy_timeout": 5000,
            "trusted_schema": 0,
            "foreign_keys": 1,
            "journal_mode": "wal",
            "synchronous": 2,
            "recursive_triggers": 1,
        }
        for name, value in expected.items():
            if db.execute("PRAGMA " + name).fetchone()[0] != value:
                raise RuntimeError("SQLITE_CONFIGURATION_ERROR")
    except BaseException:
        db.close()
        raise


@lru_cache(maxsize=16)
def _engine(path: Path) -> Engine:
    # Keep no idle connections or open handles across stop, backup or replacement.
    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        poolclass=NullPool,
        connect_args={"autocommit": sqlite3.LEGACY_TRANSACTION_CONTROL},
        hide_parameters=True,
    )
    event.listen(engine, "connect", configure)
    return engine


def connect(path: PathLike) -> Connection:
    check_version()
    return _engine(local_path(path)).connect()


def write[T](path: PathLike, callback: Callable[[Connection], T]) -> T:
    """Run a short SQL-only operation. The callback must not commit or perform I/O."""
    for attempt in range(4):
        try:
            with connect(path) as db:
                db.exec_driver_sql("BEGIN IMMEDIATE")
                try:
                    result = callback(db)
                    db.commit()
                    return result
                except BaseException:
                    db.rollback()
                    raise
        except (OperationalError, sqlite3.OperationalError) as exc:
            cause = getattr(exc, "orig", exc)
            if getattr(cause, "sqlite_errorcode", 0) & 0xFF != sqlite3.SQLITE_BUSY:
                raise
            if attempt == 3:
                from aimi.core.errors import Problem

                raise Problem(503, "DATABASE_BUSY") from None
            time.sleep(0.025 * 2**attempt)
    raise AssertionError("unreachable")


def initialize(path: PathLike) -> None:
    """Install a new file or verify a current one. Upgrade legacy files via migrate."""
    check_version()
    path = local_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    def initialize_locked(db: Connection) -> None:
        version = db.exec_driver_sql("PRAGMA user_version").scalar_one()
        if version == 0 and not signature(db):
            install(db, 0, 3)
        elif version != 3:
            raise ValueError("MIGRATION_REQUIRED")
        check_integrity(db, 3)

    write(path, initialize_locked)
