"""PM-F07. Technician assignment, recorded work, immutable corrections and outcomes."""

import json
from uuid import uuid4

from fastapi import Request, Response

from aimi.core import commands, history, identity, permissions
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import Cursor, Filter, Limit
from aimi.core.wire import Page

from . import alerts, playback_repair, reviews, runs, subsystems, verification
from .equipment_api import now, routes, transact
from .work_models import AssignJob, Complete, Correction, Job, JobDetail, JobStatus, Override, Start

router = routes("Maintenance work")
EXECUTE = "pm.job.execute"
CONFIRM = "pm.schedule.confirm"
_SELECT = """SELECT j.*,a.tag,a.asset_group_id,g.code AS 'group',m.name AS component_name,
 t.code AS profile,u.display_name AS owner_name,v.display_name AS technician_name,
 o.name AS action_name,CASE WHEN o.failure_mode_id IS NULL THEN 'inspection'
 ELSE 'corrective' END AS action_kind,b.id AS booking_id,b.shared_stop_id,
 (SELECT status FROM pm_outcome WHERE job_id=j.id ORDER BY assessed_at DESC,rowid DESC LIMIT 1) AS outcome"""
_FROM = """ FROM pm_job j JOIN pm_asset a ON a.id=j.asset_id
 JOIN pm_asset_group g ON g.id=a.asset_group_id
 JOIN pm_component m ON m.id=j.component_id AND m.asset_id=j.asset_id
 JOIN pm_component_type t ON t.id=m.component_type_id
 JOIN pm_alert l ON l.id=j.alert_id AND l.component_id=j.component_id AND l.asset_id=j.asset_id
 JOIN pm_action_decision d ON d.id=j.action_decision_id
 JOIN pm_recommendation r ON r.id=d.recommendation_id AND r.alert_id=l.id
 JOIN pm_action_option o ON o.id=d.action_option_id
 JOIN core_user u ON u.id=j.owner_user_id LEFT JOIN core_user v ON v.id=j.technician_user_id
 LEFT JOIN pm_booking b ON b.job_id=j.id"""
_SCOPE = " WHERE a.asset_group_id IN (SELECT value FROM json_each(?))"


def _find(c, jid, scope=None):
    query = _SELECT + _FROM
    if scope:
        query += _SCOPE + " AND j.id=?"
        args = (scope.group_json, jid)
    else:
        query += " WHERE j.id=?"
        args = (jid,)
    row = c.exec_driver_sql(query, args).first()
    if not row:
        raise Problem(404, "NOT_FOUND")
    return row


def _public(row):
    return {
        k: iso(v) if k.endswith("_at") and v is not None else v for k, v in row._mapping.items()
    }


def _detail(c, jid):
    job = _find(c, jid)
    decision = _public(
        c.exec_driver_sql(
            "SELECT * FROM pm_action_decision WHERE id=?", (job.action_decision_id,)
        ).one()
    )
    decision["snapshot"] = json.loads(decision.pop("snapshot_json"))
    outcomes = []
    proofs = {}
    for row in c.exec_driver_sql(
        "SELECT * FROM pm_outcome WHERE job_id=? ORDER BY assessed_at DESC,rowid DESC", (jid,)
    ):
        item = _public(row)
        basis = item["basis"] = json.loads(item.pop("basis_json"))
        if "check_evidence" in basis:
            proofs[basis["completion_id"]] = basis
        outcomes.append(item)
    completions = []
    for row in c.exec_driver_sql(
        "SELECT * FROM pm_job_completion WHERE job_id=? ORDER BY recorded_at DESC,rowid DESC",
        (jid,),
    ):
        proof = proofs.get(row.id, {})
        completions.append(
            dict(
                _public(row),
                check_evidence=proof.get("check_evidence"),
                action_kind=proof.get("action_kind"),
            )
        )
    costs = [
        _public(row)
        for row in c.exec_driver_sql(
            "SELECT * FROM pm_cost_line WHERE job_id=? OR shared_stop_id=? ORDER BY recorded_at,rowid",
            (jid, job.shared_stop_id),
        )
    ]
    return dict(
        _public(job),
        alert=alerts.view(alerts.find(c, job.alert_id), now(c)),
        owners=alerts.people(c, job.asset_group_id),
        technicians=alerts.people(c, job.asset_group_id, EXECUTE),
        decision=decision,
        completions=completions,
        costs=costs,
        outcomes=outcomes,
    )


@router.get("/jobs")
@identity.requires("pm.asset.read")
def worklist(
    request: Request,
    assigned: Filter = None,
    status: JobStatus | None = None,
    group: Filter = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[Job]:
    def read(c, user, scope):
        query = _FROM + _SCOPE
        args = [scope.group_json]
        if assigned:
            query += " AND j.technician_user_id=?"
            args.append(user.user_id if assigned == "me" else assigned)
        if status:
            query += " AND j.status=?"
            args.append(status)
        if group:
            query += " AND (g.id=? OR g.code=?)"
            args.extend([group, group])
        total = c.exec_driver_sql("SELECT count(*)" + query, tuple(args)).scalar()
        if cursor:
            if not c.exec_driver_sql("SELECT 1" + query + " AND j.id=?", (*args, cursor)).first():
                raise Problem(422, "VALIDATION_FAILED", "Invalid job cursor.")
            query += " AND j.id>?"
            args.append(cursor)
        rows = c.exec_driver_sql(
            _SELECT + query + " ORDER BY j.id LIMIT ?", (*args, limit + 1)
        ).all()
        return {
            "total": total,
            "items": [_public(r) for r in rows[:limit]],
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
        }

    return identity._read(request, read)


@router.get("/jobs/{jid}")
@identity.requires("pm.asset.read")
def detail(jid: str, request: Request, response: Response) -> JobDetail:
    def read(c, user, scope):
        row = _find(c, jid, scope)
        response.headers["ETag"] = f'"{row.version}"'
        return _detail(c, jid)

    return identity._read(request, read)


def _assign(c, job, ctx, at, body):
    fields = body.model_dump(exclude_unset=True)
    if not fields or job.status != "planned":
        raise Problem(422, "INVALID_TRANSITION")
    if "owner_user_id" in fields:
        alerts.staff(c, body.owner_user_id, job.asset_group_id)
    if body.technician_user_id:
        alerts.staff(c, body.technician_user_id, job.asset_group_id, EXECUTE)
    c.exec_driver_sql(
        """UPDATE pm_job SET owner_user_id=?,technician_user_id=? WHERE id=?""",
        (
            fields.get("owner_user_id", job.owner_user_id),
            fields.get("technician_user_id", job.technician_user_id),
            job.id,
        ),
    )


def _work_event(c, job, ctx, at, kind, effective, **details):
    from .pipeline import enqueue_asset

    data = dict(
        job_id=job.id,
        component_id=job.component_id,
        asset_id=job.asset_id,
        effective_at=iso(effective),
        recorded_at=iso(at),
        **details,
    )
    if c.exec_driver_sql("SELECT 1 FROM demo_run").first():
        runs.event(c, ctx, kind, job.id, affected=[job.asset_group_id], at=at, details=data)
    # Fence any prepared reassessment against this change to effective evidence.
    history.record(c, ctx, kind, "asset", job.asset_id, group=job.asset_group_id, after=data)
    enqueue_asset(c, job.asset_id)


def _start(c, job, ctx, at, body):
    if job.status != "planned" or alerts.find(c, job.alert_id)["state"] == "closed":
        raise Problem(422, "INVALID_TRANSITION")
    start = at if body.started_at is None else body.started_at
    approved = c.exec_driver_sql(
        "SELECT decided_at FROM pm_action_decision WHERE id=?", (job.action_decision_id,)
    ).scalar_one()
    if start > at or start < approved:
        raise Problem(
            422, "VALIDATION_FAILED", "Start must be between approval and the current time."
        )
    playback_repair.start_work(c, job, start, at, ctx)
    c.exec_driver_sql(
        "UPDATE pm_job SET status='in_progress',started_at=? WHERE id=?", (start, job.id)
    )
    _work_event(c, job, ctx, at, "work.started", start)


def _costs(c, job, ctx, at, costs):
    for cost in costs:
        if cost.labour_min is not None and cost.kind != "labour":
            raise Problem(422, "VALIDATION_FAILED", "Labour minutes require a labour cost line.")
        if cost.shared_stop_id:
            if (
                cost.shared_stop_id != job.shared_stop_id
                or not c.exec_driver_sql(
                    "SELECT 1 FROM pm_shared_stop WHERE id=? AND asset_id=?",
                    (cost.shared_stop_id, job.asset_id),
                ).first()
            ):
                raise Problem(422, "VALIDATION_FAILED", "Choose this job's shared stop.")
            if c.exec_driver_sql(
                """SELECT 1 FROM pm_cost_line WHERE shared_stop_id=?
               AND kind=? AND currency=? AND amount_minor IS ? AND labour_min IS ?""",
                (cost.shared_stop_id, cost.kind, cost.currency, cost.amount_minor, cost.labour_min),
            ).first():
                continue
        c.exec_driver_sql(
            "INSERT INTO pm_cost_line VALUES(?,?,?,?,?,?,?,?,?)",
            (
                str(uuid4()),
                None if cost.shared_stop_id else job.id,
                cost.shared_stop_id,
                cost.kind,
                cost.labour_min,
                cost.amount_minor,
                cost.currency,
                ctx.uid,
                at,
            ),
        )


def _complete(c, job, ctx, at, body):
    correction = isinstance(body, Correction)
    if job.status != ("completed" if correction else "in_progress"):
        raise Problem(422, "INVALID_TRANSITION")
    start = body.downtime_start_at
    automatic_end = body.downtime_end_at is None
    end = at if automatic_end else body.downtime_end_at
    if start != job.started_at or not start <= end <= at or (
        start == end and not (automatic_end or correction)
    ):
        raise Problem(
            422,
            "VALIDATION_FAILED",
            "Use the demo clock or choose a finish time after the recorded start and at or before the demo clock.",
        )
    if correction:
        current = c.exec_driver_sql(
            """SELECT k.id,k.downtime_end_at,json_extract(o.basis_json,'$.action_kind') AS kind
               FROM pm_job_completion k JOIN pm_outcome o ON o.job_id=k.job_id
                AND json_extract(o.basis_json,'$.completion_id')=k.id
               WHERE k.job_id=? AND NOT EXISTS(SELECT 1 FROM pm_job_completion n WHERE n.supersedes_id=k.id)
               ORDER BY o.rowid LIMIT 1""",
            (job.id,),
        ).first()
        if not current or current.id != body.supersedes_id:
            raise Problem(409, "VERSION_CONFLICT", current_version=job.version)
        if end != current.downtime_end_at or current.kind != body.action_kind:
            raise Problem(
                422,
                "VALIDATION_FAILED",
                "A finding correction must retain the effective service interval and action.",
            )
    check = subsystems.validate(c, job.component_id, body, at)
    uid = str(uuid4())
    c.exec_driver_sql(
        """INSERT INTO pm_job_completion VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (
            uid,
            job.id,
            body.finding,
            body.finding_detail,
            body.work_performed,
            start,
            end,
            ctx.uid,
            at,
            body.supersedes_id if correction else None,
            body.correction_reason if correction else None,
        ),
    )
    if correction and body.costs:
        raise Problem(422, "VALIDATION_FAILED", "Use a cost adjustment to change recorded costs.")
    _costs(c, job, ctx, at, body.costs)
    c.exec_driver_sql(
        "UPDATE pm_job SET status='completed',completed_at=? WHERE id=?", (end, job.id)
    )
    if body.action_kind == "corrective" and not correction:
        c.exec_driver_sql(
            """UPDATE pm_component SET trend_start_at=? WHERE id=?
           AND (trend_start_at IS NULL OR trend_start_at<?)""",
            (end, job.component_id, end),
        )
    verification.capture(c, job, ctx, at, uid, body, check)
    reviews.completion(c, job, ctx, at, uid, body)
    _work_event(
        c,
        job,
        ctx,
        at,
        "work.corrected" if correction else "work.completed",
        end,
        completion_id=uid,
        action_kind=body.action_kind,
        finding=body.finding,
        supersedes_id=body.supersedes_id if correction else None,
    )


def _execute(jid, body, request, response, action, operation):
    def check(c, scope):
        _find(c, jid, scope)
        if scope.permission == EXECUTE:
            permissions.require_assignment(c, scope, jid)

    def apply(c, ctx):
        job = _find(c, jid)
        commands.match(request, job.version)
        operation(c, job, ctx, now(c), body)
        c.exec_driver_sql("UPDATE pm_job SET version=version+1 WHERE id=?", (jid,))
        result = _detail(c, jid)
        before = _public(job)
        after = dict(
            _public(_find(c, jid)), command=body.model_dump(mode="json", exclude_unset=True)
        )
        if isinstance(body, Complete):
            after["completion_id"] = result["completions"][0]["id"]
        if isinstance(body, Correction):
            # Outcome updates may intervene. Pair the exact submitted commands
            # without substituting today's verification for the original check.
            before["completion_id"] = body.supersedes_id
            previous = c.exec_driver_sql(
                """SELECT new_json FROM core_audit_event
                   WHERE object_type='job' AND object_id=? AND asset_group_id=?
                   AND action IN ('job.completed','job.corrected')
                   ORDER BY seq DESC LIMIT 1""",
                (jid, job.asset_group_id),
            ).scalar()
            if previous:
                prior = json.loads(previous)
                # Older audit events predate the explicit completion reference.
                if prior.get("completion_id", body.supersedes_id) == body.supersedes_id:
                    before["command"] = prior.get("command")
        history.record(
            c,
            ctx,
            "job." + action,
            "job",
            jid,
            group=job.asset_group_id,
            before=before,
            after=after,
            reason=getattr(body, "reason", None) or getattr(body, "correction_reason", None),
        )
        return result

    result = transact(request, body.model_dump(exclude_unset=True), apply, preflight=check)
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.patch("/jobs/{jid}", dependencies=identity.EDIT)
@identity.requires(CONFIRM)
def assign(jid: str, body: AssignJob, request: Request, response: Response) -> JobDetail:
    return _execute(jid, body, request, response, "assigned", _assign)


@router.post("/jobs/{jid}/start", dependencies=identity.EDIT)
@identity.requires(EXECUTE)
def start(jid: str, body: Start, request: Request, response: Response) -> JobDetail:
    return _execute(jid, body, request, response, "started", _start)


@router.post("/jobs/{jid}/complete", dependencies=identity.EDIT)
@identity.requires(EXECUTE)
def complete(jid: str, body: Complete, request: Request, response: Response) -> JobDetail:
    return _execute(jid, body, request, response, "completed", _complete)


@router.post("/jobs/{jid}/completion-corrections", dependencies=identity.EDIT)
@identity.requires(EXECUTE)
def correct(jid: str, body: Correction, request: Request, response: Response) -> JobDetail:
    return _execute(jid, body, request, response, "corrected", _complete)


@router.post("/jobs/{jid}/outcome-overrides", dependencies=identity.EDIT)
@identity.requires(CONFIRM)
def override(jid: str, body: Override, request: Request, response: Response) -> JobDetail:
    return _execute(jid, body, request, response, "overridden", verification.override)
