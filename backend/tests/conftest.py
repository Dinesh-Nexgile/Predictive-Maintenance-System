"""On-disk fixtures. Never fall back to the operator's active database."""

import itertools
from uuid import UUID

import pytest
from aimi.core import db
from aimi.core.clock import Clocks, parse_instant


@pytest.fixture
def fresh_db(tmp_path):
    path = tmp_path / "aimi.db"
    db.initialize(path)
    return path


@pytest.fixture
def clocks():
    return Clocks(
        synthetic=lambda: parse_instant("2026-06-01T06:00:00+05:30"),
        real=lambda: parse_instant("2026-12-01T00:00:00Z"),
    )


@pytest.fixture
def next_id():
    sequence = itertools.count(1)
    return lambda: str(UUID(int=next(sequence)))
