"""V3 profile, forecast, run and replay guarantees. No DDL in V3.1 or V3.2."""

from aimi.core.db.schema import sql_file
from alembic.operations import Operations

revision = "3"
down_revision = "2"


def upgrade(op: Operations) -> None:
    sql_file(op, "demo.sql")
