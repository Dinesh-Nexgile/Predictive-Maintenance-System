"""Resolve related operational audit events inside the caller's group scope."""

from fastapi import Request

from aimi.core import history
from aimi.core.history import AuditPage
from aimi.core.identity import Cursor, Filter, Limit, _read, requires

from .equipment_api import routes

router = routes("Identity and administration")


def related(c, scope, asset, job):
    links = {"asset": [], "job": []}
    if asset:
        row = c.exec_driver_sql(
            """SELECT id FROM pm_asset WHERE (id=? OR tag=?)
            AND asset_group_id IN (SELECT value FROM json_each(?)) ORDER BY id=? DESC LIMIT 1""",
            (asset, asset, scope.group_json, asset),
        ).first()
        if row:
            asset = row.id
            links["asset"] = [
                tuple(v)
                for v in c.exec_driver_sql(
                    """
                SELECT 'job', id FROM pm_job WHERE asset_id=?
                UNION ALL SELECT 'component', id FROM pm_component WHERE asset_id=?
                UNION ALL SELECT 'alert', id FROM pm_alert WHERE asset_id=?
                UNION ALL SELECT 'booking', b.id FROM pm_booking b
                  JOIN pm_job j ON j.id=b.job_id WHERE j.asset_id=?
                UNION ALL SELECT 'recommendation', r.id FROM pm_recommendation r
                  JOIN pm_alert a ON a.id=r.alert_id WHERE a.asset_id=?
                UNION ALL SELECT 'action_decision',action_decision_id FROM pm_job WHERE asset_id=?
            """,
                    (asset,) * 6,
                )
            ]
    if job:
        row = c.exec_driver_sql(
            """SELECT j.id,j.alert_id,j.action_decision_id,
                d.recommendation_id,b.id AS booking_id FROM pm_job j
                JOIN pm_asset a ON j.asset_id=a.id
                JOIN pm_action_decision d ON j.action_decision_id=d.id
                LEFT JOIN pm_booking b ON b.job_id=j.id
                WHERE (j.id=? OR j.code=?) AND a.asset_group_id IN (SELECT value FROM json_each(?))
                ORDER BY j.id=? DESC LIMIT 1""",
            (job, job, scope.group_json, job),
        ).first()
        if row:
            job = row.id
            links["job"] = [
                (kind, row._mapping[kind + "_id"])
                for kind in ("alert", "recommendation", "action_decision", "booking")
                if row._mapping[kind + "_id"]
            ]
    return {"asset": asset, "job": job, "related_objects": links}


@router.get("/history")
@requires("pm.history.read")
def scoped_history(
    request: Request,
    actor: Filter = None,
    action: Filter = None,
    asset: Filter = None,
    job: Filter = None,
    limit: Limit = 50,
    cursor: Cursor = None,
    decisions_only: bool = False,
) -> AuditPage:
    return _read(
        request,
        lambda c, _, scope: history.search(
            c,
            scope,
            actor=actor,
            action=action,
            limit=limit,
            cursor=cursor,
            decisions_only=decisions_only,
            **related(c, scope, asset, job),
        ),
    )
