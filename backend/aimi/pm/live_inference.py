"""Inference shared by the local telemetry source and the main application's live connector."""

from collections import deque
from pathlib import Path
from random import Random

import numpy as np

from aimi.ml import artifacts, calibration, data, features, hybrid, qualification, scoring

ROOT = Path(__file__).resolve().parents[3]
HOME = ROOT / ".artifacts" / "unified-playback"
# Pinned independently of the joblib file, from the approved Playback registration.
BUNDLE = "965487fe079ec178b1749690b6827d50ef4030af9fbd06704b8dcd0c55014957"
MANIFEST = "bb53fa2789459ac23ad9b6221504362a3fcf1f0c2d3a895a4f1993093c6a6080"
ESTIMATORS = "2364c917201eb2e95ec7477af01fd9752322d5e2e298340ffe0ad5fe6b45ae89"
REPORT = "64af1f53b009f58f26ff7d8ae604418d9103abf759498c99a781964e59279461"
# Keep the unit numbers used by the seeded scenarios and maintenance walkthroughs.
FLEETS = {
    ("AIR", "Aircraft"): (
        ("A03", "Turbofan engine", (1, 2, 3)),
        ("A02", "Ground-support compressor", (4, 5, 6)),
        ("A04", "Avionics module", (7, 8)),
        ("A05", "Rotorcraft transmission", (9, 10)),
    ),
    ("SEA", "Marine"): (
        ("N01", "Seawater circulation pump", (1, 2, 3)),
        ("N02", "Auxiliary generator", (4, 5, 6)),
        ("N03", "Main propulsion drive", (7, 8)),
        ("N04", "Gas turbine", (9, 10)),
    ),
    ("LND", "Land vehicles"): (
        ("L01", "Coolant pump", (2, 3, 5)),
        ("L02", "Radiator fan", (1, 4, 6)),
        ("L03", "Engine", (7, 8)),
        ("L04", "Transmission", (9, 10)),
    ),
    ("CNC", "Factory"): (
        ("M01", "CNC spindle bearing", (2, 6, 7)),
        ("M02", "Electric motor", (1, 3, 4)),
        ("M04", "Inspection head", (5, 8)),
        ("M05", "Process cooling pump", (9, 10)),
    ),
}
TYPES = {
    code: (prefix, category, name)
    for (prefix, category), profiles in FLEETS.items()
    for code, name, _ in profiles
}
HISTORY = 168
FAULT_STATUSES = {"Warning", "Review", "Limit", "Watch"}


def fleet_units(unit_type):
    for profiles in FLEETS.values():
        slots = sorted((number, code) for code, _, numbers in profiles for number in numbers)
        for number, code in slots:
            yield unit_type(code, number)


class Playback:
    def __init__(self):
        pins = (HOME, BUNDLE, MANIFEST, ESTIMATORS, REPORT, artifacts.fingerprint(HOME, BUNDLE))
        manifest, report = artifacts.pinned(*pins)
        self.meta = manifest["metadata"]
        approved = qualification.approvals(self.meta, report)
        if not all(approved.get(code) for code in TYPES):
            raise ValueError("Playback release does not qualify every requested profile")
        self.models = artifacts.verified(*pins)
        self.cadence = self.meta["policy"]["score_hours"]
        self.policies = {k: scoring.profile_policy(self.meta["policy"], k) for k in TYPES}

    def assess(self, units):
        # Matrix batches must have the same number of sensor channels.
        for width in (2, 3):
            group = [u for u in units if len(u.signals) == width and u.ready(self.cadence)]
            if not group:
                continue
            windows = np.array([list(u.window) for u in group])
            progress = features.indicators(
                windows[:, :, 1 : 1 + width],
                windows[:, :, 1 + width :],
                np.array([u.limits for u in group])[:, None, :],
            )
            matrix = features.matrix(
                progress, windows[:, :, 0], [u.load for u in group], [u.ambient for u in group]
            )
            result = scoring.model_scores(self.models, matrix)
            for i, u in enumerate(group):
                scores = dict(zip(data.DRIVERS, map(float, result["scores"][i])))
                self.decide(
                    u, matrix[i], scores, float(result["novelty"][i]), float(result["point"][i])
                )

    def decide(self, u, x, scores, novelty, point):
        # Same independent checkpoint streaks, agreement and support gates as Playback.
        policy = self.policies[u.code]
        known, novel, opposed = scoring.warning_thresholds(x, policy)
        joint = bool(
            opposed or ((x[36:39] < policy["joint_low"]) | (x[36:39] > policy["joint_high"])).any()
        )
        a, b = (1, 13) if max(scores, key=scores.get) == "primary_drift" else (13, 1)
        agreement = bool(x[a] > max(0, x[b]))
        state = hybrid.advance(
            u.state,
            boundary=u.usage,
            at=u.clock,
            scores=scores,
            novelty=novelty,
            known_cutoff=float(known),
            novelty_cutoff=float(novel),
            joint=joint,
            persistent=u.persistent,
            agreement=agreement,
        )
        u.state = state
        u.last_score = u.clock
        u.life = None
        u.reason = "No confirmed fault pattern."
        if state["review"]:
            u.reason = "Signals disagree. Review the readings."
        elif state["known"]:
            if state["known"] != state["candidate"] or not agreement:
                u.reason = "The latest signal no longer supports the previous pattern."
            elif features.unsupported(x, self.meta["policy"]):
                u.reason = "Readings are outside the model’s trained range."
            elif point < 0:
                u.reason = "The model returned an invalid remaining-life estimate."
            else:
                bounds = calibration.interval(
                    point, self.meta["calibration"], self.meta["checksums"]["life"], u.code
                )
                u.life = [round(float(v), 1) for v in bounds]
                u.reason = "Estimated at the latest model checkpoint."
        elif state["unknown"]:
            u.reason = "Unclassified anomaly. Inspect this unit."
        elif state["candidate"]:
            u.reason = "Waiting for three consistent model checks."


class Unit:
    def __init__(self, code, number):
        prefix, self.category, self.name = TYPES[code]
        self.id = f"{prefix}-{number:02}"
        self.code = code
        self.profile = data.PROFILES[code]
        self.signals = self.profile["signals"]
        self.limits = [s["threshold"] for s in self.signals]
        self.rng = Random("live-1/" + self.id)
        self.shift = self.profile["hours_per_day"] - self.rng.randrange(3)
        self.load = self.rng.randrange(2)
        self.ambient = self.rng.uniform(21, 34)
        self.history = deque(maxlen=HISTORY)
        self.events = deque(maxlen=30)
        self.window = deque(maxlen=72)
        self.outside = deque(maxlen=5)
        self.clock = self.usage = self.services = 0
        self.fault = self.crossing = None
        self.loss = False
        self.wear = 0
        self.status = "Learning"
        self.raw = []
        self.invalidate()

    def invalidate(self):
        self.window.clear()
        self.outside.clear()
        self.state = {}
        self.persistent = False
        self.last_score = self.life = None
        self.reason = "Collecting 72 comparable readings."

    def operating_cycle(self):
        startup = (self.usage - 1) % self.shift == 0
        if startup:
            self.load = 1 - self.load
            self.ambient = self.rng.uniform(20.1, 34.9)
        return startup

    def sample(self, hour):
        if self.crossing is not None:
            return
        self.clock = hour
        self.usage += 1
        startup = self.operating_cycle()
        if self.fault is not None:
            self.wear += 1
        if self.loss:
            self.raw = [None] * len(self.signals)
            self.history.append([hour, self.usage, self.raw, "gap"])
            return
        self.raw = []
        for i, s in enumerate(self.signals):
            width = s["high"] - s["low"]
            center = s["low"] + (0.25 + 0.5 * self.load) * width
            baseline = s["high"] if startup else center
            # Independent noise and gradual, directional drift towards the
            # catalogue limit. Only the sensor readings reach the model.
            value = baseline + self.rng.uniform(-0.02, 0.02) * width
            if self.fault == i:
                fraction = min(1, self.wear / self.duration)
                value = value * (1 - fraction) + s["threshold"] * fraction
            elif self.code == "L01" and self.fault == 0 and i == 2:
                value += 0.1 * width * min(1, max(0, 2 * self.wear / self.duration - 1))
            self.raw.append(value)
        self.observe(hour, startup)

    def observe(self, hour, startup):
        """Build the inference window from observed values only, independent of the source."""
        centers, outside = [], []
        for i, (s, value) in enumerate(zip(self.signals, self.raw, strict=True)):
            width = s["high"] - s["low"]
            center = s["low"] + (0.25 + 0.5 * self.load) * width
            if (s["direction"] == "above" and value >= s["threshold"]) or (
                s["direction"] == "below" and value <= s["threshold"]
            ):
                self.crossing = i
            centers.append(center)
            outside.append(abs(value - center) > width * 0.25)
        self.history.append([hour, self.usage, self.raw, "startup" if startup else "steady"])
        if self.crossing is not None:
            self.invalidate()
        elif not startup:
            self.window.append([self.usage, *self.raw, *centers])
            self.outside.append(outside)
            if len(self.outside) == 5:
                counts = [sum(col) for col in zip(*self.outside)]
                if max(counts) >= 4 or (len(counts) == 3 and min(counts[0], counts[2]) >= 3):
                    self.persistent = True
                elif not any(counts):
                    self.persistent = False

    def ready(self, cadence):
        return (
            len(self.window) == 72
            and self.window[-1][0] == self.usage
            and self.usage - self.state.get("boundary", -cadence) >= cadence
        )

    def drift(self, channel):
        self.fault = channel
        self.wear = 0
        self.duration = round(self.shift * 14 * self.rng.uniform(0.86, 1.1))

    def condition(self):
        if self.crossing is not None:
            return "Limit"
        if self.loss:
            return "Offline"
        if self.state.get("review") or self.state.get("unknown"):
            return "Review"
        if self.state.get("known"):
            return "Warning"
        if self.persistent or self.state.get("candidate"):
            return "Watch"
        return "Healthy" if self.last_score is not None else "Learning"

    def describe(self):
        if self.crossing is not None:
            return (
                self.signals[self.crossing]["name"].capitalize()
                + " reached its limit. Unit stopped."
            )
        if self.loss:
            return "Sensor feed interrupted. Estimates suspended."
        if self.status == "Review":
            return self.reason
        driver = self.state.get("known") or self.state.get("candidate")
        if driver:
            s = self.signals[0 if driver == "primary_drift" else 1]
            direction = "rising" if s["direction"] == "above" else "falling"
            return f"{s['name'].capitalize()} {direction} · " + (
                "confirmed drift" if self.status == "Warning" else "awaiting confirmation"
            )
        if self.persistent:
            return "Persistent readings outside the expected range."
        if self.last_score is None:
            return f"Building a new baseline · {len(self.window)}/72 samples"
        return "No persistent anomaly detected."

    def summary(self):
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "status": self.status,
            "life": self.life,
            "usage": self.usage,
            "fault": self.fault,
            "offline": self.loss,
        }

    def detail(self):
        return dict(
            **self.summary(),
            profile=self.code,
            component=self.profile["component"],
            signals=self.signals,
            raw=self.raw,
            load="High" if self.load else "Low",
            ambient=round(self.ambient, 1),
            clock=self.clock,
            scoreAt=self.last_score,
            reason=self.reason if not (self.loss or self.crossing is not None) else self.describe(),
            message=self.describe(),
            samples=len(self.window),
            services=self.services,
            history=list(self.history),
            events=list(self.events),
        )


class MonitoredUnit(Unit):
    def __init__(self, code, number):
        super().__init__(code, number)
        self.order = None
        self.packet = None
        self.forecasts = deque(maxlen=120)
        self.assessments = deque(maxlen=100)
        self.evidence = None
        self.detected = None
        self.acknowledged = False
        self.incident = 0
        self.stage = "steady"
        self.previous_reading = None
        self.before = None
        self.repair_at = None

    def ingest(self, seq, frame):
        self.packet = frame
        self.clock = seq
        self.stage = frame["state"]
        self.usage = frame["operatingHours"]
        self.load = int(frame["load"] == "high")
        self.ambient = frame["ambientC"]
        if self.services != frame["serviceCycle"]:
            self.services = frame["serviceCycle"]
            self.invalidate()
            self.evidence = None
            self.crossing = self.detected = None
            self.repair_at = seq
            self.acknowledged = False
        if self.stage in ("maintenance", "stopped"):
            self.raw = [None] * len(self.signals)
            self.invalidate()
            self.history.append([seq, self.usage, self.raw, self.stage])
            return
        self.raw = [frame["readings"][s["name"]]["value"] for s in self.signals]
        self.previous_reading = list(self.raw)
        self.observe(seq, self.stage == "startup")

    def condition(self):
        if self.stage == "maintenance":
            return "Service"
        if self.stage == "stopped":
            return "Limit"
        return super().condition()

    def describe(self):
        if self.status == "Service":
            return "Unit isolated for simulated maintenance."
        if self.stage == "stopped" and self.crossing is None:
            return "Unit stopped at its operating limit."
        return super().describe()

    def primary(self):
        if self.crossing is not None:
            return self.crossing
        if self.detected is not None:
            return self.detected
        return 0

    def tile(self):
        index = self.primary()
        return {
            "id": self.id,
            "profile": self.code,
            "category": self.category,
            "name": self.name,
            "status": self.status,
            "ack": self.acknowledged,
            "sensor": index,
            "signal": self.signals[index]["name"],
            "value": self.raw[index],
            "unit": self.signals[index]["unit"],
            "life": self.life,
            "incident": self.incident,
        }

    def remember_assessment(self, seq):
        """Record only real estimator calls. A missing estimate breaks the history line."""
        driver = self.state["known"] or self.state["candidate"]
        slot = {"primary_drift": 0, "alternate_drift": 1}.get(driver)
        self.assessments.append([seq, self.services, self.life])
        if self.life is not None:
            self.forecasts.append([seq, *self.life])
        recent = list(self.window)[-5:]
        # Preserve the snapshot that led to the decision, even on intervening startup samples.
        self.evidence = {
            "hour": seq,
            "slot": slot,
            "mode": self.profile["modes"].get(driver) if self.state["known"] else None,
            "streak": self.state["streak"],
            "consistent": bool(driver and self.state["candidate"] == driver),
            "confirmedAt": self.state["confirmed_at"],
            "novel": self.state["unknown"],
            "review": self.state["review"],
            "readings": self.raw.copy(),
            "recent": [
                {
                    "mean": round(sum(row[i + 1] for row in recent) / len(recent), 3),
                    "outside": sum(
                        abs(row[i + 1] - row[i + 1 + len(self.signals)])
                        > (s["high"] - s["low"]) * 0.25
                        for row in recent
                    ),
                }
                for i, s in enumerate(self.signals)
            ],
        }

    def panel(self, cadence):
        details = self.detail()
        details.pop("fault")
        missing = 72 - len(self.window)
        paused = self.status in ("Limit", "Service")
        next_due = None
        if not paused and not missing and self.last_score is not None:
            next_due = max(1, self.state["boundary"] + cadence - self.usage)
        task = self.profile["corrective_action"]
        return {
            **details,
            **self.tile(),
            "order": self.order,
            "previous": self.previous_reading,
            "forecasts": list(self.forecasts),
            "analysis": {
                "state": "Paused" if paused else "Learning" if missing else "Running",
                "cadence": cadence,
                "nextEligibleIn": next_due,
                "samplesNeeded": missing,
                "evidence": self.evidence,
                "history": list(self.assessments),
            },
            "maintenance": {
                "inspection": self.profile["check"],
                "task": task["name"],
                "skill": task["skill"],
            },
            "before": self.before,
            "repairedAt": self.repair_at,
            "packet": self.packet,
            "stage": self.stage,
        }


class Monitor:
    def __init__(self, model):
        self.model = model
        self.units = {unit.id: unit for unit in fleet_units(MonitoredUnit)}
        self.log = deque(maxlen=100)
        self.seq = 0
        self.counter = 0
        self.order_number = 1030

    def record(self, u, kind, message):
        self.counter += 1
        event = {
            "number": self.counter,
            "id": u.id,
            "hour": self.seq,
            "kind": kind,
            "message": message,
        }
        self.log.appendleft(event)
        u.events.appendleft(event)

    def ingest(self, batch):
        if batch["sequence"] != self.seq + 1:
            raise ValueError("Out-of-order telemetry packet")
        self.seq += 1
        active = []
        for frame in batch["units"]:
            u = self.units[frame["unit"]]
            u.ingest(self.seq, frame)
            if u.stage in ("startup", "steady"):
                active.append(u)
        if self.seq >= 97:
            self.model.assess(active)
        for u in self.units.values():
            old = u.status
            u.status = u.condition()
            if u.last_score == self.seq:
                u.remember_assessment(self.seq)
            if u.status in FAULT_STATUSES:
                driver = u.state.get("known") or u.state.get("candidate")
                if driver:
                    u.detected = int(driver == "alternate_drift")
                if old not in FAULT_STATUSES:
                    u.incident += 1
                    u.acknowledged = False
            if old != u.status:
                if u.status == "Healthy":
                    u.detected = None
                    u.acknowledged = False
                    if u.repair_at and old == "Learning":
                        self.record(u, "Healthy", "The model reports normal readings after service")
                    elif old in FAULT_STATUSES:
                        self.record(u, "Healthy", "Readings returned to normal")
                elif u.status == "Learning" and old == "Service":
                    if u.order:
                        u.order = {**u.order, "status": "Verifying", "completed": self.seq}
                    self.record(u, "Learning", "Repair complete · collecting fresh readings")
                elif u.status != "Service":
                    self.record(u, u.status, u.describe())

    def start_job(self, u):
        if u.status == "Service":
            raise ValueError("This unit is already being serviced.")
        self.order_number += 1
        u.before = {
            "hour": self.seq,
            "values": u.previous_reading,
            "life": u.life,
            "sensor": u.primary(),
        }
        u.order = {
            "id": f"WO-{self.order_number}",
            "status": "In service",
            "opened": self.seq,
            "due": None,
            "automatic": False,
        }
        u.status = "Service"
        u.raw = [None] * len(u.signals)
        u.acknowledged = True
        u.invalidate()
        self.record(u, "Service", u.order["id"] + " · Technician started work")
