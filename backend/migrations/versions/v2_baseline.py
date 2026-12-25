"""V2 platform and PM baseline, including ED-18."""

from aimi.core.db.schema import sql_file
from alembic.operations import Operations

revision = "2"
down_revision = None

IMMUTABLE = (
    "core_audit_event",
    "pm_availability_record",
    "pm_assessment",
    "pm_model_result",
    "pm_anomaly_history",
    "pm_forecast",
    "pm_recommendation",
    "pm_recommendation_evidence",
    "pm_action_decision",
    "pm_alert_history",
    "pm_booking_revision",
    "pm_job_completion",
    "pm_outcome",
    "pm_cost_assumption_set",
    "pm_prediction_review",
    "pm_local_record",
)


def upgrade(op: Operations) -> None:
    sql_file(op, "platform.sql")
    sql_file(op, "maintenance.sql")
    for table in IMMUTABLE:
        for action in ("UPDATE", "DELETE"):
            op.get_bind().exec_driver_sql(
                f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY'); END;"
            )
    op.get_bind().exec_driver_sql("PRAGMA user_version=2")
