"""Stock-and-crew timeline. Reservations are deducted from supply once and credited to their job."""

import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import Query, Request

from aimi.core import permissions
from aimi.core.clock import iso, parse_instant
from aimi.core.errors import Problem
from aimi.core.identity import _read, requires
from aimi.core.wire import Input, LocalDate, Output

from . import planning, resources, scheduling
from .calendar import local
from .equipment_api import now, routes
from .readiness import midnight

router = routes("Resource demand")
Kind = Literal["part", "crew"]


class DemandWork(Input):
    asset_id: str
    tag: str
    action: str
    job_id: str | None
    code: str | None
    version: int | None
    start_at: str | None
    basis: Literal["booking", "allocation", "window", "deadline", "forecast", "unplaced"]
    quantity: int
    reserved: int
    review_required: bool
    review_causes: list[str]
    provisional: bool


class Resolution(Input):
    kind: Literal["move", "delivery", "reallocate"]
    job_id: str
    candidate_id: str
    start_at: str
    delivery_id: str | None = None
    from_job_id: str | None = None
    replacement_at: str | None = None


class DeliveryLine(Input):
    id: str
    expected_date: str
    quantity: int
    reserved: int


class DemandLine(Input):
    site_id: str
    site: str
    kind: Kind
    resource_id: str
    code: str
    name: str
    date: str
    unit: Literal["units", "minutes"]
    available: int | None
    reserved: int | None
    deliveries: list[DeliveryLine]
    confirmed: int
    potential: int
    covered: int
    provisional: int
    remaining: int | None
    shortage: int | None
    first_shortage: bool
    latest_order_date: str | None
    limitation: str | None
    demand: list[DemandWork]
    competing_jobs: list[str]
    alternatives: list[Resolution]
    causes: list[str]


class DemandChoice(Input):
    id: str
    name: str


class DemandView(Output):
    from_date: str
    to_date: str
    groups: list[DemandChoice]
    sites: list[DemandChoice]
    parts: list[DemandChoice]
    skills: list[DemandChoice]
    items: list[DemandLine]
    unplaced: list[str]


def _read_demand(request, first, last, asset_group_id, site_id, part_id, skill_id, conflicts):
    def select(c, user, scope):
        if first:
            start = date.fromisoformat(first)
        else:
            zones = c.exec_driver_sql(
                """SELECT DISTINCT s.timezone FROM pm_site s
                JOIN pm_asset a ON a.site_id=s.id WHERE a.in_scope
                AND a.asset_group_id IN (SELECT value FROM json_each(?))
                AND (? IS NULL OR a.asset_group_id=?) AND (? IS NULL OR a.site_id=?)""",
                (scope.group_json, asset_group_id, asset_group_id, site_id, site_id),
            ).scalars()
            at = now(c)
            start = min((local(at, z).date() for z in zones), default=local(at, "UTC").date())
        end = (
            date.fromisoformat(last)
            if last
            else start + timedelta(days=min(29, (date.max - start).days))
        )
        if not 0 <= (end - start).days < 366 or start == date.min or end == date.max:
            planning.invalid("to", "Choose a period of one to 366 days.")
        return timeline(c, scope, start, end, asset_group_id, site_id, part_id, skill_id, conflicts)

    return _read(request, select)


@router.get("/resources/demand")
@requires("pm.asset.read")
def demand(
    request: Request,
    first: Annotated[LocalDate, Query(alias="from")],
    to: LocalDate,
    asset_group_id: str | None = None,
    site_id: str | None = None,
    part_id: str | None = None,
    skill_id: str | None = None,
) -> DemandView:
    return _read_demand(request, first, to, asset_group_id, site_id, part_id, skill_id, False)


@router.get("/resources/conflicts")
@requires("pm.asset.read")
def conflicts(
    request: Request,
    first: Annotated[LocalDate | None, Query(alias="from")] = None,
    to: LocalDate | None = None,
    asset_group_id: str | None = None,
    site_id: str | None = None,
    part_id: str | None = None,
    skill_id: str | None = None,
) -> DemandView:
    return _read_demand(request, first, to, asset_group_id, site_id, part_id, skill_id, True)


def _jobs(c, scope, group, site):
    return c.exec_driver_sql(
        """SELECT j.id,a.tag,b.start_at,b.review_required,b.review_causes_json,
        o.name AS action,o.id AS action_id,l.urgency_score,
        (SELECT min(capacity_date) FROM pm_crew_allocation
           WHERE job_id=j.id AND released_at IS NULL) AS reserved_date
        FROM pm_job j JOIN pm_asset a ON a.id=j.asset_id JOIN pm_alert l ON l.id=j.alert_id
        JOIN pm_action_decision d ON d.id=j.action_decision_id
        JOIN pm_action_option o ON o.id=d.action_option_id LEFT JOIN pm_booking b ON b.job_id=j.id
        WHERE j.status IN ('planned','in_progress') AND a.in_scope
          AND a.asset_group_id IN (SELECT value FROM json_each(?))
          AND (? IS NULL OR a.asset_group_id=?) AND (? IS NULL OR a.site_id=?)
        ORDER BY l.urgency_score DESC,j.id""",
        (scope.group_json, group, group, site, site),
    ).all()


def _start(c, row, job, scope):
    if row.start_at is not None:
        return row.start_at, "booking"
    if job.started_at is not None:
        return job.started_at, "booking"
    if row.reserved_date:
        for w in scheduling.windows(c, job.asset_id):
            if local(w["start_at"], job.timezone).date().isoformat() == row.reserved_date:
                return w["start_at"], "allocation"
        return midnight(date.fromisoformat(row.reserved_date), job.timezone), "allocation"
    evaluation = scheduling.evaluate(c, [job], scope)
    for candidate in evaluation["candidates"]:
        if candidate["id"] == evaluation["selected_id"]:
            return parse_instant(candidate["start_at"]), "window"
    # Keep the last eligible shift up to the deadline when supply alone prevents
    # scheduling. This is demand against that date, never a booking recommendation.
    for candidate in reversed(evaluation["candidates"]):
        if all(
            check["status"] == "pass" or check["name"] in ("parts", "crew")
            for check in candidate["checks"]
        ):
            return parse_instant(candidate["start_at"]), "window"
    deadline = scheduling._boundary(c, job)[1]
    if deadline:
        return midnight(date.fromisoformat(deadline), job.timezone), "deadline"
    upcoming = [w for w in scheduling.windows(c, job.asset_id) if w["start_at"] >= now(c)]
    if upcoming:
        return upcoming[0]["start_at"], "window"
    return None, "unplaced"


def _potential(c, scope, group, site):
    return c.exec_driver_sql(
        """SELECT a.id,a.tag,a.site_id,o.id AS action_id,o.name,o.usual_parts_json,
        o.usual_skills_json,f.act_by_date,f.early_date,f.expected_date,f.uncertainty_json
        FROM pm_asset a JOIN pm_alert l ON l.asset_id=a.id
        JOIN pm_recommendation r ON r.id=(SELECT id FROM pm_recommendation
             WHERE alert_id=l.id ORDER BY version_no DESC LIMIT 1)
        JOIN pm_action_option o ON o.id=r.action_option_id
        JOIN pm_forecast f ON f.id=(SELECT id FROM pm_forecast
             WHERE component_id=l.component_id AND issued_at<=? ORDER BY version_no DESC LIMIT 1)
        WHERE a.in_scope AND l.state<>'closed' AND f.status='available'
            AND NOT EXISTS (SELECT 1 FROM pm_job j WHERE j.alert_id=l.id
                OR (j.component_id=l.component_id AND j.status<>'completed'))
            AND a.asset_group_id IN (SELECT value FROM json_each(?))
            AND (? IS NULL OR a.asset_group_id=?) AND (? IS NULL OR a.site_id=?)
        ORDER BY coalesce(f.act_by_date,f.early_date,f.expected_date),a.tag,o.id,l.id""",
        (now(c), scope.group_json, group, group, site, site),
    )


def _expand(c, scope, group, site, first, last, catalogue):
    events = defaultdict(lambda: defaultdict(list))
    jobs = {}
    covered = set()
    unplaced = []
    for row in _jobs(c, scope, group, site):
        job = resources.job(c, row.id, scope)
        covered.add((job.asset_id, row.action_id))
        start, basis = _start(c, row, job, scope)
        if start is None:
            needs = [
                f"{amount} {code} {unit}"
                for unit, raw in (
                    ("units", job.usual_parts_json),
                    ("minutes", job.usual_skills_json),
                )
                for code, amount in json.loads(raw).items()
            ]
            unplaced.append(
                f"{row.tag} · {job.code} · confirmed · {', '.join(needs)} · choose a service date."
            )
            continue
        day = local(start, job.timezone).date().isoformat()
        jobs[job.id] = (job, start, row.urgency_score)
        if day > last:
            continue
        work = {
            "asset_id": job.asset_id,
            "tag": row.tag,
            "action": row.action,
            "job_id": job.id,
            "code": job.code,
            "version": job.version,
            "start_at": iso(start),
            "basis": basis,
            "review_required": bool(row.review_required),
            "review_causes": json.loads(row.review_causes_json or "[]"),
            "provisional": False,
            "reserved": 0,
        }
        parts, crew, missing = resources._requirements(c, [job], start)
        for label in sorted(missing):
            unplaced.append(f"{row.tag} · {job.code} · {label} need confirmation.")
        for key, values in parts.items():
            events[(job.site_id, "part", key)][day].append(dict(work, quantity=values[job.id]))
        for (key, when), values in crew.items():
            events[(job.site_id, "crew", key)][when].append(dict(work, quantity=values[job.id]))
    for row in _potential(c, scope, group, site):
        identity = (row.id, row.action_id)
        meta = json.loads(row.uncertainty_json or "{}")
        when = min(
            filter(
                None,
                [
                    row.act_by_date,
                    meta.get("formula_act_by_date"),
                    meta.get("first_overdue_act_by_date"),
                ],
            ),
            default=row.early_date or row.expected_date,
        )
        if identity in covered or not when or not first <= when <= last:
            continue
        covered.add(identity)
        for kind, raw in (("part", row.usual_parts_json), ("crew", row.usual_skills_json)):
            for code, qty in json.loads(raw).items():
                key = catalogue.get((kind, code))
                if key is None:
                    unplaced.append(f"{row.tag} · {row.name} · {code} needs confirmation.")
                    continue
                events[(row.site_id, kind, key)][when].append(
                    {
                        "asset_id": row.id,
                        "tag": row.tag,
                        "action": row.name,
                        "job_id": None,
                        "code": None,
                        "version": None,
                        "start_at": None,
                        "basis": "forecast",
                        "quantity": qty,
                        "review_required": False,
                        "review_causes": [],
                        "provisional": True,
                        "reserved": 0,
                    }
                )
    return events, jobs, unplaced


def _reservations(c, site, kind, key):
    if kind == "part":
        return c.exec_driver_sql(
            """SELECT p.job_id,p.quantity AS qty,NULL AS day,a.asset_group_id,
           CASE WHEN d.received_at IS NULL THEN d.id END AS delivery_id,
           CASE WHEN d.received_at IS NULL THEN d.expected_date END AS due
           FROM pm_part_allocation p JOIN pm_job j ON p.job_id=j.id JOIN pm_asset a ON a.id=j.asset_id
           LEFT JOIN pm_part_delivery d ON d.id=p.delivery_id
           WHERE p.site_id=? AND p.part_id=? AND p.released_at IS NULL""",
            (site, key),
        ).all()
    return c.exec_driver_sql(
        """SELECT p.job_id,p.minutes AS qty,p.capacity_date AS day,a.asset_group_id,
        NULL AS delivery_id,NULL AS due
        FROM pm_crew_allocation p JOIN pm_job j ON p.job_id=j.id JOIN pm_asset a ON a.id=j.asset_id
        WHERE p.site_id=? AND p.skill_id=? AND p.released_at IS NULL""",
        (site, key),
    ).all()


def _deliveries(c, site, key, held):
    reserved = Counter()
    for h in held:
        reserved[h.delivery_id] += h.qty
    return [
        {
            "id": row.id,
            "expected_date": row.expected_date,
            "quantity": row.quantity,
            "reserved": reserved[row.id],
        }
        for row in c.exec_driver_sql(
            """SELECT id,expected_date,quantity FROM pm_part_delivery
            WHERE site_id=? AND part_id=? AND received_at IS NULL ORDER BY expected_date,id""",
            (site, key),
        )
    ]


def _swap(c, scope, jobs, row, start, urgency, held):
    """A transfer is an option only if both jobs still have a passing window."""
    from .option_snapshot import capture, overlay, project, remove_holds

    candidates = sorted(
        {
            h.job_id
            for h in held
            if h.job_id in jobs
            and jobs[h.job_id][2] < urgency
            and jobs[h.job_id][0].asset_group_id == row.asset_group_id
        }
    )
    if not candidates:
        return None
    tables = capture(c, row.asset_group_id)
    for jid in candidates:
        other, _, _ = jobs[jid]
        if other.status != "planned":
            continue
        with overlay(tables) as copy:
            remove_holds(copy, other.id)
            choices = scheduling.evaluate(copy, [row], scope)["candidates"]
            selected = next(
                (w for w in choices if w["status"] == "pass" and w["start_at"] == iso(start)), None
            )
            if not selected:
                continue
            project(copy, row, start, scope)
            choices = scheduling.evaluate(copy, [other], scope)["candidates"]
            alt = next((w for w in choices if w["status"] == "pass"), None)
            if alt:
                return {
                    "kind": "reallocate",
                    "job_id": row.id,
                    "from_job_id": jid,
                    "start_at": iso(start),
                    "candidate_id": selected["id"],
                    "replacement_at": alt["start_at"],
                }
    return None


def _alternatives(c, scope, jobs, work, held, kind, key):
    result = []
    for item in work:
        if item["job_id"] is None or (
            item["reserved"] == item["quantity"]
            and not item["review_required"]
            and not item["provisional"]
        ):
            # Moving already covered work alone cannot free a consumed kit.
            # A transfer must instead pass both sides of _swap.
            continue
        row, start, urgency = jobs[item["job_id"]]
        if row.status != "planned" or row.alert_state == "closed":
            continue
        choices = scheduling.evaluate(c, [row], scope)["candidates"]
        passing = sorted((w for w in choices if w["status"] == "pass"), key=lambda w: w["start_at"])
        moved = delivered = False
        for w in passing:
            new_start = parse_instant(w["start_at"])
            base = {"job_id": row.id, "candidate_id": w["id"], "start_at": w["start_at"]}
            if not delivered and kind == "part":
                kits = resources.coverage(c, [row], new_start, scope)[1]
                need = next((k for k in kits if k["part_id"] == key and k["delivery_id"]), None)
                if need:
                    result.append(dict(kind="delivery", delivery_id=need["delivery_id"], **base))
                    delivered = True
            if new_start != start and not moved:
                result.append(dict(kind="move", **base))
                moved = True
        if not any(w["start_at"] == iso(start) for w in passing):
            swap = _swap(c, scope, jobs, row, start, urgency, held)
            if swap:
                result.append(swap)
    return sorted(result, key=lambda x: (x["start_at"], x["kind"], x["job_id"]))


def _walk(c, scope, site, name, kind, resource, events, jobs, first, last, conflicts):
    part = kind == "part"
    held = _reservations(c, site, kind, resource.id)
    deliveries = _deliveries(c, site, resource.id, held) if part else []
    dates = set(events)
    if part:
        stock = c.exec_driver_sql(
            "SELECT on_hand FROM pm_part_stock WHERE part_id=? AND site_id=?", (resource.id, site)
        ).scalar()
        dates.update(d["expected_date"] for d in deliveries)
        if stock is not None or held or deliveries:
            dates.add(first)
    else:
        shifts = dict(
            c.exec_driver_sql(
                """SELECT capacity_date,capacity_min FROM pm_crew_capacity
            WHERE skill_id=? AND site_id=? AND capacity_date BETWEEN ? AND ?""",
                (resource.id, site, first, last),
            ).all()
        )
        dates.update(shifts)
        dates.update(h.day for h in held if first <= h.day <= last)
    incurred = 0
    competing = set()
    prior_short = False
    for when in sorted(dates):
        if when > last or (not part and when < first):
            continue
        if not part:
            stock = shifts.get(when)
            incurred = 0
            competing.clear()
        rows = [r for r in held if part or r.day == when]
        hidden = any(r.asset_group_id not in scope.groups for r in rows)
        reserved = sum(r.qty for r in rows if not r.delivery_id)
        available = stock - reserved if stock is not None else None
        eligible = [d for d in deliveries if d["expected_date"] <= when]
        expected = sum(d["quantity"] - d["reserved"] for d in eligible)
        competing.update(r.job_id for r in rows if r.asset_group_id in scope.groups)
        work = events.get(when, [])
        confirmed = potential = covered = provisional = 0
        causes = []
        for item in work:
            jid = item["job_id"]
            if not jid:
                potential += item["quantity"]
                continue
            competing.add(jid)
            current = [r for r in rows if r.job_id == jid]
            credit = sum(r.qty for r in current if not r.due or r.due <= when)
            incoming = sum(r.qty for r in current if r.due and r.due <= when)
            item["reserved"] = min(credit, item["quantity"])
            item["provisional"] = bool(incoming)
            confirmed += item["quantity"]
            covered += item["reserved"]
            provisional += min(incoming, item["reserved"])
            incurred += item["quantity"] - item["reserved"]
            causes.extend(item["review_causes"])
        remaining = (available or 0) + expected - incurred
        unknown = stock is None and (remaining < 0 or not expected)
        shortage = None if unknown else max(0, -remaining)
        short = bool(shortage or (unknown and confirmed))
        first_shortage = short and not prior_short
        prior_short = short if when >= first else False
        if when < first:
            continue
        limitation = None
        order = None
        if part:
            lead = resource.lead_time_days
            d = date.fromisoformat(when)
            if not resource.lead_time_reliable or lead is None or lead >= d.toordinal():
                limitation = "Lead time not reliable"
            elif confirmed:
                order = (d - timedelta(days=lead)).isoformat()
        if hidden:
            if not work:
                # A non-visible allocation must not add its own dates to the response.
                continue
            causes = [permissions.OUTSIDE]
        elif unknown and confirmed:
            causes.append("Supply needs confirmation.")
        elif shortage:
            causes.append("Insufficient stock." if part else "Insufficient crew minutes.")
        elif provisional or (incurred > max(0, available or 0) and confirmed):
            causes.append("Expected delivery pending receipt.")
        if conflicts and not causes:
            continue
        alternatives = []
        if conflicts and not hidden and work:
            alternatives = _alternatives(c, scope, jobs, work, rows, kind, resource.id)
        yield {
            "site_id": site,
            "site": name,
            "kind": kind,
            "resource_id": resource.id,
            "code": resource.code,
            "name": resource.name,
            "date": when,
            "unit": "units" if part else "minutes",
            "available": None if hidden else available,
            "reserved": None if hidden else reserved,
            "deliveries": [] if hidden else deliveries,
            "confirmed": confirmed,
            "potential": potential,
            "covered": covered,
            "provisional": provisional,
            "remaining": None if hidden or unknown else remaining,
            "shortage": None if hidden else shortage,
            "first_shortage": first_shortage and not hidden,
            "latest_order_date": order,
            "limitation": limitation,
            "demand": work,
            "competing_jobs": sorted(competing),
            "alternatives": alternatives,
            "causes": list(dict.fromkeys(causes)),
        }


def timeline(c, scope, start, end, group, site, part, skill, conflicts):
    first, last = start.isoformat(), end.isoformat()
    groups = dict(
        c.exec_driver_sql(
            """SELECT id,name FROM pm_asset_group WHERE id IN
        (SELECT value FROM json_each(?)) ORDER BY name,id""",
            (scope.group_json,),
        ).all()
    )
    sites = dict(
        c.exec_driver_sql(
            """SELECT DISTINCT s.id,s.name FROM pm_site s JOIN pm_asset a ON s.id=a.site_id
          WHERE a.asset_group_id IN (SELECT value FROM json_each(?)) AND a.in_scope AND (? IS NULL OR a.asset_group_id=?)
          ORDER BY s.name,s.id""",
            (scope.group_json, group, group),
        ).all()
    )
    parts = (
        {r.id: r for r in c.exec_driver_sql("SELECT * FROM pm_part ORDER BY code")}
        if groups
        else {}
    )
    skills = (
        {r.id: r for r in c.exec_driver_sql("SELECT * FROM pm_skill ORDER BY code")}
        if groups
        else {}
    )
    for key, items in [(site, sites), (group, groups), (part, parts), (skill, skills)]:
        if key is not None and key not in items:
            raise Problem(404, "NOT_FOUND")
    catalogue = {
        (kind, r.code): r.id
        for kind, items in [("part", parts), ("crew", skills)]
        for r in items.values()
    }
    events, jobs, unplaced = _expand(c, scope, group, site, first, last, catalogue)
    result = []
    for sid, name in sites.items():
        if site and sid != site:
            continue
        for kind, records, chosen in [("part", parts, part), ("crew", skills, skill)]:
            if (part or skill) and not chosen:
                continue
            for key, resource in records.items():
                if chosen and key != chosen:
                    continue
                result.extend(
                    _walk(
                        c,
                        scope,
                        sid,
                        name,
                        kind,
                        resource,
                        events[(sid, kind, key)],
                        jobs,
                        first,
                        last,
                        conflicts,
                    )
                )
    return {
        "from_date": first,
        "to_date": last,
        "groups": [{"id": i, "name": n} for i, n in groups.items()],
        "sites": [{"id": i, "name": n} for i, n in sites.items()],
        "parts": [{"id": r.id, "name": f"{r.code} · {r.name}"} for r in parts.values()],
        "skills": [{"id": r.id, "name": f"{r.code} · {r.name}"} for r in skills.values()],
        "items": sorted(
            result, key=lambda row: (row["date"], row["site"], row["kind"], row["code"])
        ),
        "unplaced": unplaced,
    }
