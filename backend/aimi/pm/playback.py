"""Supervised synthetic playback. No browser-supplied action or impersonation capability."""

from typing import Literal

from fastapi import Request, Response
from pydantic import Field

from aimi.core import commands, history, permissions
from aimi.core.errors import Problem
from aimi.core.identity import EDIT, requires
from aimi.core.wire import Instant, Output, RunCommand

from . import equipment_api, reset, runs

router = equipment_api.routes("Supervised playback")
Mode = Literal["quick", "standard", "technical"]
Journey = Literal["J1", "J2", "J3", "J4"]


class PlaybackStart(RunCommand):
    fixture: str
    journey: Journey
    script_digest: str = Field(pattern="^[a-f0-9]{64}$")
    mode: Mode
    planner_id: str
    technician_id: str
    consent: bool
    technician_password: str = Field(min_length=1, max_length=256, exclude=True, repr=False)


class PlaybackCommand(RunCommand):
    action: Literal["pause", "resume", "stop", "replay"]
    consent: bool = False
    confirm: bool = False
    reason: str | None = Field(default=None, max_length=500)
    technician_password: str | None = Field(default=None, max_length=256, exclude=True, repr=False)


class PlaybackStep(Output):
    seq: int
    action: str
    phase: str
    actor: str
    synthetic_at: Instant
    real_at: Instant


class PlaybackView(Output):
    run_id: str
    version: int
    fixture: str
    journey: Journey | None
    target: str | None
    script_digest: str
    fixture_digest: str | None = None
    profile_revision: int | None = None
    planner_id: str | None
    technician_id: str | None
    mode: Mode
    speed: int
    target_seconds: int | None
    elapsed_ms: int
    held_ms: int
    state: Literal["ready", "running", "paused", "stopped", "done", "unavailable"]
    phase: Literal[
        "Healthy",
        "Monitoring",
        "Warning",
        "Proposed",
        "Booked",
        "Working",
        "Evidence",
        "Review",
        "Summary",
    ]
    message: str
    clock: Instant
    processed_seq: int
    method: str | None = None
    forecast_method: str | None = None
    detectors: list[str] = Field(default_factory=list)
    verification_samples: int | None = None
    fallback: str | None = None
    first_warning: Instant | None = None
    alert_id: str | None = None
    job_id: str | None = None
    deadline: str | None = None
    window_start: Instant | None = None
    window_end: Instant | None = None
    windows: list[str] = Field(default=[])
    forecasts: list[str] = Field(default=[])
    checks: list[str] = Field(default=[])
    readiness: str | None = None
    stop_readiness: str | None = None
    actual_minutes: int | None = None
    assumed_minutes: int | None = None
    estimated_minutes: int | None = None
    outcome: str | None = None
    report_id: str | None = None
    result_digest: str | None = None
    matches_previous: bool | None = None
    replay_requested: bool | None = None
    steps: list[PlaybackStep]


def install(app):
    from . import playback_control

    playback_control.install(app)


@router.get("/runs/{id}/playback")
@requires(runs.CONTROL)
def playback_status(id: str, request: Request, response: Response) -> PlaybackView:
    from . import playback_control as control

    result = runs.read(request, lambda c, uid: control.view(c, request, uid, id))
    response.headers["ETag"] = f'"{result["version"]}"'
    return result


@router.post("/runs/{id}/playback", dependencies=EDIT)
@requires(runs.CONTROL)
def start_playback(id: str, request: Request, body: PlaybackStart) -> PlaybackView:
    from . import playback_control as control

    return control.submit(id, request, body, "start")


@router.post("/runs/{id}/commands", dependencies=EDIT)
@requires(runs.CONTROL)
def playback_command(
    id: str, request: Request, body: PlaybackCommand
) -> PlaybackView | reset.ResetReceipt:
    from . import playback_control as control

    if id != body.run_id:
        raise Problem(409, "VERSION_CONFLICT")
    if body.action != "replay":
        return control.submit(id, request, body, body.action)
    history.required_reason(body.reason)

    def check(c, uid):
        permissions.require_run(c, uid, runs.groups(c))
        run = runs.current(c, id)
        commands.match(request, run["version"])
        if runs.checkpoint(run).get("playback", {}).get("state") not in ("stopped", "done"):
            raise Problem(409, "INVALID_TRANSITION", "Stop playback before starting a fresh run.")

    runs.read(request, check)
    with reset.exclusive(request.app.state):
        return reset.replace(request, body)
