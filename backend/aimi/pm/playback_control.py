"""Consent, fencing and durable progress. Only the ASGI driver holds actor sessions."""

import hmac
import json
from contextvars import ContextVar
from dataclasses import replace
from uuid import uuid4

from fastapi import Request

from aimi.core import auth, commands, db, history, permissions
from aimi.core.clock import iso, now_ms
from aimi.core.errors import Problem

from . import fixtures, runs

JOURNEYS = {
    "june": ("J1", "LV-07", "L01"),
    "factory": ("J2", "M-01", "M01"),
    "air": ("J3", "A-04", "A04"),
    "marine": ("J4", "N-01", "N03"),
}
MODES = {"quick": (4, 180), "standard": (2, 300), "technical": (1, 900)}
RESTART = "The service restarted. Renew consent and sign in the technician to continue."
DISPATCH = ContextVar("supervised_dispatch", default=None)


def install(app):
    app.state.playback_epoch = str(uuid4())
    app.state.playback_sessions = {}
    app.state.command_guard = _guard


def _actors(c):
    return {
        name: uid
        for name, uid in c.exec_driver_sql(
            """SELECT username,id FROM core_user WHERE username IN ('pm_planner','pm_technician')
            AND status='active' AND must_change_password=0"""
        )
    }


def _roles(c, p):
    accounts = _actors(c)
    for role in ("planner", "technician"):
        name = "pm_" + role
        uid = p[role + "_id"]
        if accounts.get(name) != uid or permissions.roles_for(c, uid) != (name.upper(),):
            raise Problem(403, "PERMISSION_DENIED", "The named synthetic actor is unavailable.")
    permissions.require_run(c, p["planner_id"], runs.groups(c))
    rights = permissions.scopes_for(c, p["planner_id"])
    for permission in (
        "pm.asset.read",
        "pm.history.read",
        "pm.model.read",
        "pm.alert.manage",
        "pm.action.approve",
        "pm.schedule.confirm",
        "pm.cost.adjust",
    ):
        if p["target"]["asset_group_id"] not in rights.get(permission, ()):
            raise Problem(403, "PERMISSION_DENIED", "The planner cannot complete this journey.")
    scope = permissions.require(c, p["technician_id"], "pm.job.execute")
    scope.require_all({p["target"]["asset_group_id"]})
    if "assign" in p["marks"]:
        permissions.require_assignment(c, scope, p["facts"]["job_id"])


def authorize(c, app, p):
    if p["epoch"] != app.state.playback_epoch:
        raise Problem(409, "INVALID_TRANSITION", RESTART)
    _roles(c, p)
    tokens = app.state.playback_sessions.get(p["generation"], {})
    for role in ("planner", "technician"):
        cookie = f"{auth.COOKIE}={tokens.get(role, '')}".encode("ascii")
        request = Request({"type": "http", "method": "GET", "headers": [(b"cookie", cookie)]})
        try:
            actual = auth.authenticate(c, request).user_id
        except Problem as exc:
            raise Problem(
                exc.status,
                exc.code,
                f"The {role} session expired or was revoked. Sign in and renew consent.",
            ) from None
        if actual != p[role + "_id"]:
            raise Problem(403, "PERMISSION_DENIED")


def _opening_blocker(c, feed):
    if feed["batch_to_at"] != fixtures.START or feed["batch_no"] != 0:
        return "The simulator has already advanced. Reset this dataset or switch to a fresh one."
    if feed["state"] != "paused" or runs.owned(c):
        return "The simulator is running or finishing an interval. Pause it and refresh the status."
    if feed["scenario_code"] != "S01" or runs.scenario_configs(c, include_ready=True):
        return "This run has a configured scenario. Reset it before starting supervised playback."
    return None


def _fresh(c, feed):
    return _opening_blocker(c, feed) is None


def durations(p, at):
    elapsed = max(0, at - p["since"])
    return (
        p["elapsed"] + (elapsed if p["state"] == "running" else 0),
        p["held"] + (elapsed if p["state"] == "paused" else 0),
    )


def view(c, request, uid, run_id):
    permissions.require_run(c, uid, runs.groups(c))
    run = runs.current(c, run_id)
    cp, feed = runs.checkpoint(run), runs.feed_row(c)
    manifest = json.loads(run["manifest_json"])
    actors = _actors(c)
    fixture = run["fixture"]
    journey, tag, profile = JOURNEYS.get(fixture, (None, None, None))
    mode = cp.get("replay", {}).get("mode", "standard")
    planner = actors.get("pm_planner")
    tech = actors.get("pm_technician")
    p = cp.get("playback")
    state = "ready"
    message = "Confirm the script and both named actors to begin."
    elapsed = held = 0
    if p:
        mode, state, message = p["mode"], p["state"], p["message"]
        planner, tech = p["planner_id"], p["technician_id"]
        elapsed, held = durations(p, now_ms())
        if state == "running" and p["epoch"] != request.app.state.playback_epoch:
            state, message = "paused", RESTART
    elif not journey:
        state = "unavailable"
        message = "This dataset has no supervised journey. Switch datasets or use Equipment simulation."
    elif blocker := _opening_blocker(c, feed):
        state, message = "unavailable", blocker
    elif planner != uid:
        state, message = "unavailable", "Sign in as pm_planner and complete its password setup."
    elif not tech:
        state, message = "unavailable", "The pm_technician account must be active and have its password set."
    elif "replay" in cp:
        message = "Fresh replay. Confirm the original mode and script with both actors."
    speed, seconds = MODES[mode]
    source = c.exec_driver_sql(
        """SELECT r.method, r.backup_reason FROM pm_model_result r
        JOIN pm_component p ON p.id=r.component_id JOIN pm_asset a ON a.id=p.asset_id
        JOIN demo_profile profile ON profile.type_id=p.component_type_id
        WHERE a.tag=? AND json_extract(profile.config_json,'$.code')=?
        ORDER BY r.assessed_at DESC LIMIT 1""",
        (tag, profile),
    ).first()
    return {
        "run_id": run_id,
        "version": run["version"],
        "fixture": fixture,
        "journey": journey,
        "target": f"{tag} · {profile}" if journey else None,
        "script_digest": run["script_digest"],
        "fixture_digest": manifest.get("digest"),
        "profile_revision": manifest.get("profiles", {}).get(profile, {}).get("revision"),
        "planner_id": planner,
        "technician_id": tech,
        "mode": mode,
        "speed": speed,
        "target_seconds": seconds if fixture == "june" else None,
        "method": source.method if source else None,
        "fallback": source.backup_reason if source else None,
        "replay_requested": "replay" in cp,
        "state": state,
        "message": message,
        "elapsed_ms": elapsed,
        "held_ms": held,
        "clock": iso(feed["batch_to_at"]),
        "processed_seq": cp.get("processed_seq", 0),
        "phase": p["phase"] if p else "Healthy",
        "steps": p["steps"][-48:] if p else [],
        **(p["facts"] if p else {}),
    }


def save(c, cp, *, bump=False):
    c.exec_driver_sql(
        "UPDATE demo_run SET checkpoint_json=?,mode=?,version=version+?",
        (json.dumps(cp, allow_nan=False), cp["playback"]["mode"], int(bump and not runs.owned(c))),
    )


def transition(c, cp, ctx, name, *, expected=None, key=None, bump=False):
    p = cp["playback"]
    run = runs.current(c)
    at = runs.feed_row(c)["batch_to_at"]
    seq = len(p["steps"]) + 1
    event_key = key or commands.digest([run["id"], seq, name])
    details = {
        "phase": p["phase"],
        "checkpoint": seq,
        "expected_version": run["version"] if expected is None else expected,
        "state": p["state"],
        "message": p["message"],
        "mode": p["mode"],
        "technician_id": p["technician_id"],
        "script_digest": p["script_digest"],
        "journey": p["journey"],
        "key": event_key,
    }
    ctx = replace(ctx, initiated_by=p["planner_id"])
    runs.event(c, ctx, "playback." + name, run["id"], details=details, event_key=event_key)
    p["steps"].append(
        {
            "seq": seq,
            "action": name,
            "phase": p["phase"],
            "actor": ctx.uid,
            "synthetic_at": iso(at),
            "real_at": iso(ctx.at),
        }
    )
    save(c, cp, bump=bump)


def _state(p, state, at, message):
    p["elapsed"], p["held"] = durations(p, at)
    p.update(state=state, message=message, since=at)
    p.pop("intent", None)
    if state == "paused" and "booking" not in p["marks"]:
        # Keep every committed allocation but never reuse stale feasibility checks.
        p["marks"].pop("evaluate", None)


def halt(c, cp, ctx, message, *, stop=False):
    p = cp["playback"]
    version = runs.current(c)["version"]
    _state(p, "stopped" if stop else "paused", ctx.at, message)
    cp.pop("next_action_at", None)
    if not stop and runs.feed_row(c)["state"] == "running":
        if runs.owned(c):
            p["hold_reserved"] = True
            cp.setdefault(
                "pending",
                {
                    "action": "pause",
                    "params": {},
                    "uid": p["planner_id"],
                    "correlation_id": ctx.correlation_id,
                },
            )
        else:
            runs.apply_control(c, "pause", {}, ctx)
    transition(
        c,
        cp,
        ctx,
        "stop" if stop else "pause",
        expected=version,
        bump=version == runs.current(c)["version"],
    )


def interrupt(app, generation, message):
    def apply(c):
        row = c.exec_driver_sql("SELECT checkpoint_json FROM demo_run").scalar()
        cp = json.loads(row or "{}")
        p = cp.get("playback", {})
        if p.get("generation") == generation and p["state"] == "running":
            halt(c, cp, actor(c, p), message)

    db.write(app.state.db_path, apply)


def actor(c, p):
    uid = p["planner_id"]
    return history.Actor(uid, permissions.roles_for(c, uid), now_ms(), str(uuid4()), None, uid)


def submit(run_id, request, body, action):
    if body.run_id != run_id:
        raise Problem(409, "VERSION_CONFLICT")
    generation = str(uuid4())
    app = request.app

    def apply(c, uid, ctx):
        run = runs.current(c, run_id)
        cp = runs.checkpoint(run)
        p = cp.get("playback")
        commands.match(request, run["version"])
        if action == "start":
            fixture = run["fixture"]
            journey, tag, profile = JOURNEYS.get(fixture, (None, None, None))
            replay = cp.get("replay")
            if (
                p
                or not _fresh(c, runs.feed_row(c))
                or fixture != body.fixture
                or journey != body.journey
                or body.script_digest != run["script_digest"]
                or fixtures.script_digest(fixture) != body.script_digest
                or journey != "J1"
                and body.mode != "standard"
                or replay
                and (replay["mode"] != body.mode or replay["script_digest"] != body.script_digest)
            ):
                raise Problem(
                    409,
                    "INVALID_TRANSITION",
                    "Confirm the fresh fixture, mode and installed script.",
                )
            manifest = fixtures.load_manifest(c)
            target = next(
                x for x in manifest["components"] if x["tag"] == tag and x["code"] == profile
            )
            p = cp["playback"] = {
                "journey": journey,
                "mode": body.mode,
                "planner_id": body.planner_id,
                "technician_id": body.technician_id,
                "script_digest": body.script_digest,
                "target": {
                    k: target[k]
                    for k in ("asset_group_id", "asset_id", "code", "component_id", "profile_id")
                },
                "driver": next(x["code"] for x in target["signals"] if x["slot"] == "primary"),
                "phase": "Healthy",
                "state": "ready",
                "elapsed": 0,
                "held": 0,
                "since": ctx.at,
                "steps": [],
                "marks": {},
                "facts": {},
                "trace": {},
            }
            cp["selected_component"] = target["component_id"]
        elif not p or p["state"] in ("done", "stopped"):
            raise Problem(409, "INVALID_TRANSITION")
        if uid != p["planner_id"]:
            raise Problem(403, "PERMISSION_DENIED")
        if action in ("start", "resume"):
            if (
                action == "resume"
                and p["state"] != "paused"
                and p["epoch"] == app.state.playback_epoch
            ):
                raise Problem(409, "INVALID_TRANSITION")
            if not body.consent or not body.technician_password:
                raise Problem(422, "VALIDATION_FAILED", "Renew consent and sign in the technician.")
            if runs.owned(c) or cp.get("pending"):
                raise Problem(
                    409, "INVALID_TRANSITION", "Wait for the reserved interval to finish."
                )
            if action == "resume":
                manifest = fixtures.load_manifest(c)
                if (
                    p["script_digest"] != manifest["script_digest"]
                    or p["script_digest"] != fixtures.script_digest(run["fixture"])
                    or p["target"]["profile_id"]
                    != manifest["profiles"][p["target"]["code"]]["profile_id"]
                ):
                    raise Problem(
                        409, "INVALID_TRANSITION", "The authorized fixture or script changed."
                    )
            _roles(c, p)
            p.update(epoch=app.state.playback_epoch, generation=generation)
            _state(p, "running", ctx.at, "Checking both sessions and the recorded evidence.")
            transition(c, cp, ctx, action, bump=True)
        else:
            stop = action == "stop"
            if not stop and p["state"] != "running":
                raise Problem(409, "INVALID_TRANSITION")
            halt(
                c,
                cp,
                ctx,
                "Orchestration stopped." if stop else "Paused by the presenter.",
                stop=stop,
            )
        return view(c, request, uid, run_id)

    def preflight(c, uid):
        if action == "start":
            if body.planner_id != uid:
                raise Problem(403, "PERMISSION_DENIED")
            actors = _actors(c)
            if actors.get("pm_planner") != uid or actors.get("pm_technician") != body.technician_id:
                raise Problem(403, "PERMISSION_DENIED")
        elif action == "resume":
            run = runs.current(c)
            if run["id"] != run_id:
                raise Problem(409, "VERSION_CONFLICT")
            p = runs.checkpoint(run).get("playback")
            if not p or uid != p["planner_id"]:
                raise Problem(403, "PERMISSION_DENIED")
            _roles(c, p)

    fingerprint = body.model_dump(mode="json")
    if body.technician_password:
        # Bind even a changed credential to the replay check. Neither the password
        # nor its standalone hash is written to the idempotency table.
        fingerprint["proof"] = hmac.digest(
            request.cookies[auth.COOKIE].encode(), body.technician_password.encode(), "sha256"
        ).hex()
    result = runs.write(request, body, apply, preflight=preflight, fingerprint=fingerprint)
    if action in ("start", "resume") and not hasattr(request.state, "replay_status"):
        from . import playback_driver

        playback_driver.launch(
            app, run_id, generation, request.cookies[auth.COOKIE], body.technician_password
        )
    return result


def _require_booking(c, p):
    """Recheck the booked window under the same lock as the technician start.

    A reschedule keeps its booking ID. A historical review flag can also outlive
    the temporary gap that caused it, so compare actual current constraints.
    """
    from . import bookings, resources

    scope = permissions.require(c, p["planner_id"], "pm.schedule.confirm")
    booked = bookings._find(c, p["marks"]["booking"]["id"], scope)
    job = resources.job(c, p["facts"]["job_id"], scope)
    if (
        booked["job_id"] != job.id
        or booked["confirmed_by"] != p["planner_id"]
        or booked["exception_reason"]
        or booked["start_at"] != runs.feed_row(c)["batch_to_at"]
        or iso(booked["start_at"]) != p["facts"]["window_start"]
        or iso(booked["end_at"]) != p["facts"]["window_end"]
        or job.status != "planned"
        or job.alert_state != "planned"
    ):
        raise Problem(409, "PLAN_OUT_OF_DATE", "Review the current approved booking before work.")
    problems = bookings._problems(c, booked, job)
    if problems:
        raise Problem(409, "PLAN_OUT_OF_DATE", problems[0])
    _, kits, shifts = resources.coverage(c, [job], booked["start_at"], scope)
    held = resources.active(c, jid=job.id)
    if len(held) != len(kits + shifts) or any(
        not any(need.items() <= row.items() for row in held) for need in kits + shifts
    ):
        raise Problem(409, "PLAN_OUT_OF_DATE", "Recheck the assigned kit and crew reservations.")


def _guard(c, request, uid, key):
    """Fence each dispatch *inside* the ordinary endpoint's write transaction.

    External headers never choose an actor. ContextVar propagates only within this
    ASGI call. The business mutation, checkpoint and receipt share one commit.
    """
    dispatch = DISPATCH.get()
    path = request.url.path.removeprefix("/api/v1/pm")
    row = c.exec_driver_sql(
        "SELECT checkpoint_json FROM demo_run WHERE json_extract(checkpoint_json,'$.playback.state')='running'"
    ).scalar()
    if not row:
        if dispatch:
            raise Problem(409, "VERSION_CONFLICT")
        return None
    cp = json.loads(row)
    p = cp["playback"]
    app = request.app
    if dispatch:
        intent = p.get("intent")
        if (
            not intent
            or intent["key"] != key
            or intent["actor"] != uid
            or intent["path"] != path
            or dispatch.generation != p["generation"]
            or intent["version"] != runs.current(c)["version"]
        ):
            raise Problem(409, "VERSION_CONFLICT")
        authorize(c, app, p)
        if intent["name"] == "begin":
            _require_booking(c, p)
        request.state.initiated_by = p["planner_id"]

        def complete(result):
            # The endpoint may itself have updated the feed checkpoint.
            latest = runs.checkpoint(runs.current(c))
            state = latest["playback"]
            marker = intent["name"]
            receipt = dispatch.project(result)
            if marker:
                state["marks"][marker] = receipt
                state["trace"][marker] = runs.feed_row(c)["batch_to_at"]
                if marker == "decision":
                    state["facts"]["job_id"] = receipt
            state.pop("intent")
            transition(
                c,
                latest,
                history.actor(request),
                marker or "advance",
                expected=intent["expected"],
                key=key,
            )

        return complete
    if path == "/feed/next":
        if runs.feed_row(c)["state"] == "running" and not runs.owned(c):
            try:
                authorize(c, app, p)
            except Problem as error:
                halt(c, cp, actor(c, p), error.title)
        return None
    if (
        path.startswith(("/feed/batches/", "/reports"))
        or path.startswith("/runs/")
        and path.endswith(("/playback", "/commands"))
        or runs.EXECUTE in permissions.scopes_for(c, uid)
    ):
        return None

    def manual(result):
        new = runs.checkpoint(runs.current(c))
        if new.get("playback", {}).get("state") == "running":
            message = "A manual edit invalidated pending actions. Review the current evidence."
            if path.startswith("/jobs/") and "assign" in p["marks"]:
                try:
                    _roles(c, p)
                except Problem:
                    message = (
                        "Technician assignment or authority changed. Check the named technician."
                    )
            halt(c, new, actor(c, p), message)

    return manual
