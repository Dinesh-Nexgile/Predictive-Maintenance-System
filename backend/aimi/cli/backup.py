"""Manual backup entry point used by the local supervisor."""

from aimi.core.backup import backup, restore, verify_archive

__all__ = ["backup", "restore", "verify_archive"]
