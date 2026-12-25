"""PM-F04. Freeze the observations and options that the planner reviewed."""

import json
from uuid import uuid4

from fastapi import Request

from aimi.core import history, identity
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import Cursor, Limit
from aimi.core.wire import Page

from . import alerts
from .catalogue import canonical, stable
from .equipment_api import now, routes, transact
from .work_models import Approve, Approved, Recommendation

router = routes("Recommendations")
NO_MATCH = "No suspected condition: evidence does not match a known pattern"


def _option(row):
    return {
        "id": row.id,
        "name": row.name,
        "duration_min": row.duration_min,
        "interruption_min": row.interruption_min,
        "implications": row.implications,
        "parts": json.loads(row.usual_parts_json),
        "skills": json.loads(row.usual_skills_json),
        "action_kind": "corrective" if row.failure_mode_id else "inspection",
    }


def _support(ch):
    """Require the persistent deviations to be in the catalogue direction."""
    if ch["freshness"] != "current" or not ch["samples"]:
        return False, None
    points = ch["samples"][-5:]
    latest = points[-1]
    direction = latest.get("direction")
    if direction not in ("above", "below") or latest["low"] is None:
        return False, None

    def expected(s):
        return s["value"] > s["high"] if direction == "above" else s["value"] < s["low"]

    opposite = (
        latest["value"] < latest["low"]
        if direction == "above"
        else latest["value"] > latest["high"]
    )
    if opposite:
        return False, f"{ch['code']} moved against the expected {direction} direction."
    consistent = len(points) == 5 and sum(expected(p) for p in points) >= 3
    return consistent, None


def _build(c, n, p, decision, forecast, deadline):
    inspect = c.exec_driver_sql(
        "SELECT * FROM pm_action_option WHERE id=? AND failure_mode_id IS NULL",
        (stable("inspect", p["profile_id"]),),
    ).first()
    if not inspect:
        # A master-data-only component may have no published action library.
        return None
    result = c.exec_driver_sql(
        "SELECT explanation_json FROM pm_model_result WHERE id=?", (decision["model_result_id"],)
    ).scalar()
    explanation = json.loads(result or "{}")
    available = {
        k: explanation[k]
        for k in (
            "decision",
            "reason",
            "impacts",
            "rankings",
            "score",
            "problem_class",
            "scores",
            "novelty",
        )
        if k in explanation
    }
    statistical = {
        s
        for item in p["statistical"]
        if item["issue_group"] == n.issue_group
        for s in item["signal_ids"]
    }
    known = {
        s
        for item in decision.get("warnings", [])
        if item["issue_group"] == n.issue_group and n.issue_group != "unclassified"
        for s in item["signal_ids"]
    }
    contradictions = []
    if explanation.get("reason") in ("contradictory_profile", "inconsistent_pattern"):
        contradictions.append("Classifier disagrees with the observed profile.")
    channels = {}
    signals, gaps = [], []
    links = set()
    for ch in p["channels"]:
        sample = ch["samples"][-1] if ch["samples"] else None
        code = ch["code"]
        if ch["freshness"] != "current":
            gaps.append(f"{code}: {ch['freshness']}")
        elif sample and sample["observed_at"] != p["observed_at"]:
            gaps.append(f"{code}: readings are not aligned")
        consistent, conflict = _support(ch)
        if conflict:
            contradictions.append(conflict)
        if consistent and ch["signal_id"] in statistical | known:
            channels[code] = ch
        signals.append(
            dict(
                code=code,
                unit=ch["unit"],
                signal_id=ch["signal_id"],
                observation_id=sample["id"] if sample else None,
                observed_at=iso(sample["observed_at"]) if sample else None,
                freshness=ch["freshness"],
                **{
                    k: sample.get(k) if sample else None
                    for k in ("value", "low", "high", "context", "direction", "threshold", "usage")
                },
            )
        )
        links.update(s["id"] for s in ch["samples"][-5:])
    # Preserve the measured sensitivity ranking, including unavailable entries.
    evidence = set(decision.get("evidence_ids") or [])
    links.update(s["id"] for ch in p["channels"] for s in ch["samples"] if s["id"] in evidence)
    mode = None
    alternatives = []
    for row in c.exec_driver_sql(
        """SELECT * FROM pm_failure_mode WHERE component_type_id=? AND version_no=?
           ORDER BY issue_group,id""",
        (p["component_type_id"], p["revision"]),
    ):
        pattern = json.loads(row.pattern_json)
        driver = channels.get(pattern.get("driver"))
        if (
            n.status == "active"
            and row.issue_group == n.issue_group
            and driver
            and pattern.get("slot") == row.issue_group.split("_")[0]
            and driver["issue_group"] == row.issue_group
            and not contradictions
            and not p["gap"]
        ):
            mode = row
        else:
            alternatives.append(row.suspected_condition)
    options = [_option(inspect)]
    if mode:
        options = [
            _option(r)
            for r in c.exec_driver_sql(
                "SELECT * FROM pm_action_option WHERE failure_mode_id=? ORDER BY id", (mode.id,)
            )
        ] + options
    condition = c.exec_driver_sql(
        "SELECT name FROM pm_operating_condition WHERE id=?", (n.operating_condition_id,)
    ).scalar()
    formula = p["formula"]
    info = {
        "signals": signals,
        "operating_condition": condition,
        "change_began_at": iso(n.change_began_at),
        "method": n.method,
        "forecast_method": forecast.method,
        "explanation": available,
        "conflicts": contradictions,
        "alternatives": alternatives,
        "issue_group": n.issue_group,
        "epoch": p["epoch"],
        "status": n.status,
        "suspected_condition": mode.suspected_condition if mode else NO_MATCH,
        "confirmation_check": mode.confirmation_check if mode else inspect.implications,
        "formula": {
            k: formula.get(k)
            for k in (
                "signal_id",
                "level",
                "direction",
                "threshold",
                "slopes",
                "usage",
                "hours",
                "reason",
            )
        },
        "remaining_hours": [
            forecast.remaining_early,
            forecast.remaining_expected,
            forecast.remaining_late,
        ]
        if forecast.remaining_early is not None
        else None,
        "observation_ids": sorted(links),
    }
    timing = (
        f"Act by {deadline} using the earlier supported forecast and preparation time."
        if deadline
        else "Inspect promptly. " + (forecast.unavailable_reason or "No confirmed act-by date.")
    )
    if formula.get("observed_limit"):
        timing = "Maintenance threshold reached. Inspect immediately."
    return info, mode.id if mode else None, gaps, options, timing


def refresh(c, key, n, packet, decision, forecast, deadline):
    content = _build(c, n, packet, decision, forecast, deadline)
    if not content:
        return
    info, mode, gaps, options, timing = content
    old = c.exec_driver_sql(
        "SELECT * FROM pm_recommendation WHERE alert_id=? ORDER BY version_no DESC LIMIT 1", (key,)
    ).first()
    fields = (canonical(info), mode, canonical(gaps), options[0]["id"], canonical(options), timing)
    if old and fields == (
        old.what_changed_json,
        old.failure_mode_id,
        old.evidence_gaps_json,
        old.action_option_id,
        old.alternatives_json,
        old.timing_reason,
    ):
        return
    rid = str(uuid4())
    version = old.version_no + 1 if old else 1
    c.exec_driver_sql(
        "INSERT INTO pm_recommendation VALUES(?,?,?,?,?,?,?,?,?,?)",
        (rid, key, version, *fields, packet["cutoff"]),
    )
    if info["observation_ids"]:
        c.exec_driver_sql(
            "INSERT INTO pm_recommendation_evidence VALUES(?,?)",
            [(rid, oid) for oid in info["observation_ids"]],
        )
    history.record(
        c,
        history.system(),
        "recommendation.issue",
        "recommendation",
        rid,
        group=packet["asset_group_id"],
        after={
            "asset_id": packet["asset_id"],
            "alert_id": key,
            "version": version,
            "model_result_id": decision["model_result_id"],
            "forecast_id": forecast.id,
        },
    )


def _view(row):
    info = json.loads(row.what_changed_json)
    return {
        "id": row.id,
        "alert_id": row.alert_id,
        "version_no": row.version_no,
        "action_option_id": row.action_option_id,
        "what_changed": info,
        "failure_mode_id": row.failure_mode_id,
        "suspected_condition": info.get("suspected_condition", NO_MATCH),
        "provisional": bool(row.failure_mode_id),
        "confirmation_check": info.get("confirmation_check", "Inspection"),
        "evidence_gaps": json.loads(row.evidence_gaps_json),
        "options": json.loads(row.alternatives_json),
        "timing_reason": row.timing_reason,
        "created_at": iso(row.created_at),
        "decision_id": row.decision_id,
    }


def page(c, key, limit, cursor):
    if cursor and (
        len(cursor) > 18 or not cursor.isascii() or not cursor.isdecimal() or int(cursor) < 1
    ):
        raise Problem(422, "VALIDATION_FAILED")
    total = c.exec_driver_sql(
        "SELECT count(*) FROM pm_recommendation WHERE alert_id=?", (key,)
    ).scalar()
    rows = c.exec_driver_sql(
        """SELECT r.*,(SELECT d.id FROM pm_action_decision d WHERE d.recommendation_id=r.id
           ORDER BY d.rowid DESC LIMIT 1) AS decision_id FROM pm_recommendation r
           WHERE alert_id=? AND version_no<? ORDER BY version_no DESC LIMIT ?""",
        (key, int(cursor) if cursor else 2**63 - 1, limit + 1),
    ).all()
    return {
        "items": [_view(r) for r in rows[:limit]],
        "total": total,
        "next_cursor": str(rows[limit - 1].version_no) if len(rows) > limit else None,
    }


def highlighted(c, key):
    """Pin the first and approved versions on detail even after a long replay."""
    current = page(c, key, 50, None)
    items = current["items"]
    if current["next_cursor"]:
        rows = c.exec_driver_sql(
            """SELECT r.*,(SELECT d.id FROM pm_action_decision d WHERE d.recommendation_id=r.id
               ORDER BY d.rowid DESC LIMIT 1) AS decision_id FROM pm_recommendation r
               WHERE alert_id=? AND version_no<? AND (version_no=1 OR decision_id IS NOT NULL)
               ORDER BY version_no DESC""",
            (key, items[-1]["version_no"]),
        )
        items.extend(_view(r) for r in rows)
    return items


@router.get("/alerts/{id}/recommendations")
@identity.requires("pm.asset.read")
def versions(
    id: str, request: Request, limit: Limit = 50, cursor: Cursor = None
) -> Page[Recommendation]:
    def read(c, user, scope):
        alerts.find(c, id, scope)
        return page(c, id, limit, cursor)

    return identity._read(request, read)


def _superseded(previous, current):
    errors = []
    for field in (
        "timing_reason",
        "suspected_condition",
        "confirmation_check",
        "options",
        "evidence_gaps",
    ):
        if previous[field] != current[field]:
            errors.append({"field": field, "message": canonical(current[field])})
    if previous["what_changed"] != current["what_changed"]:
        info = current["what_changed"]
        errors.append(
            {
                "field": "what_changed",
                "message": "Updated evidence: "
                + ", ".join(
                    f"{s['code']} {s['value']} {s['unit']} ({s['observed_at']})"
                    for s in info["signals"]
                ),
            }
        )
    raise Problem(
        409, "RECOMMENDATION_SUPERSEDED", current_version=current["version_no"], errors=errors
    )


@router.post("/recommendations/{id}/decisions", status_code=201, dependencies=identity.CREATE)
@identity.requires("pm.action.approve")
def approve(id: str, body: Approve, request: Request) -> Approved:
    def check(c, scope):
        key = c.exec_driver_sql("SELECT alert_id FROM pm_recommendation WHERE id=?", (id,)).scalar()
        alerts.find(c, key, scope)

    def apply(c, ctx):
        from .resources import resolve_requirements

        row = c.exec_driver_sql(
            "SELECT *,NULL AS decision_id FROM pm_recommendation WHERE id=?", (id,)
        ).one()
        alert = alerts.find(c, row.alert_id)
        current = page(c, row.alert_id, 1, None)["items"][0]
        if current["id"] != id:
            _superseded(_view(row), current)
        if (
            alert["state"] == "closed"
            or c.exec_driver_sql(
                "SELECT 1 FROM pm_job WHERE alert_id=? AND status<>'completed'", (row.alert_id,)
            ).first()
        ):
            raise Problem(
                422, "INVALID_TRANSITION", "Only open issues without pending work can be approved."
            )
        alerts.staff(c, body.owner_user_id, alert["asset_group_id"])
        selected = next(
            (opt for opt in current["options"] if opt["id"] == body.action_option_id), None
        )
        if not selected:
            raise Problem(
                422, "VALIDATION_FAILED", "Select a feasible option for this recommendation."
            )
        override = body.action_option_id != row.action_option_id
        reason = history.required_reason(body.reason) if override else body.reason
        at = now(c)
        uid, jid = str(uuid4()), str(uuid4())
        code = "JOB-" + jid[:8].upper()
        snapshot = {
            "recommendation": current,
            "action_kind": selected["action_kind"],
            "option": selected,
            "alert": alerts.view(alert, at),
            "owner_user_id": body.owner_user_id,
        }
        c.exec_driver_sql(
            "INSERT INTO pm_action_decision VALUES(?,?,?,?,?,?,?,?)",
            (
                uid,
                id,
                body.action_option_id,
                int(override),
                reason,
                canonical(snapshot),
                ctx.uid,
                at,
            ),
        )
        c.exec_driver_sql(
            """INSERT INTO pm_job(id,code,asset_id,component_id,alert_id,action_decision_id,
               owner_user_id,duration_min) VALUES(?,?,?,?,?,?,?,?)""",
            (
                jid,
                code,
                alert["asset_id"],
                alert["component_id"],
                row.alert_id,
                uid,
                body.owner_user_id,
                selected["duration_min"],
            ),
        )
        resolve_requirements(c, jid)
        history.record(
            c,
            ctx,
            "action.approve",
            "action_decision",
            uid,
            group=alert["asset_group_id"],
            reason=reason,
            after={
                "job_id": jid,
                "asset_id": alert["asset_id"],
                "alert_id": row.alert_id,
                "recommendation_id": id,
                "action_option_id": body.action_option_id,
                "owner_user_id": body.owner_user_id,
                "duration_min": selected["duration_min"],
                "is_override": override,
            },
        )
        return {"job_id": jid, "decision_id": uid, "code": code}

    return transact(request, body.model_dump(), apply, created=True, preflight=check)
