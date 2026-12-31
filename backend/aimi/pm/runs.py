"""Authorized run, scenario and control state. One version fences a whole feed interval."""

import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Query, Request, Response
from pydantic import Field, field_validator

from aimi.core import auth, commands, db, history, permissions
from aimi.core.clock import iso, now_ms
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, EDIT, Protected, requires
from aimi.core.wire import Input, Instant, Output, Page, RunCommand

from . import demo_mode, playback_repair, quick_assessment
from .demo_mode import DemoMode
from .quick_assessment import Domain, QuickAssessmentView

router = APIRouter(route_class=Protected, tags=["Simulation"])
HOUR = 3600000
CONTROL = "pm.feed.control"
EXECUTE = "pm.feed.run"
RESET = "pm.feed.reset"
READ = "pm.asset.read"
STATES = {
    "start": {"ready": "running", "paused": "running", "running": "running"},
    "resume": {"paused": "running", "running": "running"},
    "pause": {"running": "paused", "paused": "paused"},
    "stop": {"ready": "stopped", "running": "stopped", "paused": "stopped", "stopped": "stopped"},
}


class FeedView(Output):
    state: Literal["running", "paused"]
    run_id: str
    version: int
    clock: Instant | None = None
    speed: int | None = None
    pause_points: bool | None = None
    last_contact: Instant | None = None
    last_update_at: Instant | None = None
    fixture: str | None = None
    can_control: bool = False
    can_reset: bool = False
    fixtures: list[str] | None = None
    pending: str | None = None
    committed_seq: int | None = None
    processed_seq: int | None = None
    demo_mode: DemoMode | None = None
    demo_mode_version: int | None = None
    loaded_dataset: Domain | None = None
    quick_assessment: QuickAssessmentView | None = None


class StartRun(Input):
    fixture: str
    seed: int = Field(ge=0, le=2**63 - 1)
    profile_ids: list[str] = Field(min_length=1, max_length=20)
    script_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class ScenarioInput(RunCommand):
    component_id: str
    profile_id: str
    code: str = Field(pattern=r"^S(0[1-9]|1[0-4])$")
    variant: Literal["default", "directional"] = "default"
    days: Literal[7, 14, 30, 60, 90]
    severity: float = Field(ge=0.25, le=2)
    channels: list[str] = Field(min_length=1, max_length=32)
    start_at: Instant


class ScenarioAction(RunCommand):
    action: Literal["start", "pause", "resume", "stop"]


class ScenarioView(Output):
    id: str
    component_id: str
    state: str
    version: int
    effective_at: Instant | None = None


class RunView(Output):
    id: str
    version: int
    state: str
    clock: Instant
    committed_seq: int
    processed_seq: int
    scenarios: list[ScenarioView]


class TimelineEvent(Output):
    seq: int
    kind: str
    actor_id: str
    object_id: str
    synthetic_at: Instant
    real_at: Instant


class Speed(RunCommand):
    speed: Literal[1, 2, 4]

    @field_validator("speed", mode="before")
    @classmethod
    def integer_speed(cls, value):
        if type(value) is not int:
            raise ValueError("Speed must be an integer.")
        return value


class PausePoints(RunCommand):
    enabled: bool


class SelectDemoMode(RunCommand):
    mode: DemoMode


def current(c, run_id=None):
    row = c.exec_driver_sql("SELECT * FROM demo_run WHERE singleton=1").mappings().first()
    if not row or run_id is not None and row["id"] != run_id:
        raise Problem(404, "NOT_FOUND")
    return row


def feed_row(c):
    row = c.exec_driver_sql("SELECT * FROM core_feed WHERE id=1").mappings().first()
    if not row:
        raise Problem(409, "INVALID_TRANSITION", "The historical run has no feed.")
    return row


def groups(c):
    return set(
        c.exec_driver_sql("SELECT DISTINCT asset_group_id FROM pm_asset WHERE in_scope=1").scalars()
    )


def checkpoint(run):
    return json.loads(run["checkpoint_json"])


def fixture_options(c, rights):
    from .fixtures import FIXTURES, fixture_groups

    if RESET in rights:
        return list(FIXTURES)
    codes = set(
        c.exec_driver_sql(
            "SELECT code FROM pm_asset_group WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(rights.get(CONTROL, [])),),
        ).scalars()
    )
    return [f for f in FIXTURES if codes.issuperset(fixture_groups(f))]


def view(c, uid, admin=False):
    rights = permissions.scopes_for(c, uid)
    if admin and RESET not in rights or READ not in rights and RESET not in rights:
        raise Problem(403, "PERMISSION_DENIED")
    run = current(c)
    feed = feed_row(c)
    affected = groups(c)
    full = bool(affected and set(rights.get(CONTROL, [])) >= affected)
    allowed = full or RESET in rights
    result = {
        "run_id": run["id"],
        "state": feed["state"],
        "version": run["version"],
        "can_reset": allowed,
    }
    if allowed:
        result["fixtures"] = fixture_options(c, rights)
    if admin or READ not in rights:
        return result
    if not affected.intersection(rights[READ]):
        raise Problem(403, "PERMISSION_DENIED")
    cp = checkpoint(run)
    mode, mode_version = demo_mode.selected(c)
    result.update(
        clock=iso(feed["batch_to_at"]),
        can_control=full,
        speed=feed["speed"],
        pause_points=bool(feed["pause_points_on"]),
        fixture=run["fixture"],
        committed_seq=feed["batch_no"],
        processed_seq=cp.get("processed_seq", feed["batch_no"]),
        last_update_at=iso(cp["updated_at"]) if cp.get("updated_at") else None,
        last_contact=iso(feed["last_contact_real_at"]) if feed["last_contact_real_at"] else None,
        pending=cp.get("pending", {}).get("action") if full else None,
        demo_mode=mode,
        demo_mode_version=mode_version,
        loaded_dataset=cp.get("loaded_dataset") if full else None,
    )
    if (demo := cp.get("quick_assessment")) and demo["group_id"] in rights[READ]:
        result["quick_assessment"] = quick_assessment.view(c, demo, feed["state"], rights[READ])
    return result


def notice(c, topic, object_id, affected=None):
    at = now_ms()
    for group in groups(c) if affected is None else affected:
        c.exec_driver_sql(
            "INSERT INTO core_change_event(occurred_at,topic,object_id,asset_group_id) VALUES(?,?,?,?)",
            (at, topic, object_id, group),
        )


def event(c, ctx, kind, object_id, *, affected=None, details=None, at=None, event_key=None):
    run = current(c)
    affected = sorted(groups(c) if affected is None else affected)
    seq = c.exec_driver_sql(
        "SELECT coalesce(max(seq),0)+1 FROM demo_event WHERE run_id=?", (run["id"],)
    ).scalar()
    public = {"object_id": object_id, "groups": affected, **(details or {})}
    c.exec_driver_sql(
        """INSERT INTO demo_event(run_id,seq,event_key,kind,actor_id,presenter_id,synthetic_at,real_at,details_json)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            run["id"],
            seq,
            event_key or str(uuid4()),
            kind,
            ctx.uid,
            ctx.initiated_by,
            feed_row(c)["batch_to_at"] if at is None else at,
            ctx.at,
            json.dumps(public),
        ),
    )
    history.record(
        c,
        ctx,
        kind,
        "scenario" if kind.startswith("scenario.") else "feed",
        object_id,
        after=public,
        notify=False,
        group=affected[0] if len(affected) == 1 else None,
    )
    notice(c, "feed", run["id"], affected)
    return seq


def read(request, operation):
    with db.connect(request.app.state.db_path) as c:
        c.exec_driver_sql("BEGIN")
        user = auth.authenticate(c, request, allow_change=False)
        return operation(c, user.user_id)


def write(
    request,
    body,
    operation,
    *,
    permission=CONTROL,
    created=False,
    versioned=True,
    permanent=None,
    preflight=None,
    fingerprint=None,
):
    def txn(c):
        uid = auth.authenticate(c, request, allow_change=False).user_id
        scope = permissions.require(c, uid, permission)
        if versioned:
            scope.require_all(groups(c))
        elif isinstance(body, StartRun):
            from .fixtures import fixture_groups

            targets = fixture_groups(body.fixture)
            codes = {
                code
                for code, group in c.exec_driver_sql("SELECT code,id FROM pm_asset_group")
                if group in scope.groups
            }
            if not codes.issuperset(targets):
                raise Problem(403, "PERMISSION_DENIED")

        if preflight:
            preflight(c, uid)

        def apply():
            return operation(c, uid, history.actor(request))

        return commands.execute(
            c,
            request,
            uid,
            body.model_dump(mode="json") if fingerprint is None else fingerprint,
            apply,
            status=201 if created else 200,
            run_id=body.run_id if versioned else None,
            expected_version=body.expected_version if versioned else None,
            permanent_lookup=(lambda conn, fp: permanent(conn, uid, fp)) if permanent else None,
        )

    return db.write(request.app.state.db_path, txn)


def run_view(c, uid, run_id):
    access = permissions.require(c, uid, CONTROL)
    affected = groups(c)
    if not affected.intersection(access.groups):
        raise Problem(404, "NOT_FOUND")
    run = current(c, run_id)
    feed = feed_row(c)
    items = (
        c.exec_driver_sql(
            """SELECT s.id,s.component_id,s.state,s.version FROM demo_scenario s
       JOIN pm_component p ON p.id=s.component_id JOIN pm_asset a ON a.id=p.asset_id
       WHERE s.run_id=? AND a.asset_group_id IN (SELECT value FROM json_each(?)) ORDER BY s.id""",
            (run_id, access.group_json),
        )
        .mappings()
        .all()
    )
    return {
        "id": run_id,
        "version": run["version"],
        "state": run["state"],
        "clock": iso(feed["batch_to_at"]),
        "committed_seq": feed["batch_no"],
        "processed_seq": checkpoint(run).get("processed_seq", feed["batch_no"]),
        "scenarios": [dict(r) for r in items],
    }


@router.post("/runs", status_code=201, dependencies=CREATE)
@requires(CONTROL)
def create_run(request: Request, body: StartRun) -> RunView:
    from .fixtures import seed

    def create(c, uid, ctx):
        if c.exec_driver_sql(
            "SELECT 1 FROM demo_run UNION ALL SELECT 1 FROM core_feed UNION ALL SELECT 1 FROM pm_asset"
        ).first():
            raise Problem(409, "INVALID_TRANSITION")
        run_id = str(uuid4())
        manifest = seed(c, body.fixture, run_id, body.seed)
        ids = sorted({p["profile_id"] for p in manifest["profiles"].values()})
        if sorted(body.profile_ids) != ids or body.script_digest != current(c)["script_digest"]:
            raise Problem(422, "VALIDATION_FAILED")
        permissions.require_run(c, uid, groups(c))
        event(c, ctx, "run.create", run_id)
        return run_view(c, uid, run_id)

    return write(request, body, create, versioned=False, created=True)


@router.get("/runs/{id}")
@requires(CONTROL)
def get_run(id: str, request: Request, response: Response) -> RunView:
    result = read(request, lambda c, uid: run_view(c, uid, id))
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.get("/runs/{id}/events")
@requires(CONTROL)
def events(
    id: str,
    request: Request,
    after_seq: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[TimelineEvent]:
    def select(c, uid):
        scope = (
            permissions.require(c, uid, CONTROL).groups
            & permissions.require(c, uid, "pm.history.read").groups
        )
        if not scope or not groups(c).intersection(scope):
            raise Problem(404, "NOT_FOUND")
        current(c, id)
        clause = """ FROM demo_event e WHERE e.run_id=? AND json_type(e.details_json,'$.groups')='array'
           AND json_array_length(e.details_json,'$.groups')>0
           AND NOT EXISTS(SELECT 1 FROM json_each(e.details_json,'$.groups')
             WHERE value NOT IN (SELECT value FROM json_each(?)))"""
        args = (id, json.dumps(sorted(scope)))
        total = c.exec_driver_sql("SELECT count(*)" + clause, args).scalar()
        rows = c.exec_driver_sql(
            "SELECT *" + clause + " AND seq>? ORDER BY seq LIMIT ?", (*args, after_seq, limit + 1)
        ).all()
        return {
            "total": total,
            "next_cursor": str(rows[limit - 1].seq) if len(rows) > limit else None,
            "items": [
                {
                    "seq": r.seq,
                    "kind": r.kind,
                    "actor_id": r.actor_id,
                    "object_id": json.loads(r.details_json)["object_id"],
                    "synthetic_at": iso(r.synthetic_at),
                    "real_at": iso(r.real_at),
                }
                for r in rows[:limit]
            ],
        }

    return read(request, select)


def scenario_configs(c, *, include_ready=False):
    return [
        dict(
            id=r.id,
            component_id=r.component_id,
            profile_id=r.profile_id,
            code=r.code,
            variant=r.variant,
            channels=json.loads(r.channels_json),
            days=r.days,
            severity=r.severity,
            start_at=r.start_at,
            state=r.state,
            **({"stop_at": r.stop_at} if r.stop_at is not None else {}),
        )
        for r in c.exec_driver_sql(
            """SELECT s.*,
         (SELECT json_extract(details_json,'$.variant') FROM demo_event WHERE kind='scenario.create'
            AND json_extract(details_json,'$.object_id')=s.id) variant,
         (SELECT synthetic_at FROM demo_event WHERE kind='scenario.stop'
            AND json_extract(details_json,'$.object_id')=s.id) stop_at
         FROM demo_scenario s WHERE ? OR state<>'ready' ORDER BY start_at,s.id""",
            (include_ready,),
        )
    ]


def owned(c):
    return c.exec_driver_sql("SELECT end_at FROM demo_batch WHERE state<>'committed'").scalar()


@router.post("/runs/{id}/scenarios", status_code=201, dependencies=CREATE)
@requires(CONTROL)
def new_scenario(id: str, request: Request, body: ScenarioInput) -> ScenarioView:
    from aimi.feed.simulation import validate_scenario, writer_keys

    from .fixtures import load_manifest

    def create(c, uid, ctx):
        current(c, id)
        if id != body.run_id or owned(c):
            raise Problem(409, "VERSION_CONFLICT")
        component = c.exec_driver_sql(
            """SELECT a.asset_group_id FROM pm_component p JOIN pm_asset a
          ON p.asset_id=a.id WHERE p.id=? AND a.in_scope=1""",
            (body.component_id,),
        ).scalar()
        if not component:
            raise Problem(404, "NOT_FOUND")
        start = body.start_at
        feed = feed_row(c)
        clock = feed["batch_to_at"]
        # Historical seeding ends immediately before the first 06:00 sample.
        # Domain rehearsals may install their first writer at this untouched edge.
        initial = (
            feed["batch_no"] == 0
            and feed["state"] == "paused"
            and current(c)["fixture"] in ("factory", "air", "marine", "land-extra")
        )
        if (
            start < clock
            or (start == clock and not initial)
            or (start - clock) % HOUR
            or len(set(body.channels)) != len(body.channels)
        ):
            raise Problem(422, "VALIDATION_FAILED")
        try:
            manifest = load_manifest(c)
            config = validate_scenario(
                manifest, {**body.model_dump(), "start_at": body.start_at, "state": "ready"}
            )
            writers = writer_keys(manifest, config)
        except KeyError, ValueError:
            raise Problem(
                422, "VALIDATION_FAILED", "Check profile, variant and available channels."
            ) from None
        channels = config["channels"]
        overlap = any(
            writers.intersection(writer_keys(manifest, s))
            for s in scenario_configs(c, include_ready=True)
            if s["state"] in ("ready", "running", "paused")
        )
        if overlap:
            raise Problem(
                409, "INVALID_TRANSITION", "One of these channels already has an active scenario."
            )
        sid = str(uuid4())
        c.exec_driver_sql(
            """INSERT INTO demo_scenario
          (id,run_id,component_id,profile_id,code,days,severity,channels_json,start_at,state)
          VALUES(?,?,?,?,?,?,?,?,?,'ready')""",
            (
                sid,
                id,
                body.component_id,
                body.profile_id,
                body.code,
                body.days,
                body.severity,
                json.dumps(channels),
                start,
            ),
        )
        c.exec_driver_sql("UPDATE demo_run SET version=version+1")
        event(
            c,
            ctx,
            "scenario.create",
            sid,
            affected=[component],
            details={
                "variant": config["variant"],
                "channels": channels,
                "profile_id": body.profile_id,
                "component_id": body.component_id,
            },
        )
        return {"id": sid, "state": "ready", "component_id": body.component_id, "version": 1}

    return write(request, body, create, created=True)


def apply_control(c, action, params, ctx):
    if action == "refresh-playback":
        quick_assessment.clear_playback(c, ctx)
        return
    feed = feed_row(c)
    run = current(c)
    target = run["id"]
    label = "feed."
    if params.get("scenario_id"):
        target = params["scenario_id"]
        label = "scenario."
        scenario = c.exec_driver_sql("SELECT * FROM demo_scenario WHERE id=?", (target,)).one()
        state = STATES[action].get(scenario.state)
        if not state:
            raise Problem(409, "INVALID_TRANSITION")
        if state != scenario.state:
            c.exec_driver_sql(
                "UPDATE demo_scenario SET state=?,version=version+1 WHERE id=?", (state, target)
            )
            if state == "running":
                cp = checkpoint(run)
                cp["selected_component"] = scenario.component_id
                c.exec_driver_sql("UPDATE demo_run SET checkpoint_json=?", (json.dumps(cp),))
        else:
            return
    if action in ("start", "pause", "resume"):
        next_state = STATES[action].get(run["state"])
        if not next_state:
            raise Problem(409, "INVALID_TRANSITION")
        if next_state == run["state"] and label == "feed.":
            return
        c.exec_driver_sql("UPDATE demo_run SET state=?", (next_state,))
        c.exec_driver_sql(
            "UPDATE core_feed SET state=?,last_contact_real_at=?",
            (next_state, ctx.at if next_state == "running" else feed["last_contact_real_at"]),
        )
    elif action == "speed":
        c.exec_driver_sql("UPDATE core_feed SET speed=?", (params["speed"],))
    elif action == "pause-points":
        c.exec_driver_sql("UPDATE core_feed SET pause_points_on=?", (int(params["enabled"]),))
    c.exec_driver_sql("UPDATE demo_run SET version=version+1")
    c.exec_driver_sql("UPDATE core_feed SET version=version+1")
    event(c, ctx, label + action, target, details=params)


def control(c, request, body, ctx, action, sid=None):
    run = current(c)
    params = {}
    boundary = owned(c)
    if sid:
        row = c.exec_driver_sql(
            "SELECT * FROM demo_scenario WHERE id=? AND run_id=?", (sid, run["id"])
        ).first()
        if not row:
            raise Problem(404, "NOT_FOUND")
        commands.match(request, row.version)
        params["scenario_id"] = sid
        if not STATES[action].get(row.state):
            raise Problem(409, "INVALID_TRANSITION")
    else:
        commands.match(request, run["version"])
        if action == "speed":
            params["speed"] = body.speed
        if action == "pause-points":
            params["enabled"] = body.enabled
    if run["state"] in {"done", "stopped"}:
        raise Problem(409, "INVALID_TRANSITION")
    if boundary:
        cp = checkpoint(run)
        pending = cp.get("pending")
        if pending and (pending["action"] != action or pending["params"] != params):
            raise Problem(409, "INVALID_TRANSITION", "A control is waiting for this interval.")
        if not pending:
            cp["pending"] = {
                "action": action,
                "params": params,
                "uid": ctx.uid,
                "correlation_id": ctx.correlation_id,
            }
            c.exec_driver_sql("UPDATE demo_run SET checkpoint_json=?", (json.dumps(cp),))
            event(c, ctx, "feed.queued", sid or run["id"], details={"action": action})
    else:
        apply_control(c, action, params, ctx)
    if sid:
        result = (
            c.exec_driver_sql(
                "SELECT id,component_id,state,version FROM demo_scenario WHERE id=?", (sid,)
            )
            .mappings()
            .one()
        )
        return {**result, "effective_at": iso(boundary or feed_row(c)["batch_to_at"])}
    return view(c, ctx.uid)


@router.post("/scenarios/{id}/commands", dependencies=EDIT)
@requires(CONTROL)
def scenario_command(id: str, request: Request, body: ScenarioAction) -> ScenarioView:
    return write(request, body, lambda c, uid, ctx: control(c, request, body, ctx, body.action, id))


@router.get("/feed", response_model_exclude_none=True)
def get_feed(request: Request, response: Response, admin: bool = False) -> FeedView:
    result = read(request, lambda c, uid: view(c, uid, admin))
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.get("/feed/alert-completion")
@requires(READ)
def alert_completion(request: Request) -> playback_repair.AlertCompletionView:
    return read(
        request,
        lambda c, uid: playback_repair.completion_view(c, permissions.require(c, uid, READ).groups),
    )


@router.post("/feed/start", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def start(request: Request, body: RunCommand) -> FeedView:
    return write(request, body, lambda c, uid, ctx: control(c, request, body, ctx, "start"))


@router.post("/feed/quick-assessment", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def start_quick_assessment(request: Request, body: quick_assessment.QuickStart) -> FeedView:
    return write(request, body, lambda c, uid, ctx: quick_assessment.start(c, uid, ctx, body.domain))


@router.put("/feed/dataset", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def load_dataset(request: Request, body: quick_assessment.LoadDataset) -> FeedView:
    return write(request, body, lambda c, uid, ctx: quick_assessment.load_dataset(c, uid, ctx, body.domain))


@router.post("/feed/quick-assessment/repair", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def quick_repair(request: Request, body: playback_repair.RepairCommand) -> FeedView:
    return write(
        request, body, lambda c, uid, ctx: playback_repair.command(c, uid, ctx, body.action, body.job_id)
    )


@router.post("/feed/playback/refresh", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def refresh_playback(request: Request, body: RunCommand) -> FeedView:
    def refresh(c, uid, ctx):
        cp = checkpoint(current(c))
        if not (cp.get("loaded_dataset") or cp.get("quick_assessment")):
            return view(c, uid)
        return control(c, request, body, ctx, "refresh-playback")

    return write(request, body, refresh)


@router.post("/feed/pause", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def pause(request: Request, body: RunCommand) -> FeedView:
    return write(request, body, lambda c, uid, ctx: control(c, request, body, ctx, "pause"))


@router.put("/feed/speed", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def speed(request: Request, body: Speed) -> FeedView:
    return write(request, body, lambda c, uid, ctx: control(c, request, body, ctx, "speed"))


@router.put("/feed/pause-points", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def points(request: Request, body: PausePoints) -> FeedView:
    return write(request, body, lambda c, uid, ctx: control(c, request, body, ctx, "pause-points"))


@router.put("/feed/demo-mode", dependencies=EDIT, response_model_exclude_none=True)
@requires(CONTROL)
def change_demo_mode(request: Request, body: SelectDemoMode) -> FeedView:
    from .pipeline import enqueue_asset

    def apply(c, uid, ctx):
        run = current(c, body.run_id)
        cp = checkpoint(run)
        if (
            feed_row(c)["state"] != "paused"
            or owned(c)
            or cp.get("pending")
            or cp.get("playback", {}).get("state") == "running"
        ):
            raise Problem(
                409, "INVALID_TRANSITION", "Pause the simulation before switching demo mode."
            )
        if json.loads(run["manifest_json"]).get("data_origin") != "synthetic":
            raise Problem(
                409, "INVALID_TRANSITION", "Demo mode requires a synthetic simulation run."
            )
        previous, _ = demo_mode.selected(c)
        if previous != body.mode:
            assessment = cp.get("quick_assessment")
            if assessment and (not assessment.get("finished_at") or playback_repair.in_progress(c, assessment)):
                raise Problem(409, "INVALID_TRANSITION", "Finish the quick assessment before changing modes.")
            value = json.dumps({"mode": body.mode})
            c.exec_driver_sql(
                """INSERT INTO core_setting(key,value_json,updated_at,updated_by)
                VALUES ('demo_inference',?,?,?) ON CONFLICT(key) DO UPDATE SET
                value_json=excluded.value_json,updated_at=excluded.updated_at,
                updated_by=excluded.updated_by,version=core_setting.version+1""",
                (value, ctx.at, ctx.uid),
            )
            c.exec_driver_sql("UPDATE demo_run SET version=version+1")
            c.exec_driver_sql("UPDATE core_feed SET version=version+1")
            event(
                c,
                ctx,
                "feed.demo_mode",
                run["id"],
                details={"mode": body.mode, "previous": previous},
            )
            for asset in c.exec_driver_sql(
                "SELECT id,asset_group_id FROM pm_asset WHERE in_scope=1"
            ).all():
                history.record(
                    c,
                    ctx,
                    "assessment.mode_changed",
                    "asset",
                    asset.id,
                    before={"mode": previous},
                    after={"mode": body.mode},
                    group=asset.asset_group_id,
                    notify=False,
                )
                enqueue_asset(c, asset.id)
        return view(c, uid)

    return write(request, body, apply)
