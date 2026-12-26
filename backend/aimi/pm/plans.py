"""What-if options. Read projections on an isolated snapshot, apply through PM-F06 only."""

import json
from datetime import date
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Request, Response
from pydantic import Field, ValidationError, model_validator

from aimi.core import history, permissions
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, EDIT, Cursor, Limit, _read, requires
from aimi.core.wire import Input, Instant, LocalDate, Output, Page

from . import bookings, finance, planning, resources, scheduling
from .calendar import local
from .catalogue import digest
from .equipment_api import now, routes, transact
from .planning import Amount, Count, Key, Text, Versioned

router = routes("What-if planning")
PLAN = "pm.plan.edit"
STALE = "Re-evaluate this option. Planning inputs or bookings have changed."


class JobMove(Input):
    kind: Literal["job_date"]
    job_id: Key
    candidate_id: Key


class MinimumChange(Input):
    kind: Literal["minimum"]
    from_date: LocalDate
    to_date: LocalDate
    min_available: Amount


class CommitmentChange(Input):
    kind: Literal["commitment"]
    commitment_id: Key | None = None
    asset_id: Key | None = None
    name: Text
    start_at: Instant
    end_at: Instant
    required_assets: Count


class CapacityChange(Input):
    kind: Literal["crew"]
    site_id: Key
    skill_id: Key
    capacity_date: LocalDate
    capacity_min: Amount


Change = Annotated[
    JobMove | MinimumChange | CommitmentChange | CapacityChange, Field(discriminator="kind")
]
ChangeSet = Annotated[list[Change], Field(min_length=1, max_length=100)]


class PlanInput(Input):
    name: Text
    asset_group_id: Key
    from_date: LocalDate
    to_date: LocalDate
    changes: ChangeSet
    assumption_ids: list[Key] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def valid_dates(self):
        first, last = date.fromisoformat(self.from_date), date.fromisoformat(self.to_date)
        if not 0 <= (last - first).days < 366 or first == date.min or last == date.max:
            raise ValueError("Choose a period of one to 366 site-local days")
        return self


class PlanPatch(Versioned):
    name: Text | None = None
    from_date: LocalDate | None = None
    to_date: LocalDate | None = None
    changes: ChangeSet | None = None
    assumption_ids: list[Key] | None = Field(default=None, max_length=100)
    reason: Text | None = None


class PlanApply(Versioned):
    approved_job_ids: list[Key] = Field(min_length=1, max_length=100)
    reason: Text | None = None


class PlanDay(Input):
    date: str
    available: int
    minimum: int | None
    shortfall: int | None
    exposed_shortfall: int | None
    commitments: int
    outages: list[str]
    exposure: list[str]


class WorkChange(Input):
    job_id: str
    booking_id: str
    booking_version: int
    job_code: str
    tag: str
    start_at: str
    end_at: str
    act_by: str | None
    late: bool | None
    status: scheduling.Status
    conflicts: list[str]
    unconfirmed: list[str]


class PlanSide(Input):
    days: list[PlanDay]
    jobs: list[WorkChange]
    shortfall_days: list[str]
    late_jobs: list[str]
    downtime_min: int
    observed_min: int
    cost_minor: int | None
    subtotal_minor: int
    missing: list[str]
    currency: Literal["INR"]
    cost_lines: list[dict]


class Comparison(Input):
    approved: PlanSide
    proposed: PlanSide
    assumptions: list[finance.CostVersion]
    differences: list[Change]


class OptionView(PlanInput, Output):
    id: str
    version: int
    status: Literal["draft", "evaluated", "out_of_date", "applied"]
    evaluated_at: str | None
    applied_at: str | None
    result: Comparison | None


class Choice(Input):
    id: str
    label: str


class JobChoice(Choice):
    start_at: str
    windows: list[Choice]


class PlanningGroup(Choice):
    assets: list[Choice]
    jobs: list[JobChoice]
    sites: list[Choice]
    commitments: list[Choice]
    assumptions: list[Choice]


class OptionPage(Page[OptionView]):
    groups: list[PlanningGroup]
    skills: list[Choice]


def _option(c, key, scope):
    row = c.exec_driver_sql(
        """SELECT * FROM pm_plan_option WHERE id=?
      AND asset_group_id IN (SELECT value FROM json_each(?))""",
        (key, scope.group_json),
    ).first()
    if not row:
        raise Problem(404, "NOT_FOUND")
    return row


def _input(row):
    return PlanInput(
        name=row.name,
        asset_group_id=row.asset_group_id,
        from_date=row.from_date,
        to_date=row.to_date,
        **json.loads(row.changes_json),
    )


def _check_group(c, group, scope):
    if (
        group not in scope.groups
        or not c.exec_driver_sql("SELECT 1 FROM pm_asset_group WHERE id=?", (group,)).first()
    ):
        raise Problem(404, "NOT_FOUND")


def _job_window(c, scope, data, move):
    job = resources.job(c, move.job_id, scope)
    if job.asset_group_id != data.asset_group_id:
        raise Problem(404, "NOT_FOUND")
    resources.planned(job, current=False)
    booking = c.exec_driver_sql("SELECT * FROM pm_booking WHERE job_id=?", (job.id,)).first()
    if not booking:
        planning.invalid("job_id", "Choose an approved booking.")
    window = next(
        (w for w in scheduling.windows(c, job.asset_id) if w["id"] == move.candidate_id), None
    )
    if not window:
        raise Problem(404, "NOT_FOUND")
    first = local(window["start_at"], job.timezone).date().isoformat()
    last = local(window["start_at"] + job.duration_min * 60000 - 1, job.timezone).date().isoformat()
    before = local(booking.start_at, job.timezone).date().isoformat()
    if not (
        data.from_date <= first <= last <= data.to_date and data.from_date <= before <= data.to_date
    ):
        planning.invalid(
            "candidate_id",
            "Include both the approved date and the proposed stop in the option period.",
        )
    if booking.start_at == window["start_at"]:
        planning.invalid("candidate_id", "Choose a date different from the current booking.")
    return job, booking, window


def _validate(c, data, scope):
    group = data.asset_group_id
    _check_group(c, group, scope)
    group_scope = permissions.AccessScope(scope.user_id, PLAN, frozenset({group}))
    versions = finance._versions(c, group_scope)
    assumptions = [v for v in versions if v.id in data.assumption_ids]
    if len(assumptions) != len(data.assumption_ids):
        raise Problem(404, "NOT_FOUND")
    if len({v.equipment_type_id for v in assumptions}) != len(assumptions):
        planning.invalid("assumption_ids", "Choose at most one assumption per equipment type.")
    zones = {
        a.id: (a.site_id, a.timezone)
        for a in c.exec_driver_sql(
            """SELECT a.id,a.site_id,s.timezone
        FROM pm_asset a JOIN pm_site s ON a.site_id=s.id WHERE a.asset_group_id=? AND a.in_scope=1""",
            (group,),
        )
    }
    if not zones:
        planning.invalid("asset_group_id", "Select a group with in-scope equipment.")
    seen = set()
    for item in data.changes:
        if isinstance(item, JobMove):
            job, _, _ = _job_window(c, scope, data, item)
            if job.asset_id not in zones:
                raise Problem(404, "NOT_FOUND")
            keys = [("job", job.id)]
        elif isinstance(item, MinimumChange):
            if not data.from_date <= item.from_date <= item.to_date <= data.to_date:
                planning.invalid("from_date", "Minimum must lie within the comparison period.")
            keys = [
                ("minimum", d)
                for d in range(
                    date.fromisoformat(item.from_date).toordinal(),
                    date.fromisoformat(item.to_date).toordinal() + 1,
                )
            ]
        elif isinstance(item, CapacityChange):
            if (
                item.site_id not in {s for s, _ in zones.values()}
                or not c.exec_driver_sql(
                    "SELECT 1 FROM pm_skill WHERE id=?", (item.skill_id,)
                ).first()
            ):
                raise Problem(404, "NOT_FOUND")
            if not data.from_date <= item.capacity_date <= data.to_date:
                planning.invalid("capacity_date")
            keys = [("crew", item.site_id, item.skill_id, item.capacity_date)]
        else:
            if item.asset_id and item.asset_id not in zones:
                raise Problem(404, "NOT_FOUND")
            if (
                item.commitment_id
                and not c.exec_driver_sql(
                    "SELECT 1 FROM pm_commitment WHERE asset_group_id=? AND id=?",
                    (group, item.commitment_id),
                ).first()
            ):
                raise Problem(404, "NOT_FOUND")
            if item.asset_id and item.required_assets != 1:
                planning.invalid("required_assets")
            affected = (
                {zones[item.asset_id][1]} if item.asset_id else {z for _, z in zones.values()}
            )
            if item.end_at <= item.start_at or any(
                not (
                    data.from_date
                    <= local(item.start_at, z).date().isoformat()
                    <= local(item.end_at - 1, z).date().isoformat()
                    <= data.to_date
                )
                for z in affected
            ):
                planning.invalid(
                    "end_at", "Commitment must be a positive interval within the comparison period."
                )
            keys = [("commitment", item.commitment_id or digest(item.model_dump()))]
        if any(k in seen for k in keys):
            planning.invalid("changes", "Do not change the same input twice in one option.")
        seen.update(keys)
    return group_scope, assumptions


def _choices(c, scope):
    groups = []
    for group in c.exec_driver_sql(
        """SELECT id,name FROM pm_asset_group
        WHERE id IN (SELECT value FROM json_each(?)) ORDER BY name,id""",
        (scope.group_json,),
    ):
        assets = c.exec_driver_sql(
            """SELECT a.id,a.tag,a.site_id,s.name FROM pm_asset a
             JOIN pm_site s ON a.site_id=s.id WHERE a.asset_group_id=? AND a.in_scope ORDER BY a.tag""",
            (group.id,),
        ).all()
        if not assets:
            continue
        jobs = []
        for j in c.exec_driver_sql(
            """SELECT j.id,j.code,a.tag,a.id AS asset_id,b.start_at FROM pm_job j
           JOIN pm_booking b ON b.job_id=j.id JOIN pm_asset a ON a.id=j.asset_id
           WHERE a.asset_group_id=? AND a.in_scope AND j.status='planned' ORDER BY b.start_at,j.code""",
            (group.id,),
        ):
            jobs.append(
                {
                    "id": j.id,
                    "label": f"{j.tag} · {j.code}",
                    "start_at": iso(j.start_at),
                    "windows": [
                        {"id": w["id"], "label": f"{iso(w['start_at'])} ({w['source']})"}
                        for w in scheduling.windows(c, j.asset_id)
                        if w["start_at"] != j.start_at
                    ],
                }
            )
        versions = finance._versions(
            c, permissions.AccessScope(scope.user_id, PLAN, frozenset({group.id}))
        )
        groups.append(
            {
                "id": group.id,
                "label": group.name,
                "jobs": jobs,
                "sites": [
                    {"id": i, "label": n} for i, n in sorted({(a.site_id, a.name) for a in assets})
                ],
                "assets": [{"id": a.id, "label": a.tag} for a in assets],
                "commitments": [
                    {"id": k.id, "label": f"{k.name} · {iso(k.start_at)}"}
                    for k in c.exec_driver_sql(
                        "SELECT id,name,start_at FROM pm_commitment WHERE asset_group_id=? ORDER BY start_at,id",
                        (group.id,),
                    )
                ],
                "assumptions": [
                    {"id": v.id, "label": f"{v.name} · {v.equipment_type_id} · v{v.version_no}"}
                    for v in versions
                ],
            }
        )
    return {
        "groups": groups,
        "skills": [
            {"id": i, "label": n}
            for i, n in c.exec_driver_sql("SELECT id,name FROM pm_skill ORDER BY name,id")
        ]
        if groups
        else [],
    }


def _view(c, row, scope, cache=None):
    from .option_snapshot import capture, fingerprint

    data = _input(row)
    status = "draft"
    if row.applied_at is not None:
        status = "applied"
    elif row.inputs_sha256:
        cache = {} if cache is None else cache
        if row.asset_group_id not in cache:
            cache[row.asset_group_id] = capture(c, row.asset_group_id)
        stamp = fingerprint(cache[row.asset_group_id], data)
        status = "evaluated" if stamp == row.inputs_sha256 else "out_of_date"
    return dict(
        data_origin="synthetic",
        **data.model_dump(),
        id=row.id,
        status=status,
        version=row.version,
        evaluated_at=iso(row.evaluated_at) if row.evaluated_at is not None else None,
        applied_at=iso(row.applied_at) if row.applied_at is not None else None,
        result=json.loads(row.result_json) if row.result_json else None,
    )


@router.get("/plan-options")
@requires("pm.asset.read")
def list_options(
    request: Request, asset_group_id: str | None = None, limit: Limit = 50, cursor: Cursor = None
) -> OptionPage:
    def read(c, user, scope):
        if asset_group_id:
            _check_group(c, asset_group_id, scope)
        rows = c.exec_driver_sql(
            """SELECT * FROM pm_plan_option
          WHERE asset_group_id IN (SELECT value FROM json_each(?)) AND (? IS NULL OR asset_group_id=?)
          ORDER BY rowid DESC""",
            (scope.group_json, asset_group_id, asset_group_id),
        ).all()
        page = planning.page(rows, limit, cursor, key=lambda r: r.id)
        cache = {}
        page["items"] = [_view(c, r, scope, cache) for r in page["items"]]
        return dict(**page, **_choices(c, scope))

    return _read(request, read)


def _etag(response, result):
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.get("/plan-options/{id}")
@requires("pm.asset.read")
def get_option(id: str, request: Request, response: Response) -> OptionView:
    return _etag(
        response, _read(request, lambda c, user, scope: _view(c, _option(c, id, scope), scope))
    )


def _values(data):
    return (
        data.name,
        data.from_date,
        data.to_date,
        json.dumps(data.model_dump(include={"changes", "assumption_ids"})),
    )


def _apply(c, ctx, scope, row, body):
    from .option_snapshot import capture, fingerprint

    data = _input(row)
    if not row.inputs_sha256 or row.inputs_sha256 != fingerprint(
        capture(c, row.asset_group_id), data
    ):
        raise Problem(409, "PLAN_OUT_OF_DATE", STALE)
    reason = history.required_reason(body.reason)
    moves = [m for m in data.changes if isinstance(m, JobMove)]
    if sorted(body.approved_job_ids) != sorted(m.job_id for m in moves):
        planning.invalid("approved_job_ids", "Confirm every changed booking and no other work.")
    _validate(c, data, scope)
    for move in moves:
        job, booking, _ = _job_window(c, scope, data, move)
        evaluation = scheduling.save(c, job, ctx, scope)
        selected = next((v for v in evaluation["candidates"] if v["id"] == move.candidate_id), None)
        if not selected or selected["status"] != "pass":
            raise Problem(
                409,
                "PLAN_CONFLICT",
                "An approved constraint prevents this move. No job dates changed.",
            )
        command = bookings.Move(
            evaluation_id=evaluation["id"], candidate_id=move.candidate_id, reason=reason
        )
        bookings.reschedule(c, ctx, scope, booking.id, command, booking.version)
    c.exec_driver_sql(
        "UPDATE pm_plan_option SET applied_at=?, applied_by=?, version=version+1 WHERE id=?",
        (now(c), ctx.uid, row.id),
    )


def _command(action, key, body, request, response):
    from .option_snapshot import capture, compare, fingerprint

    def prepare(c, user, scope):
        # Keep calculation outside the write lock. A repeated successful command has
        # an old If-Match and must reach the replay ledger before version checking.
        row = _option(c, key, scope)
        if row.applied_at is not None or request.headers.get("If-Match") != f'"{row.version}"':
            return None
        data = _input(row)
        group_scope, assumptions = _validate(c, data, scope)
        snapshot = capture(c, row.asset_group_id)
        result = compare(c, snapshot, data, group_scope, assumptions)
        return fingerprint(snapshot, data), result.model_dump_json()

    prepared = _read(request, prepare) if action == "evaluate" else None

    def check(c, scope):
        if key is None:
            _check_group(c, body.asset_group_id, scope)
        else:
            _option(c, key, scope)

    def run(c, ctx):
        scope = permissions.require(c, ctx.uid, scheduling.CONFIRM if action == "apply" else PLAN)
        option_id = key or str(uuid4())
        previous = None
        if key is not None:
            row = _option(c, key, scope)
            planning.match(request, body, row.version)
            if row.applied_at is not None:
                raise Problem(409, "INVALID_TRANSITION", "This option is already applied.")
            previous = dict(
                **_input(row).model_dump(), version=row.version, inputs_sha256=row.inputs_sha256
            )
        if action == "create":
            _validate(c, body, scope)
            c.exec_driver_sql(
                """INSERT INTO pm_plan_option
               (id,asset_group_id,name,from_date,to_date,changes_json,created_by) VALUES(?,?,?,?,?,?,?)""",
                (option_id, body.asset_group_id, *_values(body), ctx.uid),
            )
        elif action == "edit":
            changes = body.model_dump(exclude_unset=True, exclude={"reason", "expected_version"})
            try:
                data = PlanInput.model_validate(_input(row).model_dump() | changes)
            except ValidationError:
                planning.invalid("changes", "Check required inputs and the option dates.")
            _validate(c, data, scope)
            c.exec_driver_sql(
                """UPDATE pm_plan_option SET name=?,from_date=?,to_date=?,changes_json=?,
             result_json=NULL,inputs_sha256=NULL,evaluated_at=NULL,version=version+1 WHERE id=?""",
                (*_values(data), key),
            )
        elif action == "evaluate":
            data = _input(row)
            snapshot = capture(c, row.asset_group_id)
            if prepared is None or prepared[0] != fingerprint(snapshot, data):
                raise Problem(409, "PLAN_OUT_OF_DATE", STALE)
            c.exec_driver_sql(
                """UPDATE pm_plan_option SET result_json=?,inputs_sha256=?,evaluated_at=?,
                version=version+1 WHERE id=?""",
                (prepared[1], prepared[0], now(c), key),
            )
        else:
            _apply(c, ctx, scope, row, body)
        updated = _option(c, option_id, scope)
        history.record(
            c,
            ctx,
            "plan." + action,
            "plan_option",
            option_id,
            group=updated.asset_group_id,
            before=previous,
            after=dict(
                **_input(updated).model_dump(),
                version=updated.version,
                inputs_sha256=updated.inputs_sha256,
            ),
            reason=getattr(body, "reason", None),
        )
        return _view(c, updated, scope)

    result = transact(
        request, {"input": body.model_dump()}, run, created=key is None, preflight=check
    )
    return _etag(response, result)


@router.post("/plan-options", dependencies=CREATE, status_code=201)
@requires(PLAN)
def create_option(body: PlanInput, request: Request, response: Response) -> OptionView:
    return _command("create", None, body, request, response)


@router.patch("/plan-options/{id}", dependencies=EDIT)
@requires(PLAN)
def edit_option(id: str, body: PlanPatch, request: Request, response: Response) -> OptionView:
    return _command("edit", id, body, request, response)


@router.post("/plan-options/{id}/evaluate", dependencies=EDIT)
@requires(PLAN)
def evaluate_option(id: str, body: Versioned, request: Request, response: Response) -> OptionView:
    return _command("evaluate", id, body, request, response)


@router.post("/plan-options/{id}/apply", dependencies=EDIT)
@requires(scheduling.CONFIRM)
def apply_option(id: str, body: PlanApply, request: Request, response: Response) -> OptionView:
    return _command("apply", id, body, request, response)
