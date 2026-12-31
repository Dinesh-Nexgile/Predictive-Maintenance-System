"""Persist the presenter’s inference choice in the existing demo settings store."""

from typing import Literal

DemoMode = Literal["synthetic_fallback", "trained_models"]


def selected(c):
    row = c.exec_driver_sql(
        """SELECT json_extract(value_json,'$.mode'),version
        FROM core_setting WHERE key='demo_inference'"""
    ).first()
    return tuple(row) if row else (None, None)
