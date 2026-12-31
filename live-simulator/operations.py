"""Continuous equipment stream and maintenance workflow for the local monitor."""

import threading
import time
import traceback
from collections import deque
from datetime import UTC, datetime
from random import Random
from uuid import uuid4

from aimi.pm.live_inference import FAULT_STATUSES, SERVICE_HOURS, STOPPED_WAIT, Monitor
from engine import TYPES, Unit

SEED_HOURS = 148
TICK_SECONDS = 1
DEMO_STOP_UNIT = "CNC-06"
DEMO_STOP_START = 12
DEMO_STOP_CHANNEL = 0
# Different onset times, operating cycles and wear channels. These affect the
# simulated equipment only. Neither the schedules nor fault labels enter inference.
INITIAL = {
    DEMO_STOP_START: (DEMO_STOP_UNIT, DEMO_STOP_CHANNEL),
    101: ("LND-05", 0),
    116: ("SEA-03", 0),
    133: ("AIR-01", 0),
    151: ("CNC-02", 1),
}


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


def fleet():
    for code in TYPES:
        for number in range(1, 11):
            yield Instrument(code, number)


class EquipmentFeed:
    """One packet per operating hour, per device. No model or alert state here."""

    def __init__(self):
        self.devices = {unit.id: unit for unit in fleet()}
        self.random = Random(32814)
        self.next_onset = SEED_HOURS + 30
        self.stops = {}
        self.service = {}
        self.seq = 0
        for unit in self.devices.values():
            # Stagger the operating cycles so that devices do not restart together.
            unit.usage = self.random.randrange(0, 200)

    def schedule(self, key):
        if key in self.service:
            raise ValueError("Service is already in progress.")
        self.service[key] = self.seq + SERVICE_HOURS

    def tick(self, stamp):
        self.seq += 1
        if self.seq in INITIAL:
            key, channel = INITIAL[self.seq]
            self.devices[key].drift(channel)
        if self.seq >= self.next_onset:
            eligible = [
                u
                for u in self.devices.values()
                if u.fault is None and u.usage > 125 and u.id not in self.service
            ]
            if eligible:
                self.random.choice(eligible).drift(self.random.randrange(2))
            self.next_onset = self.seq + self.random.randint(26, 47)

        frames = []
        for u in self.devices.values():
            key = u.id
            if key in self.service and self.seq >= self.service[key]:
                del self.service[key]
                self.stops.pop(key, None)
                u.fault = u.crossing = None
                u.usage = u.wear = 0
                u.services += 1
                u.invalidate()
            if key in self.service:
                state = "maintenance"
            elif u.crossing is not None:
                state = "stopped"
            else:
                u.sample(self.seq)
                state = u.history[-1][3]
                if u.crossing is not None:
                    self.stops[key] = self.seq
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
        self.controlled = {DEMO_STOP_UNIT: {"since": DEMO_STOP_START, "channel": DEMO_STOP_CHANNEL}}
        self.manual = {}
        self.speed = 1
        now = time.time()
        for seq in range(1, SEED_HOURS + 1):
            self.step(now - (SEED_HOURS - seq) * TICK_SECONDS)

    def step(self, stamp):
        with self.lock:
            self.packet = self.feed.tick(stamp)
            self.packets.append(self.packet)
            self.monitor.ingest(self.packet)
            # Keep unattended demonstrations running. A simulated crew picks up
            # stopped units after a delay. Routine service resets very old epochs.
            for u in self.monitor.units.values():
                if u.repair_at == self.feed.seq:
                    self.controlled.pop(u.id, None)
                    self.manual.pop(u.id, None)
                if u.id in self.controlled or u.id in self.manual:
                    continue
                stopped = self.feed.stops.get(u.id)
                if (
                    u.status == "Limit"
                    and stopped is not None
                    and self.feed.seq - stopped >= STOPPED_WAIT
                ) or (u.status == "Healthy" and u.usage >= 1450):
                    self.feed.schedule(u.id)
                    self.monitor.start_job(u, automatic=True)
            self.revision += 1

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
                        "manual": self.manual.get(key),
                        "controlled": self.controlled.get(key),
                        "canInject": self.feed.devices[key].fault is None and u.status == "Healthy",
                    }
                    for key, u in self.monitor.units.items()
                },
            }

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
            elif cmd in ("primary", "alternate") and device.fault is None and u.status == "Healthy":
                channel = int(cmd == "alternate")
                device.drift(channel)
                self.controlled[key] = {"since": self.feed.seq, "channel": channel}
                self.monitor.record(u, "Scenario", "Controlled sensor drift started")
            elif (
                cmd == "assign"
                and u.acknowledged
                and u.status in FAULT_STATUSES
                and key not in self.manual
            ):
                self.manual[key] = "Assigned"
                self.monitor.record(u, "Assigned", "Assigned to PM Technician")
            elif cmd == "start" and self.manual.get(key) == "Assigned":
                self.manual[key] = "In service"
                self.monitor.start_job(u)
                self.feed.service[key] = float("inf")
                u.order["due"] = None
            elif cmd == "complete" and self.manual.get(key) == "In service":
                self.manual[key] = "Returning"
                self.feed.service[key] = self.feed.seq + 1
                self.monitor.record(u, "Completed", "Technician completed repair")
            elif cmd in ("ack", "repair"):
                self.action(key, cmd, payload["incident"])
                return
            else:
                raise ValueError("No matching live action.")
            self.revision += 1

    def action(self, key, cmd, incident):
        with self.lock:
            u = self.monitor.units[key]
            if (
                self.error
                or u.status not in FAULT_STATUSES
                or incident != u.incident
                or key in self.manual
            ):
                raise ValueError("The selected alert changed. Check the latest readings.")
            if cmd == "ack":
                self.monitor.acknowledge(u)
            elif cmd == "repair" and u.acknowledged:
                self.feed.schedule(key)
                self.monitor.start_job(u)
            else:
                raise ValueError("Review this alert first.")
            self.revision += 1

    def snapshot(self, key):
        with self.lock:
            if self.error:
                return {"error": self.error}
            tiles = [u.tile() for u in self.monitor.units.values()]
            return {
                "hour": self.feed.seq,
                "stamp": self.packet["receivedAt"],
                "revision": self.revision,
                "synthetic": True,
                "tick": TICK_SECONDS / self.speed,
                "session": self.session,
                "canInject": self.feed.devices[key].fault is None
                and self.monitor.units[key].status == "Healthy",
                "speed": self.speed,
                "manual": self.manual.get(key),
                "controlled": key in self.controlled,
                "units": tiles,
                "selected": self.monitor.units[key].panel(self.monitor.model.cadence),
                "events": list(self.monitor.log)[:40],
            }
