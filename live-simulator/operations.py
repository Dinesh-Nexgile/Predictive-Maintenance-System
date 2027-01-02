"""Continuous equipment stream and maintenance workflow for the local monitor."""

import threading
import time
import traceback
from collections import deque
from datetime import UTC, datetime
from random import Random
from uuid import uuid4

from engine import Unit
from aimi.pm.live_inference import Monitor, fleet_units
from aimi.pm.live_workflow import (
    REVIEW_STAGES,
    REVIEW_STATES,
    LiveAssignment,
    LiveCase,
    LiveReport,
    inspection,
    recovery_supported,
    report_hold,
)

SEED_HOURS = 260
TICK_SECONDS = 1
# Only raw sensor readings reach the model. These settings describe the simulated equipment.
# Allocate a ready-to-start unit, two units with early wear and two recurring units
# in each category. The remaining five units are healthy references.
SCENARIO_UNITS = (
    ("AIR-04", "AIR-02", "AIR-05", "AIR-07", "AIR-09"),
    ("SEA-07", "SEA-03", "SEA-08", "SEA-02", "SEA-05"),
    ("LND-07", "LND-03", "LND-08", "LND-05", "LND-09"),
    ("CNC-05", "CNC-02", "CNC-08", "CNC-06", "CNC-09"),
)
READY_FOR_WEAR = {ready for ready, *_ in SCENARIO_UNITS}
INITIAL_WEAR = {
    key: fraction
    for _, early, progressing, worn, near_limit in SCENARIO_UNITS
    for key, fraction in ((early, 0.08), (progressing, 0.20), (worn, 0.55), (near_limit, 0.81))
}
RECURRING_UNITS = {key for *_, worn, near_limit in SCENARIO_UNITS for key in (worn, near_limit)}
HOURS_AFTER_RELEASE = 36


def scenario(key):
    if key in RECURRING_UNITS:
        return "recurring"
    if key in READY_FOR_WEAR or key in INITIAL_WEAR:
        return "gradual"
    return "baseline"


class Instrument(Unit):
    """Uneven duty cycles with modest, correlated sensor variation within each load."""

    def __init__(self, code, number):
        super().__init__(code, number)
        self.process = Random("cycle/" + self.id)
        self.remaining = self.process.randrange(0, self.shift)
        self.variation = 0.0

    def operating_cycle(self):
        startup = self.remaining == 0 or self.usage == 1
        if startup:
            if self.process.random() < 0.75:
                self.load = 1 - self.load
            self.remaining = max(4, self.shift + self.process.randint(-2, 3))
            self.variation = 0.0
        self.remaining -= 1
        self.ambient = min(34.8, max(20.2, self.ambient + self.process.uniform(-0.55, 0.55)))
        return startup

    def observe(self, hour, startup):
        self.variation = 0.55 * self.variation + self.process.uniform(-0.007, 0.007)
        for i, s in enumerate(self.signals):
            residual = max(0, 1 - self.wear / self.duration) if self.fault == i else 1
            # A common load perturbation is damped as the degrading sensor approaches its limit.
            self.raw[i] += residual * self.variation * (s["high"] - s["low"])
        super().observe(hour, startup)


class EquipmentFeed:
    """One packet per operating hour, per device. No model or alert state here."""

    def __init__(self):
        self.devices = {unit.id: unit for unit in fleet_units(Instrument)}
        random = Random(32814)
        self.wear_due = {}
        self.service = {}
        self.inspection_only = set()
        self.seq = 0
        for unit in self.devices.values():
            unit.usage = random.randrange(0, 200)
        self.initial_wear_at = {
            key: max(1, SEED_HOURS - round(self.devices[key].shift * 14 * fraction) + 1)
            for key, fraction in INITIAL_WEAR.items()
        }

    def begin_verification(self, key, repaired):
        self.service[key] = self.seq + 1
        if not repaired:
            self.inspection_only.add(key)

    def schedule_recurring_wear(self, key):
        self.wear_due[key] = self.devices[key].usage + HOURS_AFTER_RELEASE

    def tick(self, stamp):
        self.seq += 1
        frames = []
        for u in self.devices.values():
            key = u.id
            if key in self.service and self.seq >= self.service[key]:
                del self.service[key]
                if key in self.inspection_only:
                    self.inspection_only.remove(key)
                else:
                    u.fault = u.crossing = None
                    u.usage = u.wear = 0
                u.services += 1
                u.invalidate()
            if key in self.service:
                state = "maintenance"
            elif u.crossing is not None:
                state = "stopped"
            else:
                wear_due = self.wear_due.get(key)
                if self.seq == self.initial_wear_at.get(key) or (wear_due is not None and u.usage >= wear_due):
                    u.drift(0)
                    self.wear_due.pop(key, None)
                u.sample(self.seq)
                state = u.history[-1][3]
            frames.append(
                {
                    "unit": key,
                    "profile": u.code,
                    "state": state,
                    "serviceCycle": u.services,
                    "operatingHours": u.usage,
                    "load": "high" if u.load else "low",
                    "ambientC": round(u.ambient, 2),
                    "readings": {
                        s["name"]: {"value": round(v, 5), "unit": s["unit"]}
                        for s, v in zip(u.signals, u.raw, strict=True)
                    }
                    if state in ("steady", "startup")
                    else {},
                }
            )
        return {
            "source": "synthetic",
            "sequence": self.seq,
            "receivedAt": datetime.fromtimestamp(stamp, UTC).isoformat(timespec="milliseconds"),
            "hoursPerSample": 1,
            "units": frames,
        }


class LiveOperations:
    """One local producer, with separate measurement and model state."""

    def __init__(self, model):
        self.feed = EquipmentFeed()
        self.monitor = Monitor(model)
        self.lock = threading.RLock()
        self.error = None
        self.revision = 0
        self.session = str(uuid4())
        self.packets = deque(maxlen=192)
        self.controlled = {}
        self.started_gradual = set()
        self.cases: dict[str, LiveCase] = {}
        self.speed = 1
        now = time.time()
        for seq in range(1, SEED_HOURS + 1):
            self.step(now - (SEED_HOURS - seq) * TICK_SECONDS)

    def step(self, stamp):
        with self.lock:
            self.packet = self.feed.tick(stamp)
            self.packets.append(self.packet)
            self.monitor.ingest(self.packet)
            for u in self.monitor.units.values():
                if u.repair_at == self.feed.seq:
                    self.controlled.pop(u.id, None)
                self.update_case(u)
            self.revision += 1

    def update_case(self, u):
        key = u.id
        case = self.cases.get(key)
        if not case or case.stage == "released":
            if u.status in REVIEW_STATES:
                if case:
                    u.order = None
                self.cases[key] = LiveCase(stage="review", inspection=inspection(u))
                self.monitor.record(u, "Inspection", "Automatic sensor inspection ready for planner review")
            return
        if case.stage == "watching" and u.status == "Limit" and case.inspection.condition != "Limit":
            case.stage = "review"
            case.decision = "The unit reached its operating limit while under observation."
        if case.stage == "recheck" and (u.last_score == self.feed.seq or u.stage == "stopped"):
            case.stage = "review"
            case.inspection = inspection(u)
            case.decision = ("The unit is stopped. The latest measured evidence is shown."
                             if u.stage == "stopped" else "A new model checkpoint is ready for review.")
            self.monitor.record(u, "Inspection", "Requested sensor check ready for planner review")
        if case.stage == "review":
            if u.status in REVIEW_STATES and (u.status != "Limit" or case.inspection.condition != "Limit"):
                case.inspection = inspection(u)
            return
        if case.stage not in ("verifying", "ready"):
            return
        if u.status in REVIEW_STATES:
            self.feed.service[key] = float("inf")
            case.stage = "follow_up"
            case.decision = "Fresh readings triggered another finding. Review the technician report before release."
            if u.order:
                u.order["status"] = "Follow-up required"
            self.monitor.record(u, "Follow-up", case.decision)
        elif recovery_supported(u):
            if case.stage != "ready":
                case.stage = "ready"
                if case.report.finding == "no_fault":
                    case.decision = "The technician found no fault. Checks passed and fresh readings support return to service."
                else:
                    case.decision = "Technician checks passed. The model reports normal operation and recent steady readings are within range."
                if u.order:
                    u.order["status"] = "Awaiting planner release"
                self.monitor.record(u, "Release review", "Return to service recommended")
        elif case.stage == "ready":
            case.stage = "verifying"
            case.decision = "Recent readings need another steady check before release."

    def run(self, stop):
        deadline = time.monotonic() + TICK_SECONDS
        while not stop.wait(max(0, deadline - time.monotonic())):
            try:
                self.step(time.time())
            except Exception:  # noqa: BLE001 - keep stale data clearly marked on any inference failure
                traceback.print_exc()
                self.error = "Telemetry stopped. Restart the local simulator."
                return
            deadline = max(deadline + TICK_SECONDS / self.speed, time.monotonic())

    def stream(self, session, after):
        """Only raw frames enter inference. Work receipts travel separately."""
        with self.lock:
            if self.error:
                raise ValueError(self.error)
            replay = (
                session != self.session
                or not self.packets[0]["sequence"] - 1 <= after <= self.feed.seq
            )
            return {
                "session": self.session,
                "sequence": self.feed.seq,
                "speed": self.speed,
                "replay": replay,
                "packets": [p for p in self.packets if replay or p["sequence"] > after],
                "work": {
                    key: {
                        "cycle": u.services,
                        "incident": u.incident,
                        "ack": u.acknowledged,
                        "order": u.order,
                        "manual": self.manual_status(key),
                        "workflow": self.cases[key].model_dump() if key in self.cases else None,
                        "scenario": scenario(key),
                        "controlled": self.controlled.get(key),
                        "canInject": self.can_inject(u),
                    }
                    for key, u in self.monitor.units.items()
                },
            }

    def can_inject(self, u):
        case = self.cases.get(u.id)
        return (
            u.id in READY_FOR_WEAR
            and u.id not in self.started_gradual
            and self.feed.devices[u.id].fault is None
            and u.status == "Healthy"
            and (case is None or case.stage in ("watching", "released"))
        )

    def manual_status(self, key):
        case = self.cases.get(key)
        if not case:
            return None
        if case.stage == "follow_up" and not case.assignment:
            return None
        return {
            "assigned": "Assigned", "working": "In service", "verifying": "Verifying",
            "ready": "Awaiting planner release", "follow_up": "Follow-up required", "released": "Released",
        }.get(case.stage)

    def control(self, payload):
        with self.lock:
            key, cmd = payload["id"], payload["command"]
            u = self.monitor.units[key]
            device = self.feed.devices[key]
            if (
                self.error
                or payload["session"] != self.session
                or payload["cycle"] != u.services
                or payload["incident"] != u.incident
            ):
                raise ValueError("The equipment or incident changed.")
            if cmd in ("normal", "fast"):
                self.speed = 1 if cmd == "normal" else 4
            elif cmd in ("primary", "alternate") and self.can_inject(u):
                channel = int(cmd == "alternate")
                device.drift(channel)
                self.started_gradual.add(key)
                self.controlled[key] = {"since": self.feed.seq, "channel": channel}
                self.monitor.record(u, "Scenario", "Controlled sensor drift started")
            else:
                self.case_action(u, cmd, payload)
            self.revision += 1

    def case_action(self, u, cmd, payload):
        key = u.id
        case = self.cases.get(key)
        if not case:
            raise ValueError("No inspection finding is available for this unit.")
        if cmd == "watch" and case.stage in ("review", "recheck", "watching"):
            case.stage = "watching"
            case.decision = "The planner chose to keep this unit under observation."
            self.monitor.record(u, "Planner review", case.decision)
        elif cmd == "recheck" and case.stage in ("review", "watching"):
            case.stage = "recheck"
            case.decision = "Waiting for the next sensor assessment."
            self.monitor.record(u, "Planner review", "Planner requested another sensor check")
        elif cmd == "assign" and case.stage in REVIEW_STAGES:
            assignment = LiveAssignment.model_validate(payload.get("assignment"))
            case.stage = "assigned"
            case.assignment = assignment
            case.due_at = self.feed.seq + assignment.due_in
            case.decision = "Assigned to PM Technician."
            self.monitor.record(u, "Assigned", f"Planner assigned {assignment.task} to PM Technician")
        elif cmd == "start" and case.stage == "assigned":
            if u.status != "Service":
                self.monitor.start_job(u)
            self.feed.service[key] = float("inf")
            u.order["due"] = None
            u.order["status"] = "In service"
            case.stage = "working"
            case.decision = "The technician has started work. The unit is isolated."
        elif cmd == "complete" and case.stage == "working":
            report = LiveReport.model_validate(payload.get("report"))
            case.report = report
            hold = report_hold(report, self.feed.devices[key].crossing is not None)
            self.monitor.record(u, "Technician report", "Technician submitted findings and check results")
            if hold:
                case.stage = "follow_up"
                case.decision = hold
                u.order["status"] = "Follow-up required"
            else:
                case.stage = "verifying"
                case.decision = "Technician checks passed. Collecting steady readings in a verification run."
                u.order["status"] = "Verifying"
                self.feed.begin_verification(key, report.repaired)
        elif cmd == "release" and case.stage == "ready" and recovery_supported(u):
            case.stage = "released"
            case.decision = "Planner confirmed return to service."
            u.order["status"] = "Released"
            if key in RECURRING_UNITS and case.report.repaired:
                self.feed.schedule_recurring_wear(key)
            self.monitor.record(u, "Released", case.decision)
        else:
            raise ValueError("The inspection or work status changed. Review the current stage.")

    def snapshot(self, key):
        with self.lock:
            if self.error:
                return {"error": self.error}
            tiles = [{**u.tile(), "scenario": scenario(u.id)} for u in self.monitor.units.values()]
            return {
                "hour": self.feed.seq,
                "stamp": self.packet["receivedAt"],
                "revision": self.revision,
                "synthetic": True,
                "tick": TICK_SECONDS / self.speed,
                "session": self.session,
                "canInject": self.can_inject(self.monitor.units[key]),
                "speed": self.speed,
                "manual": self.manual_status(key),
                "controlled": key in self.controlled,
                "units": tiles,
                "selected": {
                    **self.monitor.units[key].panel(self.monitor.model.cadence),
                    "scenario": scenario(key),
                    "workflow": self.cases[key].model_dump() if key in self.cases else None,
                },
                "events": list(self.monitor.log)[:40],
            }
