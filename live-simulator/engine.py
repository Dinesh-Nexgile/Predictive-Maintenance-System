"""A separate synthetic fleet. The Playback release and catalogue are read-only."""

import os
import sys
from collections import deque

sys.dont_write_bytecode = True
for variable in (
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
):
    os.environ[variable] = "1"

from aimi.pm.live_inference import BUNDLE, HISTORY, TYPES, Playback, Unit, features

__all__ = ["HISTORY", "TYPES", "Fleet", "Playback", "Unit", "features"]

# Initial scenarios are generator settings only. No labels or time-to-failure
# values are passed to the estimators.
SCENARIOS = {"AIR-01": (0, 34), "SEA-03": (0, 25), "LND-05": (1, 15), "CNC-02": (1, 7)}
TICK_HOURS = 2


class Fleet:
    def __init__(self, model=None):
        self.model = model or Playback()
        self.hour = 0
        self.events = deque(maxlen=80)
        self.units = {}
        for code in TYPES:
            for number in range(1, 11):
                u = Unit(code, number)
                self.units[u.id] = u
        for hour in range(1, 101):
            for u in self.units.values():
                u.sample(hour)
        self.hour = 100
        for _ in range(36):
            for key, (channel, length) in SCENARIOS.items():
                if self.hour == 136 - length:
                    self.units[key].drift(channel)
                    self.record(self.units[key], "Scenario", "Simulated drift started")
            self.advance(1)

    def record(self, u, kind, message):
        item = {"id": u.id, "hour": self.hour, "kind": kind, "message": message}
        self.events.appendleft(item)
        u.events.appendleft(item)

    def update(self, u):
        old = u.status
        u.status = u.condition()
        if u.status != old and not (self.hour <= 104 and u.status == "Healthy"):
            self.record(u, u.status, u.describe())

    def advance(self, hours):
        for _ in range(hours):
            self.hour += 1
            for u in self.units.values():
                u.sample(self.hour)
            self.model.assess(self.units.values())
            for u in self.units.values():
                self.update(u)

    def action(self, key, choice):
        u = self.units[key]
        if choice == "service":
            u.services += 1
            u.fault = u.crossing = None
            u.loss = False
            u.wear = u.usage = 0
            u.clock = self.hour
            u.raw = [None] * len(u.signals)
            u.invalidate()
            u.history.append([self.hour, 0, u.raw, "service"])
            self.record(u, "Service", "Maintenance completed. New baseline started.")
        elif u.crossing is not None:
            raise ValueError("Service this stopped unit first.")
        elif choice == "disconnect" and not u.loss:
            u.loss = True
            u.invalidate()
            u.raw = [None] * len(u.signals)
            u.clock = self.hour
            u.history.append([self.hour, u.usage, u.raw, "gap"])
        elif choice == "restore" and u.loss:
            u.loss = False
            self.record(u, "Restored", "Telemetry restored. Awaiting fresh samples.")
        elif choice in ("primary", "alternate") and u.fault is None and not u.loss:
            u.drift(int(choice == "alternate"))
            signal = u.signals[u.fault]["name"]
            self.record(u, "Scenario", "Simulated " + signal + " drift started")
        else:
            raise ValueError("This action is unavailable for the selected unit.")
        self.update(u)

    def snapshot(self, key):
        return {
            "hour": self.hour,
            "units": [u.summary() for u in self.units.values()],
            "selected": self.units[key].detail(),
            "events": list(self.events),
            "bundle": BUNDLE,
            "cadence": self.model.cadence,
            "tickHours": TICK_HOURS,
        }
