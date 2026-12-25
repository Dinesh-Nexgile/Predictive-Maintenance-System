"""PM-F07 post-work assessment. Each conclusion cites the exact completion and check."""

import json
from uuid import uuid4

from aimi.core import history
from aimi.core.clock import iso
from aimi.core.errors import Problem

from . import alerts, detection, forecasting, subsystems
from .calendar import HOUR


def _append(c, job, ctx, at, status, basis, override=None, *, key=None):
    oid = key or str(uuid4())
    c.exec_driver_sql(
        "INSERT INTO pm_outcome VALUES(?,?,?,?,?,?,?)",
        (oid, job.id, status, json.dumps(basis), at, ctx.uid if override else None, override),
    )
    history.record(
        c,
        ctx,
        "outcome.override" if override else "outcome.assessed",
        "outcome",
        oid,
        group=job.asset_group_id,
        reason=override,
        after={
            "job_id": job.id,
            "asset_id": job.asset_id,
            "alert_id": job.alert_id,
            "status": status,
            "assessed_at": iso(at),
            "basis": basis,
        },
    )
    if status == "follow_up_required":
        alerts.follow_up(c, job.alert_id, ctx, at)


def _last(c, jid):
    return c.exec_driver_sql(
        "SELECT * FROM pm_outcome WHERE job_id=? ORDER BY assessed_at DESC,rowid DESC LIMIT 1",
        (jid,),
    ).first()


def _before(c, cid, start, at, condition=None):
    return [
        {
            "id": r.id,
            "code": r.code,
            "observed_at": iso(r.observed_at),
            "value": r.value,
            "unit": r.unit,
            "operating_condition_id": r.operating_condition_id,
            "epoch": r.epoch,
        }
        for r in c.exec_driver_sql(
            """SELECT o.id,t.code,o.observed_at,o.value,t.unit,o.operating_condition_id,
            coalesce(json_extract(o.context_json,'$.epoch'),1) AS epoch
            FROM pm_component_signal s JOIN pm_signal_type t ON t.id=s.signal_type_id
            JOIN pm_observation o ON o.id=(SELECT id FROM pm_observation WHERE
                component_signal_id=s.id AND observed_at<? AND received_at<=?
                AND json_extract(context_json,'$.state')='steady'
                AND operating_condition_id IS NOT NULL
                AND (? IS NULL OR operating_condition_id=?)
                ORDER BY observed_at DESC,id DESC LIMIT 1)
            WHERE s.component_id=? AND s.is_required=1 ORDER BY s.id""",
            (start, at, condition, condition, cid),
        )
    ]


def _matched_before(c, job, original, after):
    """Pair each post-service load with its last pre-service observations.

    Fix the receipt cutoff at completion so a later backfill cannot silently
    replace what the technician saw. The initial outcome stays immutable.
    """
    before = original["before"]
    if not after:
        return before, True
    matched = []
    complete = True
    required = {s["code"] for s in after[0]["signals"]}
    for condition in dict.fromkeys(s["signals"][0]["operating_condition_id"] for s in after):
        previous = [s for s in before if s["operating_condition_id"] == condition]
        if {s["code"] for s in previous} != required:
            previous = _before(
                c, job.component_id, job.started_at, job.completion_recorded_at, condition
            )
        matched.extend(previous)
        complete = complete and {s["code"] for s in previous} == required
    return matched, complete


def capture(c, job, ctx, at, completion_id, body, check):
    """Retain original evidence even when an immediate failure is already known."""
    key = str(uuid4())
    basis = {
        "completion_id": completion_id,
        "check_outcome_id": key,
        "check_evidence": check,
        "action_kind": body.action_kind,
        "reason": "Waiting for comparable readings after work.",
        "before": _before(c, job.component_id, body.downtime_start_at, at),
        "after": [],
        "healthy_samples": 0,
    }
    _append(c, job, ctx, at, "awaiting_evidence", basis, key=key)
    if check and check["result"] == "failed":
        _append(c, job, ctx, at, "follow_up_required", dict(basis, reason="Recorded check failed."))


def override(c, job, ctx, at, body):
    previous = _last(c, job.id)
    if not previous or job.status != "completed":
        raise Problem(422, "INVALID_TRANSITION")
    basis = dict(
        json.loads(previous.basis_json), reason="Planner override", prior_outcome_id=previous.id
    )
    _append(c, job, ctx, at, body.status, basis, body.reason)


def _samples(packet, end):
    """Only aligned steady measurements from a common epoch count as a sample."""
    channels = [ch for ch in packet["channels"] if ch["required"]]
    by_time = {}
    last_abnormal = None
    seen = set()
    for ch in channels:
        for s in ch["samples"]:
            observed = s["observed_at"]
            if (
                observed < end
                or s["id"] in seen
                or observed > packet["cutoff"]
                or s["received_at"] > packet["cutoff"]
                or s["low"] is None
                or s["operating_condition_id"] is None
                or s["context"].get("epoch", 1) != packet["epoch"]
                or s["context"].get("state") != "steady"
                or s["received_at"] - observed > 2 * HOUR
            ):
                continue
            seen.add(s["id"])
            unhealthy = bool(detection.deviation(s) or forecasting.crossed(s))
            if unhealthy and (last_abnormal is None or observed > last_abnormal):
                last_abnormal = observed
            by_time.setdefault(observed, []).append(
                {
                    "id": s["id"],
                    "code": ch["code"],
                    "value": s["value"],
                    "unit": ch["unit"],
                    "low": s["low"],
                    "high": s["high"],
                    "operating_condition_id": s["operating_condition_id"],
                    "usage": s["usage"],
                    "unhealthy": unhealthy,
                }
            )
    samples = []
    count = 0
    for at, signals in sorted(by_time.items()):
        if (
            len(signals) != len(channels)
            or len({(s["operating_condition_id"], s["usage"]) for s in signals}) != 1
        ):
            continue
        if last_abnormal is None or at > last_abnormal:
            count += 1
        samples.append({"observed_at": iso(at), "signals": signals})
    return samples[-5:], min(5, count), last_abnormal is not None and count < 5


def _assess(c, job, packet, decision, original):
    check = original["check_evidence"]
    at = packet["cutoff"]
    after, count, abnormal = _samples(packet, job.downtime_end_at)
    # A delayed record may expose earlier, pre-repair samples with times after
    # the effective end. They cannot establish health for the new service epoch.
    prior_epoch = max((s["epoch"] for s in original["before"]), default=0)
    if original["action_kind"] == "corrective" and packet["epoch"] <= prior_epoch:
        after, count, abnormal = [], 0, False
    result = check["result"] if check else "pending"
    if check and check["profile"] in subsystems.SUBSYSTEM:
        event = subsystems.latest(c, job.component_id, at)
        if event["status"] == "unavailable":
            result = "failed"
        elif event["event_id"] != check["subsystem_event_id"] or event["status"] == "unknown":
            result = "pending"
    before, matched = _matched_before(c, job, original, after)
    basis = {k: original[k] for k in ("completion_id", "check_outcome_id", "action_kind")}
    basis["before"] = before
    basis.update(after=after, healthy_samples=count, check_result=result, epoch=packet["epoch"])
    explanation = c.exec_driver_sql(
        "SELECT explanation_json FROM pm_model_result WHERE id=?", (decision["model_result_id"],)
    ).scalar()
    state = json.loads(explanation or "{}").get("state", {})
    active = bool(decision.get("warnings") or state.get("known") or state.get("unknown"))
    pending = bool(state.get("candidate") or state.get("novel_streak") or state.get("review"))
    basis.update(active_warning=active, pending_confirmation=pending)
    status = "awaiting_evidence"
    if abnormal or result == "failed":
        status = "follow_up_required"
        why = "Recorded check failed." if result == "failed" else "Abnormal reading after work."
    elif active or pending:
        why = "Model warning or confirmation still pending."
    elif result != "passed" or job.finding == "not_verified":
        why = "Required check or finding is unverified."
    elif not matched:
        why = "No complete pre-service comparison for this operating condition."
    elif (
        count < 5
        or not packet["fresh"]
        or not after
        or after[-1]["observed_at"] != iso(packet["observed_at"])
    ):
        why = "Waiting for five comparable healthy readings after work."
    elif packet["statistical"]:
        why = "Statistical warning remains active."
    else:
        status = "resolved"
        why = "Five comparable healthy readings and checks passed. Planner closure suggested."
    return status, dict(basis, reason=why)


def publish(c, packet, decision, key, changed):
    at = packet["cutoff"]
    jobs = c.exec_driver_sql(
        """SELECT j.*,a.asset_group_id,k.id AS completion_id,k.finding,k.downtime_end_at,
             k.recorded_at AS completion_recorded_at
           FROM pm_job j JOIN pm_job_completion k ON k.job_id=j.id
           JOIN pm_asset a ON j.asset_id=a.id JOIN pm_alert l ON l.id=j.alert_id
           WHERE j.component_id=? AND j.status='completed' AND l.state<>'closed'
             AND k.recorded_at<=? AND NOT EXISTS(SELECT 1 FROM pm_job_completion k2
                 WHERE k2.supersedes_id=k.id AND k2.recorded_at<=?)
             AND NOT EXISTS (SELECT 1 FROM pm_job later WHERE later.alert_id=j.alert_id
                 AND later.rowid>j.rowid)""",
        (packet["component_id"], at, at),
    ).all()
    for job in jobs:
        previous = _last(c, job.id)
        if not previous:
            continue
        prior = json.loads(previous.basis_json)
        if prior.get("completion_id") != job.completion_id or "check_outcome_id" not in prior:
            continue
        if previous.overridden_by and previous.assessed_at >= packet["observed_at"]:
            continue
        original = c.exec_driver_sql(
            "SELECT basis_json FROM pm_outcome WHERE id=?", (prior["check_outcome_id"],)
        ).scalar_one()
        status, basis = _assess(c, job, packet, decision, json.loads(original))
        if previous.status == "follow_up_required" and status == "awaiting_evidence":
            # A gap does not clear evidence of a failed intervention.
            continue
        if (
            previous.status == "resolved"
            and status == "awaiting_evidence"
            and not (
                basis["active_warning"]
                or basis["pending_confirmation"]
                or basis["check_result"] != "passed"
            )
        ):
            continue
        if previous.status == status and prior == basis:
            continue
        _append(c, job, history.system(), at, status, basis)
        c.exec_driver_sql("UPDATE pm_job SET version=version+1 WHERE id=?", (job.id,))
