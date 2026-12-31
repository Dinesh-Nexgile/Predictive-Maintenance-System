"""PM-F05. One unresolved alert per episode, with a durable first warning."""

import json
from datetime import date
from uuid import uuid4

from fastapi import Request, Response

from aimi.core import commands, history, identity, permissions, settings
from aimi.core.clock import iso, parse_instant
from aimi.core.errors import Problem
from aimi.core.identity import Cursor, Filter, Limit
from aimi.core.wire import Page

from . import calendar, playback_repair, recommendations, runs
from .equipment_api import now, routes, transact
from .work_models import (
    Alert,
    AlertDetail,
    AssignAlert,
    CloseAlert,
    ConfirmRepair,
    Level,
    RankedAlert,
    State,
)

router = routes("Alerts")
LEVELS = ("low", "medium", "high", "urgent")
EFFECTS = {
    0: "Asset already unavailable",
    1: "Loss leaves a margin",
    2: "Loss leaves the group at its minimum",
    3: "Loss takes the group below its minimum",
    None: "Minimum unknown. Using the highest loss weight pending review.",
}


def people(c, group, permission="pm.asset.read"):
    return [
        {"id": r.id, "name": r.display_name}
        for r in c.exec_driver_sql(
            """SELECT DISTINCT u.id,u.display_name FROM core_user u
               JOIN core_role_assignment a ON a.user_id=u.id
               WHERE u.status='active' AND a.asset_group_id=? AND a.revoked_at IS NULL
               ORDER BY u.display_name,u.id""",
            (group,),
        )
        if group in permissions.scopes_for(c, r.id).get(permission, ())
    ]


def staff(c, uid, group, permission="pm.asset.read"):
    if group not in permissions.scopes_for(c, uid).get(permission, ()):
        raise Problem(422, "VALIDATION_FAILED", "Choose an active user with access to this group.")


def rank(today, deadline, overdue, breach, severity, effect, importance, gap, weights):
    days = (date.fromisoformat(deadline) - today).days if deadline else None
    if breach or overdue or days is not None and days < 0:
        t = 4
        why = "Maintenance threshold reached" if breach else "Act-by date passed"
    elif days is not None:
        t = 3 if days <= 7 else 2 if days <= 30 else 1
        why = f"Act by {deadline}"
    else:
        t = 3 if severity == "critical" else 2
        why = f"{severity.title()} without a confirmed deadline"
    if gap and importance == 4:
        t = max(t, 3)
        why += ". Critical asset with missing or stale evidence. Prompt inspection."
    score = (
        weights.time_weight * t
        + weights.availability_weight * (3 if effect is None else effect)
        + weights.importance_weight * importance
    )
    level = (
        "urgent"
        if t == 4 or score >= weights.urgent
        else "high"
        if score >= weights.high
        else "medium"
        if score >= weights.medium
        else "low"
    )
    reasons = {
        "T": t,
        "A": effect,
        "I": importance,
        "time": why,
        "availability": EFFECTS[effect],
        "importance": f"Operational importance {importance} of 4",
        "weights": weights.model_dump(),
    }
    return score, level, reasons


_COLUMNS = """SELECT l.*,a.tag,a.asset_group_id,g.code AS 'group',m.name AS component_name,
    u.display_name AS owner_name,n.issue_group,n.severity,n.method,s.timezone"""
_FROM = """ FROM pm_alert l JOIN pm_asset a ON a.id=l.asset_id
 JOIN pm_component m ON m.id=l.component_id AND m.asset_id=l.asset_id
 JOIN pm_asset_group g ON g.id=a.asset_group_id JOIN pm_site s ON s.id=a.site_id
 LEFT JOIN core_user u ON u.id=l.owner_user_id LEFT JOIN pm_anomaly n ON n.id=l.anomaly_id"""
_SCOPE = " WHERE a.asset_group_id IN (SELECT value FROM json_each(?))"
_SORT = """-l.urgency_score,coalesce(l.act_by_date,'~'),-a.operational_importance,
            l.first_identified_at,l.id"""


def find(c, key, scope=None):
    query = _COLUMNS + _FROM
    args = ()
    if scope is not None:
        query += _SCOPE + " AND l.id=?"
        args = (scope.group_json, key)
    else:
        query += " WHERE l.id=?"
        args = (key,)
    row = c.exec_driver_sql(query, args).mappings().first()
    if not row:
        raise Problem(404, "NOT_FOUND")
    return row


def view(row, at):
    data = dict(row)
    reasons = json.loads(data.pop("urgency_reasons_json"))
    today = calendar.local(at, data.pop("timezone")).date().isoformat()
    flags = []
    if row["state"] != "closed":
        if row["review_date"] and row["review_date"] < today:
            flags.append("review_passed")
        if row["first_overdue_act_by_date"] or row["act_by_date"] and row["act_by_date"] < today:
            flags.append("act_by_passed")
        if reasons.get("level_rose"):
            flags.append("level_rose")
    for field in ("first_identified_at", "visible_at", "closed_at"):
        if data[field] is not None:
            data[field] = iso(data[field])
    if reasons.get("evidence_at"):
        reasons["age_hours"] = (at - parse_instant(reasons["evidence_at"])) / calendar.HOUR
    return dict(data, urgency_reasons=reasons, flags=flags)


def _record(c, key, ctx, at, change, before=None, reason=None):
    row = find(c, key)
    snapshot = view(row, at)
    c.exec_driver_sql(
        "INSERT INTO pm_alert_history VALUES(?,?,?,?,?,?)",
        (str(uuid4()), key, at, ctx.uid, change, json.dumps(snapshot)),
    )
    history.record(
        c,
        ctx,
        "alert." + change,
        "alert",
        key,
        group=row["asset_group_id"],
        before=view(before, at) if before else None,
        after=snapshot,
        reason=reason,
    )
    return snapshot


def _change(c, row, ctx, at, change, fields, reason=None):
    # Keys are drawn exclusively from strict command models or explicit internal fields.
    changed = {k: v for k, v in fields.items() if v != row[k]}
    if not changed:
        return view(row, at)
    clause = ",".join(k + "=?" for k in changed)
    c.exec_driver_sql(
        f"UPDATE pm_alert SET {clause},version=version+1 WHERE id=?", (*changed.values(), row["id"])
    )
    return _record(c, row["id"], ctx, at, change, row, reason)


def booking(c, alert_id, ctx, at):
    row = find(c, alert_id)
    if row["state"] == "closed":
        raise Problem(422, "INVALID_TRANSITION")
    return _change(c, row, ctx, at, "booked", {"state": "planned"})


def follow_up(c, alert_id, ctx, at):
    row = find(c, alert_id)
    if row["state"] != "closed":
        _change(c, row, ctx, at, "follow_up", {"state": "acknowledged"})


def _resolve(c, anomaly_id, ctx, at, group):
    if not anomaly_id:
        return
    row = c.exec_driver_sql("SELECT * FROM pm_anomaly WHERE id=?", (anomaly_id,)).one()
    c.exec_driver_sql(
        "UPDATE pm_anomaly SET status='resolved',resolved_at=? WHERE id=?", (at, anomaly_id)
    )
    c.exec_driver_sql(
        "INSERT INTO pm_anomaly_history VALUES(?,?,?,'resolved',?,?,?)",
        (str(uuid4()), anomaly_id, at, row.severity, row.deviation, row.signals_json),
    )
    history.record(
        c,
        ctx,
        "anomaly.resolved",
        "anomaly",
        anomaly_id,
        group=group,
        before={"status": row.status},
        after={"status": "resolved", "resolved_at": iso(at)},
    )


def close_record(c, row, ctx, at, reason, note=None, duplicate_of_id=None):
    _resolve(c, row["anomaly_id"], ctx, at, row["asset_group_id"])
    return _change(
        c,
        row,
        ctx,
        at,
        "closed",
        {
            "state": "closed",
            "closed_at": at,
            "closure_reason": reason,
            "closure_note": note,
            "duplicate_of_id": duplicate_of_id,
        },
        note or reason,
    )


def merge(c, packet, first, second):
    """Release the losing unique key before refining the retained anomaly."""
    ctx = history.system()
    at = packet["cutoff"]
    rows = c.exec_driver_sql(
        """SELECT id,anomaly_id FROM pm_alert WHERE anomaly_id IN (?,?) AND state<>'closed'
           ORDER BY first_identified_at,visible_at,rowid""",
        (first.id, second.id),
    ).all()
    if (
        rows
        and rows[0].anomaly_id == second.id
        or not rows
        and second.detected_at < first.detected_at
    ):
        first, second = second, first
    if len(rows) == 2:
        # A previous duplicate can already refer to the episode being merged.
        # Preserve its closure history and keep every link one hop from the original.
        incoming = (
            c.exec_driver_sql(
                "SELECT id FROM pm_alert WHERE duplicate_of_id=? ORDER BY id", (rows[1].id,)
            )
            .scalars()
            .all()
        )
        for key in incoming:
            _change(
                c,
                find(c, key),
                ctx,
                at,
                "duplicate_relinked",
                {"duplicate_of_id": rows[0].id},
                "Linked original merged after evidence refinement",
            )
        retained = find(c, rows[0].id)
        other = find(c, rows[1].id)
        _change(
            c,
            other,
            ctx,
            at,
            "merged",
            {
                "state": "closed",
                "closure_reason": "duplicate",
                "duplicate_of_id": rows[0].id,
                "closed_at": at,
            },
            "Evidence refined to the same driver",
        )
        today = calendar.local(at, retained["timezone"]).date().isoformat()
        dates = (
            retained["first_overdue_act_by_date"],
            other["first_overdue_act_by_date"],
            other["act_by_date"],
        )
        missed = min((d for d in dates if d and d < today), default=None)
        explanation = "Merged duplicate " + rows[1].id
        if missed and missed != retained["first_overdue_act_by_date"]:
            _change(
                c,
                retained,
                ctx,
                at,
                "refinement",
                {"first_overdue_act_by_date": missed},
                explanation,
            )
        else:
            _record(c, rows[0].id, ctx, at, "refinement", reason=explanation)
    _resolve(c, second.id, ctx, at, packet["asset_group_id"])
    return first


def _evidence_event(c, key, packet, reasons):
    actor = c.exec_driver_sql("""SELECT id FROM core_user WHERE username='ingest_service'
                            AND EXISTS(SELECT 1 FROM demo_run)""").scalar()
    if actor:
        system = history.system()
        ctx = history.Actor(actor, ("INGEST_SERVICE",), system.at, system.correlation_id, None)
        runs.event(
            c,
            ctx,
            "alert.confirmed",
            key,
            at=packet["cutoff"],
            affected=[packet["asset_group_id"]],
            details={
                "component_id": packet["component_id"],
                "epoch": packet["epoch"],
                "methods": reasons["methods"],
                "model_result_id": reasons["model_result_id"],
            },
        )


def publish(c, packet, decision, key, changed):
    episodes = c.exec_driver_sql(
        """SELECT n.*,l.id AS alert_id FROM pm_anomaly n LEFT JOIN pm_alert l
             ON l.anomaly_id=n.id AND l.state<>'closed'
           WHERE n.component_id=? AND n.status<>'resolved'""",
        (packet["component_id"],),
    ).all()
    if not episodes:
        return
    from .capacity import impact

    aid, at = packet["asset_id"], packet["cutoff"]
    effect, details = impact(c, aid, at)
    importance, zone = c.exec_driver_sql(
        """SELECT a.operational_importance,s.timezone FROM pm_asset a
           JOIN pm_site s ON s.id=a.site_id WHERE a.id=?""",
        (aid,),
    ).one()
    forecast = c.exec_driver_sql("SELECT * FROM pm_forecast WHERE id=?", (key,)).one()
    meta = json.loads(forecast.uncertainty_json)
    today = calendar.local(at, zone).date()
    deadline = min(
        filter(None, (forecast.act_by_date, meta.get("formula_act_by_date"))), default=None
    )
    weights = settings.read(c, "urgency").value
    for n in episodes:
        old = find(c, n.alert_id) if n.alert_id else None
        prior = json.loads(old["urgency_reasons_json"]) if old else {}
        dates = [deadline]
        if old:
            dates.extend([old["first_overdue_act_by_date"], old["act_by_date"]])
        overdue = min((d for d in dates if d and d < today.isoformat()), default=None)
        gap = packet["gap"]
        score, level, reasons = rank(
            today,
            deadline,
            overdue,
            meta.get("observed_limit"),
            n.severity,
            effect,
            importance,
            gap,
            weights,
        )
        data = json.loads(n.signals_json)
        if not isinstance(data, dict):
            data = {"signal_ids": data}
        methods = data.get("methods", [n.method])
        signal_ids = data.get("signal_ids", [])
        observed = min(
            (
                ch["samples"][-1]["observed_at"]
                for ch in packet["channels"]
                if ch["signal_id"] in signal_ids and ch["samples"]
            ),
            default=data.get("observed_at", n.detected_at),
        )
        public = {
            k: details[k]
            for k in ("date", "available", "minimum", "margin", "after_loss", "hidden_constraint")
            if isinstance(details, dict) and k in details
        }
        reasons.update(
            capacity=public,
            epoch=packet["epoch"],
            methods=methods,
            assessment_id=decision["model_result_id"],
            model_result_id=data.get("model_result_id", n.model_result_id),
            severity=n.severity,
            issue_group=n.issue_group,
            signal_ids=signal_ids,
            status=n.status,
            evidence_at=iso(observed),
            gap=gap,
            uncertainty=meta.get("uncertainty"),
            q=meta.get("q"),
            forecast_method=forecast.method,
            level_rose=bool(
                old
                and (prior.get("level_rose") or LEVELS.index(level) > LEVELS.index(old["urgency"]))
            ),
        )
        action = old["next_action"] if old else None
        if gap and importance == 4:
            action = "Prompt inspection"
        elif not action:
            action = (
                "Inspect component" if n.issue_group == "unclassified" else "Review recommendation"
            )
        fields = {
            "urgency": level,
            "urgency_score": score,
            "urgency_reasons_json": json.dumps(reasons, sort_keys=True),
            "act_by_date": deadline,
            "first_overdue_act_by_date": overdue,
            "forecast_id": key,
            "next_action": action,
        }
        if old:
            alert_id = old["id"]
            confirmed = set(methods) != set(prior.get("methods", [])) or n.issue_group != prior.get(
                "issue_group"
            )
            _change(
                c, old, history.system(), at, "confirmed" if confirmed else "reassessed", fields
            )
            if confirmed:
                _evidence_event(c, alert_id, packet, reasons)
        else:
            alert_id = str(uuid4())
            previous = c.exec_driver_sql(
                """SELECT l.id FROM pm_alert l JOIN pm_anomaly n ON l.anomaly_id=n.id
                   WHERE l.component_id=? AND n.issue_group=? AND l.state='closed'
                   AND l.duplicate_of_id IS NULL ORDER BY l.closed_at DESC,l.rowid DESC LIMIT 1""",
                (packet["component_id"], n.issue_group),
            ).scalar()
            c.exec_driver_sql(
                """INSERT INTO pm_alert(id,asset_id,component_id,anomaly_id,first_identified_at,
                   visible_at,previous_alert_id,urgency,urgency_score,urgency_reasons_json,act_by_date,
                   first_overdue_act_by_date,forecast_id,next_action) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    alert_id,
                    aid,
                    packet["component_id"],
                    n.id,
                    n.detected_at,
                    at,
                    previous,
                    *fields.values(),
                ),
            )
            _record(c, alert_id, history.system(), at, "opened")
        recommendations.refresh(c, alert_id, n, packet, decision, forecast, deadline)


@router.get("/alerts")
@identity.requires("pm.asset.read")
def worklist(
    request: Request,
    group: Filter = None,
    urgency: Level | None = None,
    owner: Filter = None,
    state: State | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[RankedAlert]:
    def read(c, user, scope):
        clause = _FROM + _SCOPE
        args = [scope.group_json]
        if group:
            clause += " AND (g.id=? OR g.code=?)"
            args.extend([group, group])
        if urgency:
            clause += " AND l.urgency=?"
            args.append(urgency)
        if owner:
            if owner == "unassigned":
                clause += " AND l.owner_user_id IS NULL"
            else:
                clause += " AND l.owner_user_id=?"
                args.append(user.user_id if owner == "me" else owner)
        if state:
            clause += " AND l.state=?"
            args.append(state)
        else:
            clause += " AND l.state<>'closed'"
        total = c.exec_driver_sql("SELECT count(*)" + clause, tuple(args)).scalar()
        if cursor:
            point = c.exec_driver_sql(
                "SELECT " + _SORT + clause + " AND l.id=?", (*args, cursor)
            ).first()
            if not point:
                raise Problem(422, "VALIDATION_FAILED", "Invalid worklist cursor.")
            clause += f" AND ({_SORT})>(?,?,?,?,?)"
            args.extend(point)
        rows = (
            c.exec_driver_sql(
                _COLUMNS + clause + " ORDER BY " + _SORT + " LIMIT ?", (*args, limit + 1)
            )
            .mappings()
            .all()
        )
        at = now(c)
        statuses = playback_repair.review_statuses(c, [r["id"] for r in rows[:limit] if r["state"] != "closed"])
        return {
            "total": total,
            "items": [dict(view(r, at), repair_status=statuses.get(r["id"])) for r in rows[:limit]],
            "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None,
        }

    return identity._read(request, read)


@router.get("/alerts/{id}")
@identity.requires("pm.asset.read")
def detail(id: str, request: Request, response: Response) -> AlertDetail:
    def read(c, user, scope):
        row = find(c, id, scope)
        response.headers["ETag"] = f'"{row["version"]}"'
        events = [
            {
                "change": e.change,
                "occurred_at": iso(e.occurred_at),
                "actor_user_id": e.actor_user_id,
                "snapshot": json.loads(e.snapshot_json),
            }
            for e in c.exec_driver_sql(
                "SELECT * FROM pm_alert_history WHERE alert_id=? ORDER BY occurred_at DESC,rowid DESC",
                (id,),
            )
        ]
        jobs = [
            dict(r)
            for r in c.exec_driver_sql(
                "SELECT id,code,status FROM pm_job WHERE alert_id=? AND asset_id=? ORDER BY rowid DESC",
                (id, row["asset_id"]),
            ).mappings()
        ]
        return dict(
            view(row, now(c)),
            owners=people(c, row["asset_group_id"]),
            history=events,
            jobs=jobs,
            recommendations=recommendations.highlighted(c, id),
            repair_review=playback_repair.review_for(c, id),
        )

    return identity._read(request, read)


def _command(request, response, key, body):
    def check(c, scope):
        row = find(c, key, scope)
        if isinstance(body, CloseAlert) and body.duplicate_of_id:
            target = find(c, body.duplicate_of_id, scope)
            if target["asset_group_id"] != row["asset_group_id"]:
                raise Problem(404, "NOT_FOUND")

    def apply(c, ctx):
        row = find(c, key)
        commands.match(request, row["version"])
        if row["state"] == "closed":
            raise Problem(422, "INVALID_TRANSITION")
        at = now(c)
        if isinstance(body, AssignAlert):
            fields = body.model_dump(exclude_unset=True)
            if not fields or "state" in fields and (not body.state or row["state"] != "open"):
                raise Problem(422, "INVALID_TRANSITION")
            if body.owner_user_id:
                staff(c, body.owner_user_id, row["asset_group_id"])
            return _change(c, row, ctx, at, "updated", fields)
        if body.reason == "other":
            history.required_reason(body.note)
        if body.reason == "duplicate":
            if (
                not body.duplicate_of_id
                or body.duplicate_of_id == key
                or find(c, body.duplicate_of_id)["duplicate_of_id"]
                or c.exec_driver_sql(
                    "SELECT 1 FROM pm_alert WHERE duplicate_of_id=?", (key,)
                ).first()
            ):
                raise Problem(422, "INVALID_TRANSITION", "Choose a distinct original alert.")
        elif body.duplicate_of_id:
            raise Problem(422, "VALIDATION_FAILED")
        return close_record(c, row, ctx, at, body.reason, body.note, body.duplicate_of_id)

    result = transact(request, body.model_dump(exclude_unset=True), apply, preflight=check)
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.patch("/alerts/{id}", dependencies=identity.EDIT)
@identity.requires("pm.alert.manage")
def update(id: str, body: AssignAlert, request: Request, response: Response) -> Alert:
    return _command(request, response, id, body)


@router.post("/alerts/{id}/close", dependencies=identity.EDIT)
@identity.requires("pm.alert.manage")
def close(id: str, body: CloseAlert, request: Request, response: Response) -> Alert:
    return _command(request, response, id, body)


@router.post("/alerts/{id}/confirm-repair", dependencies=identity.EDIT)
@identity.requires("pm.alert.manage")
def confirm_repair(id: str, body: ConfirmRepair, request: Request, response: Response) -> Alert:
    def apply(c, ctx):
        row = find(c, id)
        commands.match(request, row["version"])
        job = playback_repair.job_for_alert(c, id)
        if (
            row["state"] == "closed" or job is None or job.id != body.job_id
            or job.completion_id != body.completion_id or not playback_repair.verified(job)
        ):
            raise Problem(422, "INVALID_TRANSITION", "The latest repair must pass verification before closure.")
        return close_record(
            c, row, ctx, now(c), "confirmed_resolution",
            "Post-repair verification passed for " + job.code + ".",
        )

    result = transact(request, body.model_dump(), apply, preflight=lambda c, scope: find(c, id, scope))
    response.headers["ETag"] = f'"{result["version"]}"'
    return result
