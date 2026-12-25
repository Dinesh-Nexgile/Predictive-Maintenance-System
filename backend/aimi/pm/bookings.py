"""Atomic confirmation, rescheduling, shared stops and non-mutating date review."""

import json
from collections import defaultdict
from itertools import combinations
from uuid import uuid4

from fastapi import Request, Response
from pydantic import Field

from aimi.core import commands, history, permissions
from aimi.core.clock import iso, parse_instant
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, EDIT, Cursor, Limit, _read, requires
from aimi.core.wire import Input, Instant, Output, Page

from . import planning, resources, scheduling
from .equipment_api import now, routes, transact
from .planning import Count, Key
from .scheduling import CONFIRM

router = routes("Bookings")


class Confirm(planning.Versioned):
    evaluation_id: Key
    candidate_id: Key
    exception_reason: str | None = Field(default=None, max_length=1000)


class Move(Confirm):
    reason: str | None = Field(default=None, max_length=1000)


class Shared(Input):
    asset_id: Key
    candidate_id: Key
    job_ids: list[Key] = Field(min_length=2, max_length=100)
    versions: list[Count]
    recommendation_ids: list[Key]
    start_at: Instant
    end_at: Instant


class Revision(Input):
    id: str
    booking_id: str
    revision_no: int
    old_start_at: str | None
    old_end_at: str | None
    new_start_at: str
    new_end_at: str
    actor_user_id: str
    occurred_at: str
    reason: str | None


class BookingView(resources.ReservationView):
    id: str
    asset_id: str
    shared_stop_id: str | None
    version: int
    start_at: str
    end_at: str
    confirmed_by: str
    confirmed_at: str
    exception_reason: str | None
    review_required: bool
    review_causes: list[str]
    revisions: list[Revision]
    earliest_window: scheduling.Candidate | None


class SharedView(Output):
    id: str
    bookings: list[BookingView]


def _find(c, bid, scope):
    row = (
        c.exec_driver_sql(
            f"""SELECT b.*,j.asset_id FROM pm_booking b
        JOIN pm_job j ON j.id=b.job_id JOIN pm_asset a ON a.id=j.asset_id
        WHERE b.id=? AND {resources.SCOPE}""",
            (bid, scope.group_json),
        )
        .mappings()
        .first()
    )
    if row is None:
        raise Problem(404, "NOT_FOUND")
    return row


def _times(row):
    return {k: iso(v) if k.endswith("_at") and v is not None else v for k, v in row.items()}


def _snapshot(row):
    data = _times(row)
    data["review_required"] = bool(data["review_required"])
    data["review_causes"] = json.loads(data.pop("review_causes_json") or "[]")
    return data


def _details(c, row, scope):
    data = _snapshot(row)
    data["revisions"] = [
        _times(rev)
        for rev in c.exec_driver_sql(
            """SELECT * FROM pm_booking_revision
                      WHERE booking_id=? ORDER BY revision_no""",
            (row["id"],),
        ).mappings()
    ]
    data["allocations"] = resources.active(c, jid=row["job_id"])
    data["earliest_window"] = None
    if data["review_required"]:
        job = resources.job(c, row["job_id"], scope)
        choices = scheduling.evaluate(c, [job], scope)["candidates"]
        data["earliest_window"] = next(
            (option for option in choices if option["status"] == "pass"), None
        )
    return data


def _previous_check(c, bid):
    value = c.exec_driver_sql(
        """SELECT new_json FROM core_audit_event WHERE object_type='booking'
        AND object_id=? AND action IN ('booking.confirm','booking.reschedule') ORDER BY seq DESC LIMIT 1""",
        (bid,),
    ).scalar()
    return json.loads(value or "{}")


def _problems(c, row, job):
    prior = _previous_check(c, row["id"])
    chosen = prior.get("candidate_id")
    options = [
        w
        for w in scheduling.windows(c, job.asset_id)
        if w["start_at"] == row["start_at"] and (not chosen or chosen == w["id"])
    ]
    if not options:
        return ["Approved window changed."]
    compare = scheduling.evaluate(c, [job], None, options=options, reviewing=True)
    check = compare["candidates"][0]
    failures = [r for r in check["conflicts"] if r not in prior.get("exceptions", [])]
    failures.extend(check["unconfirmed"])
    # A different free delivery is not permission to substitute the original reservation.
    if c.exec_driver_sql(
        """SELECT 1 FROM pm_part_allocation a JOIN pm_part_delivery d ON d.id=a.delivery_id
       WHERE a.job_id=? AND a.released_at IS NULL AND d.received_at IS NULL AND
       (d.expected_date>? OR d.quantity<(SELECT sum(p.quantity) FROM pm_part_allocation p
           WHERE p.delivery_id=d.id AND p.released_at IS NULL))""",
        (job.id, scheduling.local(row["start_at"], job.timezone).date().isoformat()),
    ).first():
        failures.append("Reserved delivery no longer covers this booking.")
    return failures


def review(c, ctx, cause, *, asset_id=None, component_id=None, job_id=None):
    """Append only newly discovered causes. Keep approved dates and allocations intact."""
    rows = (
        c.exec_driver_sql(
            """SELECT b.*,j.asset_id FROM pm_booking b JOIN pm_job j ON j.id=b.job_id
            WHERE j.status='planned' AND (? IS NULL OR j.asset_id=?) AND (? IS NULL OR j.component_id=?)
            AND (? IS NULL OR j.id=?)""",
            (asset_id, asset_id, component_id, component_id, job_id, job_id),
        )
        .mappings()
        .all()
    )
    for row in rows:
        job = resources.job(c, row["job_id"])
        failures = _problems(c, row, job)
        if cause == "allocation released":
            failures.append("Reservation released.")
        before = _snapshot(row)
        reasons = list(
            dict.fromkeys(
                before["review_causes"] + [f"{cause} — {failure}" for failure in failures]
            )
        )
        if reasons == before["review_causes"]:
            continue
        c.exec_driver_sql(
            """UPDATE pm_booking SET review_required=1,review_causes_json=?,version=version+1
             WHERE id=?""",
            (json.dumps(reasons), row["id"]),
        )
        history.record(
            c,
            ctx,
            "booking.review",
            "booking",
            row["id"],
            group=job.asset_group_id,
            before=before,
            after=dict(
                before, review_causes=reasons, review_required=True, version=row["version"] + 1
            ),
            reason=cause,
        )


def _save(
    c,
    row,
    scope,
    ctx,
    candidate,
    *,
    previous=None,
    reason=None,
    exception=None,
    shared=None,
    make_id=uuid4,
):
    from .alerts import booking

    at = now(c)
    start = parse_instant(candidate["start_at"])
    end = start + row.duration_min * scheduling.MINUTE
    if previous:
        bid = previous["id"]
        old_start, old_end = previous["start_at"], previous["end_at"]
        revision = c.exec_driver_sql(
            "SELECT count(*)+1 FROM pm_booking_revision WHERE booking_id=?", (bid,)
        ).scalar()
        c.exec_driver_sql(
            """UPDATE pm_booking SET start_at=?,end_at=?,confirmed_by=?,confirmed_at=?,
            exception_reason=?,review_required=0,review_causes_json=NULL,version=version+1,shared_stop_id=?
            WHERE id=?""",
            (start, end, ctx.uid, at, exception, shared, bid),
        )
    else:
        bid = str(make_id())
        revision = 1
        old_start = old_end = None
        c.exec_driver_sql(
            """INSERT INTO pm_booking(id,job_id,shared_stop_id,start_at,end_at,
            confirmed_by,confirmed_at,exception_reason) VALUES(?,?,?,?,?,?,?,?)""",
            (bid, row.id, shared, start, end, ctx.uid, at, exception),
        )
    c.exec_driver_sql(
        "INSERT INTO pm_booking_revision VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            str(make_id()),
            bid,
            revision,
            old_start,
            old_end,
            start,
            end,
            ctx.uid,
            at,
            reason or exception,
        ),
    )
    booking(c, row.alert_id, ctx, at)
    saved = _find(c, bid, scope)
    history.record(
        c,
        ctx,
        "booking.reschedule" if previous else "booking.confirm",
        "booking",
        bid,
        before=_snapshot(previous) if previous else None,
        after=dict(
            _snapshot(saved),
            candidate_id=candidate["id"],
            recommendation_id=row.latest_id,
            exceptions=candidate["conflicts"],
        ),
        reason=reason or exception,
        group=row.asset_group_id,
    )
    return _details(c, saved, scope)


def _candidate(c, scope, jobs, choice):
    options = [w for w in scheduling.windows(c, jobs[0].asset_id) if w["id"] == choice["id"]]
    if len(options) != 1 or iso(options[0]["start_at"]) != choice["start_at"]:
        raise Problem(409, "PLAN_OUT_OF_DATE")
    candidate = scheduling.evaluate(c, jobs, scope, options=options)["candidates"][0]
    if candidate["end_at"] != choice["end_at"]:
        raise Problem(409, "PLAN_OUT_OF_DATE")
    resources.require_supply(candidate["checks"])
    if candidate["unconfirmed"]:
        raise Problem(409, "PLAN_OUT_OF_DATE", candidate["unconfirmed"][0])
    if any(
        r["status"] == "conflict" and r["name"] in ("duration", "future")
        for r in candidate["checks"]
    ):
        raise Problem(409, "PLAN_OUT_OF_DATE", "Choose a future window that fits the entire job.")
    return candidate


def confirm(c, ctx, scope, jid, body, *, previous=None, make_id=uuid4):
    """Composable booking operation. Caller owns the transaction and version precondition."""
    row = resources.job(c, jid, scope)
    resources.planned(row, current=False)
    if (
        previous is None
        and c.exec_driver_sql("SELECT 1 FROM pm_booking WHERE job_id=?", (jid,)).first()
    ):
        raise Problem(409, "INVALID_TRANSITION", "Use the existing booking to reschedule.")
    saved = c.exec_driver_sql(
        "SELECT candidates_json FROM pm_schedule_evaluation WHERE id=? AND job_id=?",
        (body.evaluation_id, row.id),
    ).scalar()
    if not saved:
        raise Problem(404, "NOT_FOUND")
    evaluation = json.loads(saved)
    if evaluation["recommendation_id"] != row.latest_id:
        raise Problem(409, "RECOMMENDATION_SUPERSEDED")
    choice = next((r for r in evaluation["candidates"] if r["id"] == body.candidate_id), None)
    if not choice:
        raise Problem(404, "NOT_FOUND")
    candidate = _candidate(c, scope, [row], choice)
    exception = body.exception_reason
    if candidate["conflicts"] or exception is not None:
        exception = history.required_reason(exception)
    reason = history.required_reason(body.reason) if previous else None
    resources.reserve(
        c, [row], parse_instant(candidate["start_at"]), ctx, scope=scope, make_id=make_id
    )
    return _save(
        c,
        row,
        scope,
        ctx,
        candidate,
        previous=previous,
        reason=reason,
        exception=exception,
        make_id=make_id,
    )


def reschedule(c, ctx, scope, bid, body, expected_version, *, make_id=uuid4):
    previous = _find(c, bid, scope)
    if previous["version"] != expected_version:
        raise Problem(409, "VERSION_CONFLICT", current_version=previous["version"])
    return confirm(c, ctx, scope, previous["job_id"], body, previous=previous, make_id=make_id)


def _command(request, response, body, *, jid=None, bid=None):
    def check(c, scope):
        if bid:
            _find(c, bid, scope)
        else:
            resources.job(c, jid, scope)

    def apply(c, ctx):
        scope = permissions.require(c, ctx.uid, CONFIRM)
        if bid:
            version = _find(c, bid, scope)["version"]
            planning.match(request, body, version)
            data = reschedule(c, ctx, scope, bid, body, version)
        else:
            planning.match(request, body, resources.job(c, jid, scope).version)
            data = confirm(c, ctx, scope, jid, body)
        return dict(data_origin="synthetic", **data)

    result = transact(
        request, {"input": body.model_dump()}, apply, created=not bid, preflight=check
    )
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.post("/jobs/{jid}/booking", dependencies=EDIT, status_code=201)
@requires(CONFIRM)
def book(jid: str, body: Confirm, request: Request, response: Response) -> BookingView:
    return _command(request, response, body, jid=jid)


@router.post("/bookings/{bid}/reschedule", dependencies=EDIT)
@requires(CONFIRM)
def move(bid: str, body: Move, request: Request, response: Response) -> BookingView:
    return _command(request, response, body, bid=bid)


@router.get("/bookings")
@requires("pm.asset.read")
def bookings(
    request: Request, review_required: bool | None = None, limit: Limit = 50, cursor: Cursor = None
) -> Page[BookingView]:
    def select(c, user, scope):
        rows = (
            c.exec_driver_sql(
                f"""SELECT b.*,j.asset_id FROM pm_booking b
            JOIN pm_job j ON j.id=b.job_id JOIN pm_asset a ON a.id=j.asset_id
            WHERE {resources.SCOPE} AND (? IS NULL OR b.review_required=?)
            ORDER BY b.start_at,b.id""",
                (scope.group_json, review_required, review_required),
            )
            .mappings()
            .all()
        )
        result = planning.page(rows, limit, cursor)
        result["items"] = [_details(c, row, scope) for row in result["items"]]
        return result

    return _read(request, select)


def options(c, scope, aid):
    permissions.require_asset(c, scope, aid)
    groups = defaultdict(list)
    for (jid,) in c.exec_driver_sql(
        """SELECT id FROM pm_job j WHERE asset_id=? AND status='planned'
            AND NOT EXISTS(SELECT 1 FROM pm_booking WHERE job_id=j.id) ORDER BY id""",
        (aid,),
    ):
        row = resources.job(c, jid, scope)
        if (
            row.compatibility_group
            and row.alert_state != "closed"
            and row.latest_id == row.recommendation_id
        ):
            groups[row.compatibility_group].append(row)
    results = []
    for group in groups.values():
        # Offer pairs and the complete set. Commands can also submit a compatible subset.
        subsets = list(combinations(group, 2))
        if len(group) > 2:
            subsets.append(group)
        for jobs in subsets:
            for choice in scheduling.evaluate(c, jobs, scope)["candidates"]:
                if choice["status"] == "pass":
                    results.append(
                        {
                            "asset_id": aid,
                            "job_ids": [j.id for j in jobs],
                            "versions": [j.version for j in jobs],
                            "recommendation_ids": [j.latest_id for j in jobs],
                            "candidate_id": choice["id"],
                            "start_at": choice["start_at"],
                            "end_at": choice["end_at"],
                        }
                    )
    return results


@router.get("/assets/{aid}/shared-stop-options")
@requires("pm.asset.read")
def shared_options(
    aid: str, request: Request, limit: Limit = 50, cursor: Cursor = None
) -> Page[Shared]:
    return _read(
        request,
        lambda c, user, scope: planning.page(
            options(c, scope, aid), limit, cursor, key=commands.digest
        ),
    )


@router.post("/shared-stops", dependencies=CREATE, status_code=201)
@requires(CONFIRM)
def share(body: Shared, request: Request) -> SharedView:
    def check(c, scope):
        permissions.require_asset(c, scope, body.asset_id)
        for jid in body.job_ids:
            resources.job(c, jid, scope)

    def apply(c, ctx):
        scope = permissions.require(c, ctx.uid, CONFIRM)
        jobs = [resources.job(c, jid, scope) for jid in body.job_ids]
        if (
            len(set(body.job_ids)) != len(jobs)
            or {r.asset_id for r in jobs} != {body.asset_id}
            or (not jobs[0].compatibility_group or len({r.compatibility_group for r in jobs}) != 1)
        ):
            planning.invalid("job_ids", "Choose distinct compatible jobs on this asset.")
        if [r.version for r in jobs] != body.versions:
            raise Problem(409, "VERSION_CONFLICT")
        if [r.latest_id for r in jobs] != body.recommendation_ids:
            raise Problem(409, "RECOMMENDATION_SUPERSEDED")
        for row in jobs:
            resources.planned(row)
            if c.exec_driver_sql("SELECT 1 FROM pm_booking WHERE job_id=?", (row.id,)).first():
                raise Problem(409, "INVALID_TRANSITION")
        choice = {
            "id": body.candidate_id,
            "start_at": iso(body.start_at),
            "end_at": iso(body.end_at),
        }
        candidate = _candidate(c, scope, jobs, choice)
        if candidate["status"] != "pass":
            raise Problem(409, "PLAN_OUT_OF_DATE")
        resources.reserve(c, jobs, body.start_at, ctx, scope=scope)
        key = str(uuid4())
        c.exec_driver_sql(
            "INSERT INTO pm_shared_stop VALUES(?,?,?,?)", (key, body.asset_id, ctx.uid, now(c))
        )
        data = [_save(c, row, scope, ctx, candidate, shared=key) for row in jobs]
        history.record(
            c,
            ctx,
            "stop.confirm",
            "shared_stop",
            key,
            group=jobs[0].asset_group_id,
            after=body.model_dump(),
        )
        return {"data_origin": "synthetic", "id": key, "bookings": data}

    return transact(request, body.model_dump(), apply, created=True, preflight=check)
