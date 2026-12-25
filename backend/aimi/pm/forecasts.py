"""Scoped forecast, anomaly history and utilization endpoints."""

from uuid import uuid4

from fastapi import Request

from aimi.core import history
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, Cursor, Limit, _read, requires

from .equipment_api import now, routes, transact
from .forecast_models import AnomalyView, ForecastPage, UsagePlan, UsageView

router = routes("Anomalies and forecasts")
SCOPE = "a.asset_group_id IN (SELECT value FROM json_each(?))"


@router.get("/anomalies/{id}")
@requires("pm.asset.read")
def anomaly(id: str, request: Request) -> AnomalyView:
    def select(c, user, scope):
        from .anomalies import view

        row = c.exec_driver_sql(
            f"""SELECT n.*,a.id AS asset_id FROM pm_anomaly n
            JOIN pm_component m ON m.id=n.component_id JOIN pm_asset a ON a.id=m.asset_id
            WHERE n.id=? AND {SCOPE}""",
            (id, scope.group_json),
        ).first()
        if not row:
            raise Problem(404, "NOT_FOUND")
        return view(c, row)

    return _read(request, select)


@router.get("/components/{cid}/forecasts")
@requires("pm.asset.read")
def forecasts(cid: str, request: Request, limit: Limit = 50, cursor: Cursor = None) -> ForecastPage:
    def select(c, user, scope):
        from .forecast_history import page

        row = c.exec_driver_sql(
            f"""SELECT a.id AS asset_id,t.timezone FROM pm_component m
            JOIN pm_asset a ON a.id=m.asset_id JOIN pm_site t ON t.id=a.site_id
            WHERE m.id=? AND {SCOPE}""",
            (cid, scope.group_json),
        ).first()
        if not row:
            raise Problem(404, "NOT_FOUND")
        return page(c, cid, row, now(c), limit, cursor)

    return _read(request, select)


@router.post("/assets/{aid}/usage-plans", dependencies=CREATE, status_code=201)
@requires("pm.planning.manage")
def usage_plan(aid: str, body: UsagePlan, request: Request) -> UsageView:
    def check(c, scope):
        if not c.exec_driver_sql(
            f"SELECT 1 FROM pm_asset a WHERE a.id=? AND {SCOPE}", (aid, scope.group_json)
        ).first():
            raise Problem(404, "NOT_FOUND")

    def apply(c, actor):
        from .pipeline import enqueue_asset

        asset = c.exec_driver_sql("SELECT * FROM pm_asset WHERE id=?", (aid,)).one()
        if body.from_date > body.to_date or asset.usage_unit != "h":
            raise Problem(
                422,
                "VALIDATION_FAILED",
                errors=[
                    {
                        "field": "to_date",
                        "message": "Supply an ordered date range for hourly usage.",
                    }
                ],
            )
        if c.exec_driver_sql(
            """SELECT 1 FROM pm_usage_plan WHERE asset_id=?
             AND from_date<=? AND to_date>=? LIMIT 1""",
            (aid, body.to_date, body.from_date),
        ).first():
            raise Problem(
                422,
                "VALIDATION_FAILED",
                errors=[
                    {"field": "from_date", "message": "These dates overlap an existing usage plan."}
                ],
            )
        key = str(uuid4())
        c.exec_driver_sql(
            """INSERT INTO pm_usage_plan(id,asset_id,from_date,to_date,daily_usage,is_reliable,
            entered_by,entered_at) VALUES(?,?,?,?,?,?,?,?)""",
            (
                key,
                aid,
                body.from_date,
                body.to_date,
                body.daily_usage,
                body.is_reliable,
                actor.uid,
                now(c),
            ),
        )
        result = UsageView(id=key, asset_id=aid, version=1, **body.model_dump()).model_dump()
        history.record(
            c, actor, "usage.create", "asset", aid, group=asset.asset_group_id, after=result
        )
        from .bookings import review

        review(c, actor, "usage", asset_id=aid)
        enqueue_asset(c, aid)
        return result

    return transact(request, body.model_dump(), apply, created=True, preflight=check)
