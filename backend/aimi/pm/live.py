"""Role and group scoped live monitoring for a separate, volatile simulation run."""

from typing import Literal

from fastapi import Query, Request
from pydantic import Field, model_validator

from aimi.core import identity, permissions
from aimi.core.errors import Problem
from aimi.core.wire import Input, Output

from .equipment_api import routes
from .live_connector import CLOCK_GROUPS, Connector, group_for
from .live_workflow import LiveAssignment, LiveCase, LiveReport, LiveStage

router = routes("Live monitoring")
KEY = r"^(AIR|LND|SEA|CNC)-(0[1-9]|10)$"


class LiveUnit(Input):
    key: str
    name: str
    profile: str
    status: str
    life: list[float] | None
    job: str | None
    ack: bool
    controlled: bool
    can_inject: bool
    usage: int
    cycle: int
    incident: int
    workflow: LiveStage | None = None
    scenario: Literal["baseline", "gradual", "recurring"] | None = None


class LiveSignal(Input):
    id: str
    name: str
    code: str
    unit: str
    low: float
    high: float
    limit: float
    value: float | None


class LiveEvent(Input):
    hour: int
    message: str


class LiveDetail(Input):
    key: str
    asset_id: str
    component_id: str
    group: str
    signals: list[LiveSignal]
    sensor: int
    samples: int
    last: int | None
    load: str
    message: str
    reason: str
    history: list[list[float | None]]
    predictions: list[tuple[int, int, list[float] | None]]
    check: str
    task: str
    outside: int | None
    check_at: int | None
    due: int | None
    order: str | None
    started: int | None
    events: list[LiveEvent]
    workflow: LiveCase | None = None


class LiveStatus(Output):
    status: Literal["connecting", "offline", "invalid", "empty", "online"]
    session: str = ""
    hour: int = 0
    speed: int = 1
    received: str = ""
    at: int = 0
    units: list[LiveUnit] = Field(default_factory=list)
    detail: LiveDetail | None = None
    clock_control: bool = False
    planner: bool = False
    technician: bool = False
    assignable: bool = False


class LiveCommand(Input):
    id: str = Field(pattern=KEY)
    session: str = Field(min_length=36, max_length=36)
    cycle: int = Field(ge=0)
    incident: int = Field(ge=0)


class LivePlan(LiveCommand):
    command: Literal["primary", "alternate", "fast", "normal", "watch", "recheck", "assign", "release"]
    assignment: LiveAssignment | None = None

    @model_validator(mode="after")
    def assignment_for_assign(self):
        if (self.command == "assign") != (self.assignment is not None):
            raise ValueError("Assignment details are required for assignment.")
        return self


class LiveWork(LiveCommand):
    command: Literal["start", "complete"]
    report: LiveReport | None = None

    @model_validator(mode="after")
    def report_for_completion(self):
        if (self.command == "complete") != (self.report is not None):
            raise ValueError("Technician findings are required to complete the work.")
        return self


class LiveReceipt(Output):
    accepted: bool = True


def install(app):
    connector = Connector()
    app.state.live = connector
    app.router.add_event_handler("shutdown", connector.stop.set)


def access(c, user, scope):
    groups = {
        r.code: r.id
        for r in c.exec_driver_sql("SELECT id,code FROM pm_asset_group")
        if r.id in scope.groups
    }
    grants = permissions.scopes_for(c, user.user_id)
    planner = {key for key, gid in groups.items() if gid in grants.get("pm.feed.control", ())}
    tech = c.exec_driver_sql(
        "SELECT id FROM core_user WHERE username='pm_technician' AND status='active' AND must_change_password=0"
    ).scalar()
    assigned = permissions.scopes_for(c, tech).get("pm.job.execute", ()) if tech else ()
    return (
        groups,
        planner,
        {key for key, gid in groups.items() if gid in assigned},
        user.user_id == tech,
        user.user_id,
    )


@router.get("/live")
@identity.requires("pm.asset.read")
def monitor(request: Request, unit: str | None = Query(None, pattern=KEY)) -> LiveStatus:
    groups, planner, assigned, tech, _ = identity._read(request, access)
    if not CLOCK_GROUPS.intersection(groups):
        return LiveStatus(status="empty")
    data = request.app.state.live.read(groups, unit)
    if data.get("detail"):
        group = data["detail"]["group"]
        data.update(
            planner=group in planner,
            technician=tech and group in assigned,
            assignable=group in assigned,
            clock_control=CLOCK_GROUPS <= planner,
        )
    return LiveStatus.model_validate(data)


def dispatch(request, body):
    groups, planner, assigned, tech, uid = identity._read(request, access)
    group = group_for(body.id)
    if group not in groups:
        raise Problem(404, "NOT_FOUND")
    if isinstance(body, LivePlan) and group not in planner:
        raise Problem(403, "PERMISSION_DENIED")
    if body.command in ("normal", "fast") and not CLOCK_GROUPS <= planner:
        raise Problem(403, "PERMISSION_DENIED")
    if body.command == "assign" and group not in assigned:
        raise Problem(409, "INVALID_TRANSITION", "The demo technician has no access to this group.")
    if isinstance(body, LiveWork) and (not tech or group not in assigned):
        raise Problem(403, "NOT_ASSIGNED")
    key = request.headers.get("idempotency-key")
    if not key or len(key) > 160:
        raise Problem(422, "VALIDATION_FAILED")
    request.app.state.live.send(body, (uid, key))
    return LiveReceipt()


@router.post("/live/plan", dependencies=identity.CREATE)
@identity.requires("pm.feed.control")
def plan(request: Request, body: LivePlan) -> LiveReceipt:
    return dispatch(request, body)


@router.post("/live/work", dependencies=identity.CREATE)
@identity.requires("pm.job.execute")
def work(request: Request, body: LiveWork) -> LiveReceipt:
    return dispatch(request, body)
