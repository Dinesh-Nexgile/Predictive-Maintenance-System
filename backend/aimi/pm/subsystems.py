"""Profile-bound proof of work and as-of subsystem status, independent of parent status."""

import json
from uuid import uuid4

from fastapi import Request

from aimi.core import history, identity
from aimi.core.clock import iso, parse_instant
from aimi.core.errors import Problem

from . import condition, runs
from .calendar import HOUR
from .equipment_api import now, routes, transact
from .work_models import StatusCommand, Subsystem

router = routes("Subsystem checks")
SUBSYSTEM = {"A04", "N05"}
SPECIAL = SUBSYSTEM | {"M03", "M04"}


def component(c, cid, scope=None):
    args = (cid,)
    clause = ""
    if scope:
        args += (scope.group_json,)
        clause = " AND a.asset_group_id IN (SELECT value FROM json_each(?))"
    m = c.exec_driver_sql(
        f"""SELECT m.id,m.asset_id,a.asset_group_id,t.code,d.config_json,d.id AS profile_id
            FROM pm_component m JOIN pm_asset a ON m.asset_id=a.id
            JOIN pm_component_type t ON t.id=m.component_type_id {condition.PROFILE_JOIN}
            WHERE m.id=? {clause}""",
        args,
    ).first()
    if not m:
        raise Problem(404, "NOT_FOUND")
    return m


def _applicable(c, cid, scope):
    m = component(c, cid, scope)
    if m.code not in SUBSYSTEM:
        raise Problem(422, "VALIDATION_FAILED", "This component has no separate subsystem status.")
    if not c.exec_driver_sql(
        """SELECT 1 FROM demo_run r,json_each(r.manifest_json,'$.components') b
           WHERE json_extract(b.value,'$.component_id')=? AND json_extract(b.value,'$.asset_id')=?
             AND json_extract(b.value,'$.profile_id')=?""",
        (cid, m.asset_id, m.profile_id),
    ).first():
        raise Problem(422, "VALIDATION_FAILED", "Check the active fixture binding.")
    return m


def _visible(c, cid, at, event_id=None):
    return c.exec_driver_sql(
        """SELECT e.event_key,e.actor_id,e.synthetic_at,e.details_json
           FROM demo_event e JOIN demo_run r ON r.id=e.run_id
           WHERE e.kind='subsystem_status' AND e.synthetic_at<=?
            AND json_extract(e.details_json,'$.component_id')=?
            AND json_extract(e.details_json,'$.observed_at')<=?
            AND (? IS NULL OR e.event_key=?)
            AND NOT EXISTS (SELECT 1 FROM demo_event newer
             WHERE newer.run_id=e.run_id AND newer.kind='subsystem_status' AND newer.synthetic_at<=?
             AND json_extract(newer.details_json,'$.supersedes_id')=e.event_key)
           ORDER BY json_extract(e.details_json,'$.observed_at') DESC,e.seq DESC LIMIT 1""",
        (at, cid, iso(at), event_id, event_id, at),
    ).first()


def latest(c, cid, at, event_id=None):
    m = component(c, cid)
    parent = c.exec_driver_sql(
        """SELECT status FROM pm_availability_record WHERE asset_id=? AND observed_at<=?
           AND received_at<=? ORDER BY observed_at DESC,received_at DESC,rowid DESC LIMIT 1""",
        (m.asset_id, at, at),
    ).scalar()
    row = _visible(c, cid, at, event_id)
    data = json.loads(row.details_json) if row else {}
    age = (at - parse_instant(data["observed_at"])) / HOUR if row else None
    freshness = "missing" if not row else "stale" if age > 24 else "current"
    return dict(
        component_id=cid,
        asset_id=m.asset_id,
        parent_status=parent or "unknown",
        status=data["status"] if freshness == "current" else "unknown",
        recorded_status=data.get("status"),
        event_id=row.event_key if row else None,
        actor_id=row.actor_id if row else None,
        age_hours=age,
        freshness=freshness,
        received_at=iso(row.synthetic_at) if row else None,
        **{k: data.get(k) for k in ("observed_at", "reason", "check_id", "supersedes_id")},
    )


@router.get("/components/{cid}/subsystem-status")
@identity.requires("pm.asset.read")
def read_status(cid: str, request: Request, as_of: str | None = None) -> Subsystem:
    def select(c, user, scope):
        _applicable(c, cid, scope)
        current = now(c)
        try:
            at = parse_instant(as_of) if as_of is not None else current
        except ValueError:
            raise Problem(422, "VALIDATION_FAILED", "Supply an offset-qualified cutoff.") from None
        if at > current:
            raise Problem(422, "VALIDATION_FAILED", "Cutoff is in the future.")
        return latest(c, cid, at)

    return identity._read(request, select)


@router.post("/components/{cid}/subsystem-status", status_code=201, dependencies=identity.CREATE)
@identity.requires("pm.availability.record")
def record_status(cid: str, body: StatusCommand, request: Request) -> Subsystem:
    def apply(c, ctx):
        at = now(c)
        m = component(c, cid)
        if body.observed_at > at:
            raise Problem(422, "VALIDATION_FAILED", "Future check time.")
        if body.supersedes_id and not _visible(c, cid, at, body.supersedes_id):
            raise Problem(409, "VERSION_CONFLICT", "Select an effective check for this component.")
        seq = runs.event(
            c,
            ctx,
            "subsystem_status",
            str(uuid4()),
            affected=[m.asset_group_id],
            at=at,
            details=dict(
                body.model_dump(mode="json"),
                asset_id=m.asset_id,
                component_id=cid,
                actor_id=ctx.uid,
                received_at=iso(at),
            ),
        )
        event_id = c.exec_driver_sql(
            "SELECT event_key FROM demo_event WHERE seq=?", (seq,)
        ).scalar_one()
        result = latest(c, cid, at, event_id)
        history.record(
            c,
            ctx,
            "subsystem.record",
            "component",
            cid,
            group=m.asset_group_id,
            reason=body.reason,
            after=result,
        )
        from .pipeline import enqueue_asset

        enqueue_asset(c, m.asset_id)
        return result

    return transact(
        request,
        body.model_dump(),
        apply,
        created=True,
        preflight=lambda c, scope: _applicable(c, cid, scope),
    )


def validate(c, cid, body, at):
    """Return an immutable projection. The outcome service records it before evaluating work."""
    check = body.check_evidence
    if not check:
        return None
    m = component(c, cid)
    profile = m.code if m.code in SPECIAL else "general"
    if check.profile != profile or not body.downtime_start_at <= check.observed_at <= at:
        raise Problem(422, "VALIDATION_FAILED", "Check the profile and observation time.")
    if profile in SUBSYSTEM:
        item = latest(c, cid, at, check.subsystem_event_id)
        if (
            not item["event_id"]
            or item["check_id"] != check.self_test_reference
            or item["observed_at"] != iso(check.observed_at)
        ):
            raise Problem(
                422, "VALIDATION_FAILED", "Use the recorded self-test and its observation time."
            )
        result = {"available": "passed", "unavailable": "failed", "unknown": "pending"}[
            item["status"]
        ]
    elif profile in ("M03", "M04"):
        code = "D" if profile == "M03" else "Q"
        signal = next((s for s in json.loads(m.config_json)["signals"] if s["code"] == code), None)
        if not signal or signal["unit"] != check.unit:
            raise Problem(422, "VALIDATION_FAILED", "Use the signal unit from the frozen profile.")
        measurement = check.post_deviation if profile == "M03" else check.measured_Q
        result = "passed" if signal["low"] <= measurement <= signal["high"] else "failed"
        if profile == "M04" and check.disposition != "accepted":
            result = "failed" if check.disposition == "rejected" else "pending"
    else:
        result = check.result
    return dict(check.model_dump(mode="json"), result=result)
