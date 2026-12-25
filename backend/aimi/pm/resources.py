"""Supply checks are read-only. Recompute under the caller's write lock before reserving."""

import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import Request, Response

from aimi.core import history, permissions
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, EDIT, Cursor, Limit, _read, requires
from aimi.core.wire import Input, Instant, Output, Page

from . import planning
from .calendar import local
from .equipment_api import now, routes, transact
from .planning import MANAGE, Crew, Delivery, Part, ResourceEdit, Skill, Stock, SupplyKind
from .readiness import midnight

router = routes("Parts and crew")
MINUTE = 60_000
SCOPE = "a.asset_group_id IN (SELECT value FROM json_each(?))"


class Allocation(planning.Versioned):
    start_at: Instant


class Release(Input):
    reason: planning.Text | None = None


class Reservation(Input):
    id: str
    site_id: str
    job_id: str
    released_at: str | None


class PartReservation(Reservation):
    kind: Literal["part"]
    part_id: str
    delivery_id: str | None
    quantity: int
    confirmed_by: str
    confirmed_at: str


class CrewReservation(Reservation):
    kind: Literal["crew"]
    skill_id: str
    capacity_date: str
    minutes: int


class ReleasedPart(PartReservation, Output):
    pass


class ReleasedCrew(CrewReservation, Output):
    pass


class ReservationView(Output):
    job_id: str
    allocations: list[PartReservation | CrewReservation]


def job(c, jid, scope=None):
    clause = f"AND {SCOPE}" if scope else ""
    row = c.exec_driver_sql(
        f"""SELECT j.*,a.asset_group_id,a.site_id,t.timezone,
          r.id AS recommendation_id,r.created_at,d.decided_at,l.state AS alert_state,
          (SELECT id FROM pm_recommendation WHERE alert_id=j.alert_id
           ORDER BY version_no DESC LIMIT 1) AS latest_id,
          o.compatibility_group,o.usual_parts_json,o.usual_skills_json
        FROM pm_job j JOIN pm_asset a ON a.id=j.asset_id
        JOIN pm_component m ON m.id=j.component_id AND m.asset_id=a.id
        JOIN pm_site t ON t.id=a.site_id
        JOIN pm_alert l ON l.id=j.alert_id AND l.component_id=m.id AND l.asset_id=a.id
        JOIN pm_action_decision d ON d.id=j.action_decision_id
        JOIN pm_action_option o ON o.id=d.action_option_id
        JOIN pm_recommendation r ON r.id=d.recommendation_id AND r.alert_id=l.id
        WHERE j.id=? {clause}""",
        (jid, scope.group_json) if scope else (jid,),
    ).first()
    if not row:
        raise Problem(404, "NOT_FOUND")
    return row


def planned(row, *, current=True):
    if row.status != "planned" or row.alert_state == "closed":
        raise Problem(409, "INVALID_TRANSITION", "Select a planned job with an open alert.")
    if current and row.recommendation_id != row.latest_id:
        raise Problem(409, "RECOMMENDATION_SUPERSEDED")


def resolve_requirements(c, job_id):
    """Snapshot the approved option, including an override, at job creation."""
    row = job(c, job_id)
    for kind, raw in (("part", row.usual_parts_json), ("skill", row.usual_skills_json)):
        entries = json.loads(raw)
        if not isinstance(entries, dict):
            planning.invalid("action_option_id")
        for code, amount in entries.items():
            if not isinstance(code, str) or type(amount) != int or not 0 < amount < 2**31:
                planning.invalid("action_option_id")
            # A missing catalogue code remains an explicit unconfirmed requirement.
            c.exec_driver_sql(
                f"""INSERT INTO pm_job_{kind}
                SELECT ?,id,? FROM pm_{kind} WHERE code=? ON CONFLICT DO NOTHING""",
                (job_id, amount, code),
            )


def _requirements(c, jobs, start):
    parts = defaultdict(dict)
    crew = defaultdict(dict)
    missing = set()
    for row in jobs:
        for kind, raw in (("part", row.usual_parts_json), ("skill", row.usual_skills_json)):
            expected = json.loads(raw)
            for key, amount, code in c.exec_driver_sql(
                f"""SELECT t.id,d.{"quantity" if kind == "part" else "crew_min"},t.code
              FROM pm_job_{kind} d JOIN pm_{kind} t ON d.{kind}_id=t.id WHERE job_id=?""",
                (row.id,),
            ):
                expected.pop(code, None)
                if kind == "part":
                    parts[key][row.id] = amount
                    continue
                # Split across actual local midnights, even on short and long days.
                instant = start
                while amount:
                    day = local(instant, row.timezone).date()
                    end = midnight(day + timedelta(days=1), row.timezone)
                    minutes = min(amount, (end - instant + MINUTE - 1) // MINUTE)
                    crew[(key, day.isoformat())][row.id] = minutes
                    amount -= minutes
                    instant += minutes * MINUTE
            if expected:
                missing.add("parts" if kind == "part" else "crew")
    return parts, crew, missing


def _check(name, observed, required, description, *, hidden=False, **extra):
    status = "unconfirmed" if observed is None else "pass" if observed >= required else "conflict"
    reason = (
        description
        + " "
        + {
            "unconfirmed": "needs confirmation.",
            "pass": "is available.",
            "conflict": "is insufficient.",
        }[status]
    )
    if hidden:
        observed = None
        if status != "pass":
            reason = permissions.OUTSIDE
    return dict(
        name=name, status=status, observed=observed, required=required, reason=reason, **extra
    )


def _parts(c, site, key, requests, day, ids, scope):
    stock = c.exec_driver_sql(
        """SELECT p.code,s.on_hand,p.lead_time_days,p.lead_time_reliable
        FROM pm_part p LEFT JOIN pm_part_stock s ON s.part_id=p.id AND s.site_id=?
        WHERE p.id=?""",
        (site, key),
    ).one()
    held = Counter()
    hidden = False
    for allocation in c.exec_driver_sql(
        """SELECT d.received_at,p.delivery_id,p.quantity,a.asset_group_id
        FROM pm_part_allocation p JOIN pm_job j ON p.job_id=j.id JOIN pm_asset a ON a.id=j.asset_id
        LEFT JOIN pm_part_delivery d ON d.id=p.delivery_id
        WHERE p.part_id=? AND p.site_id=? AND p.released_at IS NULL
          AND p.job_id NOT IN (SELECT value FROM json_each(?))""",
        (key, site, ids),
    ):
        held[allocation.delivery_id if allocation.received_at is None else None] += (
            allocation.quantity
        )
        if scope and allocation.asset_group_id not in scope.groups:
            hidden = True
    sources = {None: max(0, (stock.on_hand or 0) - held[None])}
    for did, qty in c.exec_driver_sql(
        """SELECT id,quantity FROM pm_part_delivery
        WHERE part_id=? AND site_id=? AND received_at IS NULL AND expected_date<=?
        ORDER BY expected_date,id""",
        (key, site, day),
    ):
        sources[did] = max(0, qty - held[did])
    required = sum(requests.values())
    available = sum(sources.values())
    if stock.on_hand is None and available < required:
        available = None
    order = None
    if stock.lead_time_reliable:
        when = date.fromisoformat(day)
        if stock.lead_time_days < when.toordinal():
            order = (when - timedelta(days=stock.lead_time_days)).isoformat()
    result = _check(
        "parts",
        available,
        required,
        stock.code + " kit",
        hidden=hidden,
        code=stock.code,
        date=day,
        latest_order_date=order,
        lead_time_reliable=bool(stock.lead_time_reliable),
    )
    takes = []
    for jid, count in requests.items():
        for did, free in sources.items():
            amount = min(count, free)
            if amount:
                takes.append(
                    {"job_id": jid, "part_id": key, "delivery_id": did, "quantity": amount}
                )
                sources[did] -= amount
                count -= amount
    return result, takes


def coverage(c, jobs, start, scope=None):
    """Return explanations and a tentative source breakdown, never writing any rows."""
    site = jobs[0].site_id
    ids = json.dumps([row.id for row in jobs])
    parts, crew, missing = _requirements(c, jobs, start)
    checks = [_check(name, None, None, "Approved " + name) for name in sorted(missing)]
    kits = []
    shifts = []
    for key, requests in parts.items():
        day = local(start, jobs[0].timezone).date().isoformat()
        result, takes = _parts(c, site, key, requests, day, ids, scope)
        checks.append(result)
        kits.extend(takes)
    for (skill, day), requests in crew.items():
        shift = c.exec_driver_sql(
            """SELECT s.code,t.capacity_min FROM pm_skill s LEFT JOIN pm_crew_capacity t
            ON t.skill_id=s.id AND t.site_id=? AND t.capacity_date=? WHERE s.id=?""",
            (site, day, skill),
        ).one()
        free = shift.capacity_min
        hidden = False
        for held in c.exec_driver_sql(
            """SELECT r.minutes,a.asset_group_id FROM pm_crew_allocation r
            JOIN pm_job j ON j.id=r.job_id JOIN pm_asset a ON a.id=j.asset_id
            WHERE r.skill_id=? AND r.site_id=? AND r.capacity_date=? AND r.released_at IS NULL
            AND r.job_id NOT IN (SELECT value FROM json_each(?))""",
            (skill, site, day, ids),
        ):
            if free is not None:
                free -= held.minutes
            if scope and held.asset_group_id not in scope.groups:
                hidden = True
        checks.append(
            _check(
                "crew",
                free,
                sum(requests.values()),
                shift.code + " minutes",
                hidden=hidden,
                code=shift.code,
                date=day,
            )
        )
        shifts.extend(
            {"job_id": jid, "skill_id": skill, "capacity_date": day, "minutes": amount}
            for jid, amount in requests.items()
        )
    return checks, kits, shifts


def require_supply(checks):
    for state in ("conflict", "unconfirmed"):
        for check in checks:
            if check["name"] in ("parts", "crew") and check["status"] == state:
                raise Problem(
                    409,
                    "INSUFFICIENT_STOCK" if state == "conflict" else "PLAN_OUT_OF_DATE",
                    check["reason"],
                )


def active(c, *, jid=None, scope=None, aid=None):
    rows = []
    for kind in ("part", "crew"):
        sql = f"""SELECT r.* FROM pm_{kind}_allocation r JOIN pm_job j ON j.id=r.job_id
            JOIN pm_asset a ON a.id=j.asset_id WHERE 1=1"""
        args = []
        if scope:
            sql += f" AND {SCOPE}"
            args.append(scope.group_json)
        if jid:
            sql += " AND j.id=?"
            args.append(jid)
        if aid:
            sql += " AND r.id=?"
            args.append(aid)
        else:
            sql += " AND r.released_at IS NULL"
        for row in c.exec_driver_sql(sql + " ORDER BY r.id", tuple(args)).mappings():
            rows.append(
                dict(
                    kind=kind,
                    **{
                        k: iso(v) if k.endswith("_at") and v is not None else v
                        for k, v in row.items()
                    },
                )
            )
    return rows


def reserve(c, jobs, start, ctx, *, scope=None, make_id=uuid4):
    """Caller holds BEGIN IMMEDIATE. Replace only after every kit and shift passes."""
    checks, kits, shifts = coverage(c, jobs, start, scope)
    require_supply(checks)
    at = now(c)
    result = []
    for row in jobs:
        previous = active(c, jid=row.id)
        # Booking may immediately follow explicit allocation. Keep its source,
        # allocation IDs and confirmer if the requested coverage already matches.
        wanted = [r for r in kits + shifts if r["job_id"] == row.id]
        if len(previous) == len(wanted) and all(
            any(
                saved["site_id"] == row.site_id and need.items() <= saved.items()
                for saved in previous
            )
            for need in wanted
        ):
            result.extend(previous)
            continue
        for kind, takes in (("part", kits), ("crew", shifts)):
            c.exec_driver_sql(
                f"""UPDATE pm_{kind}_allocation SET released_at=?
                WHERE job_id=? AND released_at IS NULL""",
                (at, row.id),
            )
            for record in takes:
                if record["job_id"] != row.id:
                    continue
                fields = dict(id=str(make_id()), site_id=row.site_id, **record)
                if kind == "part":
                    fields.update(confirmed_by=ctx.uid, confirmed_at=at)
                c.exec_driver_sql(
                    f"""INSERT INTO pm_{kind}_allocation ({",".join(fields)})
                    VALUES ({",".join("?" for k in fields)})""",
                    tuple(fields.values()),
                )
        rows = active(c, jid=row.id)
        history.record(
            c,
            ctx,
            "allocation.reserve",
            "job",
            row.id,
            group=row.asset_group_id,
            before={"job_id": row.id, "allocations": previous},
            after={"job_id": row.id, "allocations": rows, "start_at": iso(start)},
        )
        result.extend(rows)
    return result


@router.get("/resources/allocations")
@requires(MANAGE)
def allocations(
    request: Request, limit: Limit = 50, cursor: Cursor = None
) -> Page[PartReservation | CrewReservation]:
    return _read(
        request, lambda c, user, scope: planning.page(active(c, scope=scope), limit, cursor)
    )


@router.get("/resources/{resource}")
@requires(MANAGE)
def supply(
    request: Request, resource: SupplyKind, limit: Limit = 50, cursor: Cursor = None
) -> Page[planning.SupplyView]:
    return _read(
        request, lambda c, user, scope: planning.listing(c, scope, resource, limit, cursor)
    )


@router.post("/resources/{resource}", dependencies=CREATE, status_code=201)
@requires(MANAGE)
def create_supply(
    request: Request,
    response: Response,
    resource: SupplyKind,
    body: Part | Skill | Stock | Delivery | Crew,
) -> planning.SupplyView:
    # Skill and Part share the two required fields.
    if (
        resource == "skills"
        and isinstance(body, Part)
        and body.model_fields_set == {"name", "code"}
    ):
        body = Skill(code=body.code, name=body.name)
    return planning.write(resource, body, request, response)


@router.patch("/resources/{resource}", dependencies=EDIT)
@requires(MANAGE)
def edit_supply(
    request: Request, response: Response, resource: SupplyKind, body: ResourceEdit
) -> planning.SupplyView:
    return planning.write(resource, body, request, response, edit=True)


@router.post("/jobs/{jid}/allocations", dependencies=EDIT, status_code=201)
@requires(MANAGE)
def allocate(jid: str, body: Allocation, request: Request) -> ReservationView:
    def apply(c, ctx):
        scope = permissions.require(c, ctx.uid, MANAGE)
        row = job(c, jid, scope)
        planning.match(request, body, row.version)
        planned(row, current=False)
        booked = c.exec_driver_sql(
            "SELECT start_at FROM pm_booking WHERE job_id=?", (jid,)
        ).scalar()
        if body.start_at < now(c) or booked is not None and booked != body.start_at:
            raise Problem(409, "PLAN_OUT_OF_DATE")
        return {
            "data_origin": "synthetic",
            "job_id": jid,
            "allocations": reserve(c, [row], body.start_at, ctx, scope=scope),
        }

    return transact(
        request,
        {"input": body.model_dump()},
        apply,
        created=True,
        preflight=lambda c, scope: job(c, jid, scope),
    )


@router.post("/allocations/{id}/release", dependencies=CREATE)
@requires(MANAGE)
def release(id: str, body: Release, request: Request) -> ReleasedPart | ReleasedCrew:
    from .bookings import review

    def check(c, scope):
        if not active(c, scope=scope, aid=id):
            raise Problem(404, "NOT_FOUND")

    def apply(c, ctx):
        allocation = active(c, aid=id)[0]
        row = job(c, allocation["job_id"])
        if allocation["released_at"] or row.status != "planned":
            raise Problem(
                409,
                "INVALID_TRANSITION",
                "Only active reservations for planned jobs may be released.",
            )
        at = now(c)
        c.exec_driver_sql(
            f"UPDATE pm_{allocation['kind']}_allocation SET released_at=? WHERE id=?", (at, id)
        )
        after = {**allocation, "released_at": iso(at)}
        history.record(
            c,
            ctx,
            "allocation.release",
            "allocation",
            id,
            group=row.asset_group_id,
            before=allocation,
            after=after,
            reason=body.reason,
        )
        review(c, ctx, "allocation released", job_id=row.id)
        return dict(data_origin="synthetic", **after)

    return transact(request, body.model_dump(), apply, preflight=check)
