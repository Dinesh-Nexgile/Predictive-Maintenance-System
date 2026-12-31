"""Coordinate the demo clock around work recorded by the assigned technician."""

import json
from typing import Literal

from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.wire import Instant, LocalDate, Output, RunCommand

from .work_models import Identifier, RepairReviewStatus


class RepairCommand(RunCommand):
    action: Literal["advance_to_booking", "verify", "resume"]
    job_id: Identifier | None = None


class RepairView(Output):
    phase: Literal[
        "planning",
        "assignment",
        "booking_wait",
        "advancing",
        "acceptance",
        "servicing",
        "completion",
        "review",
        "verifying",
        "verified",
        "follow_up",
        "awaiting_evidence",
    ]
    alert_id: str
    alert_closed: bool = False
    tag: str
    component: str
    job_id: str | None = None
    job_code: str | None = None
    technician: str | None = None
    estimated_minutes: int | None = None
    actual_minutes: float | None = None
    booking_start: Instant | None = None
    booking_end: Instant | None = None
    recommended_start: Instant | None = None
    recommended_end: Instant | None = None
    act_by_date: LocalDate | None = None
    scheduling_result: Literal["recommended", "provisional", "unresolved"] | None = None
    action: str | None = None
    notes: str | None = None
    evidence: dict | None = None


class CompletedRepair(Output):
    alert_id: str
    alert_version: int
    group_id: str
    job_id: str
    job_code: str
    completion_id: str
    tag: str
    component: str
    domain: str
    status: RepairReviewStatus


class ClosedAlert(Output):
    alert_id: str
    tag: str
    component: str
    closed_at: Instant
    closure_reason: str | None = None


class AlertCompletionView(Output):
    completed: list[CompletedRepair]
    closed: list[ClosedAlert]


_JOBS = """SELECT j.id,j.code,j.alert_id,j.status,j.started_at,j.duration_min,j.technician_user_id,
                  a.id AS asset_id,a.tag,a.asset_group_id,a.asset_class,p.name AS component,t.code AS profile,
                  l.act_by_date,l.state AS alert_state,l.version AS alert_version,
                  u.display_name AS technician,o.name AS action,b.start_at,b.end_at,
                  k.id AS completion_id,k.finding,k.work_performed,k.downtime_start_at,k.downtime_end_at,
                  v.status AS outcome,v.basis_json,v.overridden_by
           FROM pm_job j
           JOIN pm_asset a ON a.id=j.asset_id
           JOIN pm_alert l ON l.id=j.alert_id
           JOIN pm_component p ON p.id=j.component_id
           JOIN pm_component_type t ON t.id=p.component_type_id
           JOIN pm_action_decision d ON d.id=j.action_decision_id
           JOIN pm_action_option o ON o.id=d.action_option_id
           LEFT JOIN core_user u ON u.id=j.technician_user_id
           LEFT JOIN pm_booking b ON b.job_id=j.id
           LEFT JOIN pm_job_completion k ON k.id=(SELECT id FROM pm_job_completion
               WHERE job_id=j.id ORDER BY recorded_at DESC,rowid DESC LIMIT 1)
           LEFT JOIN pm_outcome v ON v.id=(SELECT id FROM pm_outcome WHERE job_id=j.id
               ORDER BY assessed_at DESC,rowid DESC LIMIT 1)
           WHERE a.in_scope=1 AND NOT EXISTS (SELECT 1 FROM pm_job later
               WHERE later.alert_id=j.alert_id AND later.rowid>j.rowid)"""


def job_for(c, record, job_id=None):
    if job_id is not None:
        return c.exec_driver_sql(
            _JOBS + " AND a.asset_class=? AND j.id=?", (record["domain"], job_id)
        ).first()
    return job_for_alert(c, record.get("alert_id"))


def job_for_alert(c, alert_id):
    return c.exec_driver_sql(_JOBS + " AND j.alert_id=?", (alert_id,)).first()


def verified(job):
    if job.outcome != "resolved" or job.overridden_by:
        return False
    basis = json.loads(job.basis_json)
    return (
        basis.get("completion_id") == job.completion_id
        and basis.get("check_result") == "passed"
        and basis.get("healthy_samples", 0) >= 5
        and bool(basis.get("before"))
        and len(basis.get("after", [])) >= 5
    )


def repair_status(job) -> RepairReviewStatus:
    if verified(job):
        return "ready_to_close"
    if job.outcome == "follow_up_required":
        return "follow_up"
    return "awaiting_verification"


def review_for(c, alert_id):
    job = job_for_alert(c, alert_id)
    if job is None or job.status != "completed" or not job.completion_id:
        return None
    status = repair_status(job)
    basis = json.loads(job.basis_json or "{}")
    check = basis.get("check_evidence") or {}
    if status == "ready_to_close":
        explanation = "The post-repair check and model verification passed."
    elif status == "follow_up":
        explanation = basis.get("reason") or "The repair needs follow-up."
    elif job.finding == "not_verified":
        explanation = "The technician needs to confirm a finding on the job."
    elif (basis.get("check_result") or check.get("result")) != "passed":
        explanation = "The technician needs to record a passing check on the job."
    else:
        explanation = basis.get("reason") or "The model is waiting for healthy readings after repair."
    return {"job_id": job.id, "completion_id": job.completion_id, "status": status, "explanation": explanation}


def review_statuses(c, alert_ids):
    if not alert_ids:
        return {}
    jobs = c.exec_driver_sql(
        _JOBS + """ AND j.status='completed' AND k.id IS NOT NULL
           AND j.alert_id IN (SELECT value FROM json_each(?))""",
        (json.dumps(alert_ids),),
    )
    return {job.alert_id: repair_status(job) for job in jobs}


def completion_view(c, groups):
    scope = (json.dumps(sorted(groups)),)
    jobs = c.exec_driver_sql(
        _JOBS + """ AND j.status='completed' AND k.id IS NOT NULL AND l.state<>'closed'
           AND a.asset_group_id IN (SELECT value FROM json_each(?))
           ORDER BY k.recorded_at DESC,j.rowid DESC""",
        scope,
    )
    completed = []
    for job in jobs:
        completed.append({
            "alert_id": job.alert_id, "alert_version": job.alert_version, "group_id": job.asset_group_id,
            "job_id": job.id,
            "job_code": job.code, "completion_id": job.completion_id, "tag": job.tag,
            "component": job.component, "domain": job.asset_class, "status": repair_status(job),
        })
    completed.sort(key=lambda work: work["status"] != "ready_to_close")
    closed = c.exec_driver_sql(
        """SELECT l.id AS alert_id,a.tag,p.name AS component,l.closed_at,l.closure_reason
           FROM pm_alert l JOIN pm_asset a ON a.id=l.asset_id JOIN pm_component p ON p.id=l.component_id
           WHERE l.state='closed' AND a.in_scope=1
             AND a.asset_group_id IN (SELECT value FROM json_each(?))
           ORDER BY l.closed_at DESC,l.rowid DESC LIMIT 10""",
        scope,
    ).mappings()
    return {"completed": completed, "closed": [dict(row, closed_at=iso(row["closed_at"])) for row in closed]}


def _phase(c, record, job):
    from . import runs

    if job is None:
        return "planning"
    phase = record.get("repair_phase") if record.get("repair_job_id") == job.id else None
    if job.completion_id:
        if verified(job):
            return "verified"
        return (
            phase if record.get("reviewed_completion") == job.completion_id and phase else "review"
        )
    if job.status == "in_progress":
        return "servicing" if phase == "servicing" else "completion"
    if not job.technician_user_id:
        return "assignment"
    if job.start_at is not None and job.start_at > runs.feed_row(c)["batch_to_at"]:
        return "advancing" if phase == "advancing" else "booking_wait"
    return "acceptance"


def view(c, record):
    if not record.get("alert_id") or not record.get("finished_at"):
        return None
    job = job_for(c, record)
    if job is not None:
        return _view_job(c, record, job)
    alert = c.exec_driver_sql(
        "SELECT state,act_by_date FROM pm_alert WHERE id=?", (record["alert_id"],)
    ).one()
    return {
        "phase": "planning", "alert_id": record["alert_id"], "alert_closed": alert.state == "closed",
        "tag": record["tag"], "component": record["component"], "act_by_date": alert.act_by_date,
    }


def dataset_jobs(c, record, groups):
    jobs = c.exec_driver_sql(
        _JOBS + """ AND a.asset_class=? AND j.alert_id IS NOT ?
                AND a.asset_group_id IN (SELECT value FROM json_each(?))
                ORDER BY j.id IS ? DESC,j.rowid DESC LIMIT 12""",
        (record["domain"], record.get("alert_id"), json.dumps(sorted(groups)), record.get("repair_job_id")),
    )
    return [_view_job(c, record, job, windows=False) for job in jobs]


def _view_job(c, record, job, windows=True):
    phase = _phase(c, record, job)
    saved = c.exec_driver_sql(
        "SELECT candidates_json FROM pm_schedule_evaluation WHERE job_id=? ORDER BY evaluated_at DESC,rowid DESC LIMIT 1",
        (job.id,),
    ).scalar() if windows else None
    evaluation = json.loads(saved) if saved else {}
    selected = next(
        (row for row in evaluation.get("candidates", []) if row["id"] == evaluation["selected_id"]),
        {},
    )
    verification = phase in ("verifying", "verified", "follow_up", "awaiting_evidence")
    return {
        "phase": phase,
        "alert_id": job.alert_id,
        "alert_closed": job.alert_state == "closed",
        "tag": job.tag,
        "component": job.component,
        "job_id": job.id,
        "job_code": job.code,
        "technician": job.technician,
        "estimated_minutes": job.duration_min,
        "action": job.action,
        "notes": job.work_performed,
        "actual_minutes": (job.downtime_end_at - job.downtime_start_at) / 60000
        if job.downtime_end_at is not None
        else None,
        "booking_start": iso(job.start_at) if job.start_at is not None else None,
        "booking_end": iso(job.end_at) if job.end_at is not None else None,
        "recommended_start": selected.get("start_at"),
        "recommended_end": selected.get("end_at"),
        "act_by_date": job.act_by_date,
        "scheduling_result": evaluation.get("result"),
        "evidence": json.loads(job.basis_json) if verification and job.basis_json else None,
    }


def in_progress(c, record):
    if not record.get("manual_repair"):
        return False
    if record.get("repair_boundary"):
        return True
    job = job_for(c, record)
    return job is not None and job.alert_state != "closed" and _phase(c, record, job) not in (
        "verified",
        "follow_up",
        "awaiting_evidence",
    )


def _save(c, cp):
    c.exec_driver_sql("UPDATE demo_run SET checkpoint_json=?", (json.dumps(cp),))


def _begin(c, cp, record, job, phase, boundary, ctx):
    from . import runs, subsystems

    record.update(
        repair_phase=phase,
        repair_job_id=job.id,
        repair_asset_id=job.asset_id,
        repair_boundary=boundary,
        repair_previous_speed=runs.feed_row(c)["speed"],
    )
    _save(c, cp)
    speed = 1 if phase == "verifying" and job.profile in subsystems.SUBSYSTEM else 4
    runs.apply_control(c, "speed", {"speed": speed}, ctx)
    runs.apply_control(c, "start", {}, ctx)
    runs.event(c, ctx, "demo.repair." + phase, job.id, affected=[job.asset_group_id])


def command(c, uid, ctx, action, job_id=None):
    from aimi.core import permissions

    from . import runs

    run, feed = runs.current(c), runs.feed_row(c)
    cp = runs.checkpoint(run)
    record = cp.get("quick_assessment", {})
    if (
        not record.get("manual_repair")
        or not record.get("finished_at")
        or feed["state"] != "paused"
        or runs.owned(c)
        or cp.get("pending")
        or cp.get("processed_seq", 0) != feed["batch_no"]
    ):
        raise Problem(
            409, "INVALID_TRANSITION", "Wait for the current simulation interval to finish."
        )
    if job_id is not None and action != "verify":
        raise Problem(422, "VALIDATION_FAILED", "A job can only be selected for verification.")
    if action == "resume" and record.get("repair_boundary"):
        runs.apply_control(c, "start", {}, ctx)
        return runs.view(c, uid)
    if record.get("repair_boundary"):
        raise Problem(409, "INVALID_TRANSITION", "Finish or resume the current repair step first.")
    job = job_for(c, record, job_id)
    if job is None or job.asset_group_id not in permissions.require(c, uid, runs.READ).groups:
        raise Problem(404, "NOT_FOUND")
    phase = _phase(c, record, job)
    if action == "advance_to_booking" and phase == "booking_wait":
        _begin(c, cp, record, job, "advancing", job.start_at, ctx)
    elif action == "verify" and job.alert_state != "closed" and phase in ("review", "awaiting_evidence"):
        record["reviewed_completion"] = job.completion_id
        _begin(c, cp, record, job, "verifying", feed["batch_to_at"] + 72 * runs.HOUR, ctx)
    else:
        raise Problem(409, "INVALID_TRANSITION", "The repair is already at a different step.")
    return runs.view(c, uid)


def start_work(c, job, start, at, ctx):
    """Only the normal, assignment-checked job start reaches this hook."""
    from . import runs

    if not c.exec_driver_sql("SELECT 1 FROM demo_run").first():
        return
    cp = runs.checkpoint(runs.current(c))
    record = cp.get("quick_assessment", {})
    if (
        not record.get("manual_repair")
        or not record.get("finished_at")
        or record.get("alert_id") != job.alert_id
    ):
        return
    current = job_for(c, record)
    if current is None or current.id != job.id:
        return
    if (
        runs.feed_row(c)["state"] != "paused"
        or runs.owned(c)
        or (current.start_at and at < current.start_at)
    ):
        raise Problem(409, "INVALID_TRANSITION", "Wait for the planner to reach the repair window.")
    if start != at:
        raise Problem(
            422, "VALIDATION_FAILED", "Use the current simulation time to accept this repair."
        )
    end = max(at + job.duration_min * 60000, current.end_at or at)
    _begin(c, cp, record, current, "servicing", end, ctx)


def advance(c, record, end, ctx):
    from . import runs

    phase = record.get("repair_phase")
    if phase not in ("advancing", "servicing", "verifying"):
        return False
    job = job_for(c, record, record.get("repair_job_id"))
    boundary = record["repair_boundary"]
    if job is None:
        next_phase = "review"
    elif phase == "verifying":
        if job.completion_id != record.get("reviewed_completion") or job.alert_state == "closed":
            next_phase = "review"
        elif verified(job):
            next_phase = "verified"
        elif not job.overridden_by and job.outcome == "follow_up_required":
            next_phase = "follow_up"
        elif end >= boundary:
            next_phase = "awaiting_evidence"
        else:
            return True
    elif end < boundary:
        return True
    else:
        next_phase = "acceptance" if phase == "advancing" else "completion"
    record["repair_phase"] = next_phase
    record.pop("repair_boundary", None)
    runs.apply_control(c, "pause", {}, ctx)
    runs.apply_control(c, "speed", {"speed": record["repair_previous_speed"]}, ctx)
    return True
