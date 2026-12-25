"""Only reviewed operating settings are visible to a platform administrator."""

from sqlalchemy.engine import Connection

from . import history
from .errors import Problem
from .identity_models import SettingView, UpdateSetting, Urgency

DEFAULT = Urgency(
    time_weight=3, availability_weight=2, importance_weight=1, medium=8, high=12, urgent=16
)


def seed(c: Connection, ctx: history.Actor) -> None:
    created = c.exec_driver_sql(
        "INSERT OR IGNORE INTO core_setting(key,value_json,updated_at) VALUES ('urgency',?,?)",
        (DEFAULT.model_dump_json(), ctx.at),
    ).rowcount
    if created:
        history.record(
            c,
            ctx,
            "setting.seed",
            "setting",
            "urgency",
            after={"value": DEFAULT.model_dump(), "version": 1},
        )


def read(c: Connection, key: str) -> SettingView:
    if key != "urgency":
        raise Problem(404, "NOT_FOUND")
    row = c.exec_driver_sql(
        "SELECT value_json,version FROM core_setting WHERE key=?", (key,)
    ).first()
    if row is None:
        raise Problem(404, "NOT_FOUND")
    return SettingView(
        key=key, value=Urgency.model_validate_json(row.value_json), version=row.version
    )


def update(
    c: Connection, ctx: history.Actor, previous: SettingView, body: UpdateSetting
) -> SettingView:
    reason = history.required_reason(body.reason)
    c.exec_driver_sql(
        """UPDATE core_setting SET value_json=?,updated_by=?,updated_at=?,version=version+1
           WHERE key=?""",
        (body.value.model_dump_json(), ctx.uid, ctx.at, previous.key),
    )
    result = read(c, previous.key)
    history.record(
        c,
        ctx,
        "setting.update",
        "setting",
        previous.key,
        before=previous.model_dump(),
        after=result.model_dump(),
        reason=reason,
    )
    return result
