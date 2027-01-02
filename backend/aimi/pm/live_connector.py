"""A loopback-only bridge to the independent simulator. No Playback writes or clock changes."""

import json
import math
import threading
import time
from collections import OrderedDict
from http.client import HTTPConnection
from urllib.parse import urlencode

from aimi.core.errors import Problem
from aimi.pm import ingest
from aimi.pm.catalogue import stable
from aimi.pm.fixtures import HOUR, START

GROUP = {"AIR": "AIRCRAFT", "SEA": "VESSELS", "CNC": "FACTORY"}
CLOCK_GROUPS = {*GROUP.values(), "FLEET-NORTH", "FLEET-SOUTH"}


def group_for(key):
    prefix, _, number = key.partition("-")
    if prefix == "LND":
        return "FLEET-NORTH" if int(number) <= 5 else "FLEET-SOUTH"
    return GROUP[prefix]


def source(path, data=None, token=None):
    client = HTTPConnection("127.0.0.1", 19915, timeout=3)
    try:
        if data is None:
            client.request("GET", path)
        else:
            client.request(
                "POST", path, json.dumps(data), {"Content-Type": "application/json", "X-Run": token}
            )
        response = client.getresponse()
        if data is not None and response.status in (400, 403, 409):
            raise Problem(
                409, "VERSION_CONFLICT", "The live unit changed. Review its latest status."
            )
        if response.status != 200:
            raise OSError("Simulator unavailable")
        raw = response.read(5_000_001)
        if len(raw) > 5_000_000:
            raise ValueError("Invalid packet size")
        return json.loads(raw)
    finally:
        client.close()


class LiveFleet:
    """Build a separate identity map using the same deterministic IDs as the equipment catalogue."""

    def __init__(self, model):
        from .live_inference import Monitor

        self.monitor = Monitor(model)
        self.signals = {}
        self.identities = {}
        self.conditions = {
            stable("condition", "STANDARD_" + state.upper()): rule
            for state, rule in (
                ("startup", {"state": "startup"}),
                ("low", {"state": "steady", "load": "low"}),
                ("high", {"state": "steady", "load": "high"}),
            )
        }
        self.work = {}
        self.session = ""
        self.speed = 1
        self.received = ""
        self.rows = {}
        for key, u in self.monitor.units.items():
            component = key + ":" + u.code
            ids = {s["name"]: stable("channel", component, s["code"]) for s in u.signals}
            self.identities[key] = (stable("asset", key), stable("component", component), ids)
            for s in u.signals:
                self.signals[ids[s["name"]]] = Channel(s["unit"])

    def accept(self, packet):
        seq = packet["sequence"]
        frames = [dict(frame) for frame in packet["units"]]
        if (
            packet["source"] != "synthetic"
            or type(seq) is not int
            or seq != self.monitor.seq + 1
            or packet["hoursPerSample"] != 1
            or len(frames) != len(self.monitor.units)
            or {f["unit"] for f in frames} != self.monitor.units.keys()
        ):
            raise ValueError("Missing or duplicate device or hour")
        at = START + (seq - 1) * HOUR
        rows = []
        for f in frames:
            key = f["unit"]
            u = self.monitor.units[key]
            ids = self.identities[key][2]
            state = f["state"]
            if (
                u.code != f["profile"]
                or state not in ("steady", "startup", "maintenance", "stopped")
                or f["load"] not in ("low", "high")
                or not math.isfinite(f["ambientC"])
                or type(f["operatingHours"]) is not int
                or f["operatingHours"] < 0
                or type(f["serviceCycle"]) is not int
                or f["serviceCycle"] < 0
                or set(f["readings"]) != (set(ids) if state in ("steady", "startup") else set())
            ):
                raise ValueError("Sensor mapping changed")
            for name, reading in f["readings"].items():
                rows.append(
                    {
                        "component_signal_id": ids[name],
                        "observed_at": at,
                        "value": reading["value"],
                        "unit": reading["unit"],
                        "usage_reading": f["operatingHours"],
                        "context": {
                            "state": state,
                            "load": f["load"],
                            "ambient": f["ambientC"],
                            "environment": "standard",
                            "epoch": f["serviceCycle"] + 1,
                        },
                    }
                )
        accepted, problems = ingest.validate_rows(rows, self.signals, self.conditions, at)
        if problems:
            raise ValueError("Invalid signal or unit")
        self.rows = {r["component_signal_id"]: r for _, r in accepted}
        # Use the normalized values, keyed by signal ID, not the sender's position.
        for f in frames:
            ids = self.identities[f["unit"]][2]
            f["readings"] = {name: self.rows[sid] for name, sid in ids.items() if sid in self.rows}
        self.monitor.ingest({**packet, "units":frames})
        self.received = packet["receivedAt"]

    def consume(self, batch):
        packets = batch["packets"]
        if batch["replay"]:
            self.monitor.seq = packets[0]["sequence"] - 1
            self.session = batch["session"]
        if self.session != batch["session"]:
            raise ValueError("Simulator session changed")
        for packet in packets:
            self.accept(packet)
        if (
            self.monitor.seq != batch["sequence"]
            or batch["work"].keys() != self.monitor.units.keys()
            or batch["speed"] not in (1, 4)
        ):
            raise ValueError("Incomplete stream")
        self.work = batch["work"]
        self.speed = batch["speed"]

    def view(self, groups, selected):
        units = []
        for key, u in self.monitor.units.items():
            if group_for(key) not in groups:
                continue
            w = self.work[key]
            order = w["order"]
            workflow = w.get("workflow")
            units.append(
                {
                    "key": key,
                    "name": u.name,
                    "profile": u.code,
                    "status": u.status,
                    "life": u.life,
                    "job": w["manual"] if workflow else (order["status"] if order else None),
                    "workflow": workflow["stage"] if workflow else None,
                    "scenario": w.get("scenario"),
                    "ack": w["ack"],
                    "controlled": w["controlled"] is not None,
                    "can_inject": w["canInject"] and u.status == "Healthy",
                    "usage": u.usage,
                    "cycle": w["cycle"],
                    "incident": w["incident"],
                }
            )
        if not units:
            return {"status": "empty"}
        if selected is not None and not any(u["key"] == selected for u in units):
            raise Problem(404, "NOT_FOUND")
        key = selected or next((x["key"] for x in units if x["life"]), units[0]["key"])
        u = self.monitor.units[key]
        asset_id, cid, ids = self.identities[key]
        work = self.work[key]
        signals = []
        for s in u.signals:
            sid = ids[s["name"]]
            signals.append(
                {
                    "id": sid,
                    "name": s["name"],
                    "code": s["code"],
                    "unit": s["unit"],
                    "low": s["low"],
                    "high": s["high"],
                    "limit": s["threshold"],
                    "value": self.rows.get(sid, {}).get("value"),
                }
            )
        evidence = u.evidence
        return {
            "status": "online",
            "session": self.session,
            "hour": self.monitor.seq,
            "speed": self.speed,
            "received": self.received,
            "at": START + (self.monitor.seq - 1) * HOUR,
            "units": units,
            "detail": {
                "key": key,
                "asset_id": asset_id,
                "component_id": cid,
                "group": group_for(key),
                "signals": signals,
                "sensor": u.primary(),
                "samples": len(u.window),
                "last": u.last_score,
                "load": u.stage if u.stage != "steady" else ("high load" if u.load else "low load"),
                "message": u.describe(),
                "reason": u.reason if u.stage == "steady" else "",
                "history": [[r[0], *r[2]] for r in u.history],
                "predictions": [tuple(a) for a in u.assessments],
                "check": u.profile["check"],
                "task": u.profile["corrective_action"]["name"],
                "outside": evidence["recent"][u.primary()]["outside"] if evidence else None,
                "check_at": evidence["hour"] if evidence else None,
                "due": (work["order"] or {}).get("due"),
                "order": (work["order"] or {}).get("id"),
                "started": (work["controlled"] or {}).get("since"),
                "workflow": work.get("workflow"),
                "events": [
                    {"hour": e["hour"], "message": e["message"]} for e in list(u.events)[:5]
                ],
            },
        }


class Channel:
    def __init__(self, unit):
        self.unit = unit


class Connector:
    """A single consumer per application process, independent of browser poll frequency."""

    def __init__(self, transport=source):
        self.transport = transport
        self.lock = threading.RLock()
        self.io = threading.Lock()
        self.stop = threading.Event()
        self.thread = None
        self.fleet = None
        self.model = None
        self.status = "connecting"
        self.success = 0
        self.seen = OrderedDict()

    def pull(self):
        from threadpoolctl import threadpool_limits

        from .live_inference import Playback

        fleet = self.fleet
        query = urlencode(
            {"session": fleet.session if fleet else "", "after": fleet.monitor.seq if fleet else 0}
        )
        batch = self.transport("/api/stream?" + query)
        if self.model is None:
            self.model = Playback()
        if batch["replay"]:
            fleet = LiveFleet(self.model)
        if not fleet:
            raise ValueError("No baseline")
        with threadpool_limits(limits=1, user_api="openmp"):
            if fleet is self.fleet:
                with self.lock:
                    fleet.consume(batch)
            else:
                fleet.consume(batch)
        with self.lock:
            self.fleet = fleet
            if batch["packets"]:
                self.success = time.monotonic()
            self.status = "online"

    def run(self):
        while not self.stop.is_set():
            try:
                with self.io:
                    self.pull()
            except OSError, TimeoutError:
                self.status = "offline"
            except Exception:  # noqa: BLE001 - a bad stream must not take down the API
                # Rebuild from bounded history instead of trusting a partial window.
                with self.lock:
                    self.fleet = None
                    self.status = "invalid"
            self.stop.wait(0.45 if self.status == "online" else 2)

    def read(self, groups, selected):
        with self.lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self.run, name="live-fleet", daemon=True)
                self.thread.start()
            if self.status != "online" or not self.fleet:
                return {"status": self.status}
            if time.monotonic() - self.success > 5:
                return {"status": "offline"}
            return self.fleet.view(groups, selected)

    def send(self, body, identity):
        payload = body.model_dump()
        with self.io:
            if identity in self.seen:
                if self.seen[identity] != payload:
                    raise Problem(409, "IDEMPOTENCY_MISMATCH")
                return
            f = self.fleet
            if not f or self.status != "online" or time.monotonic() - self.success > 5:
                raise Problem(
                    409, "INVALID_TRANSITION", "Live feed disconnected. Wait for new readings."
                )
            if f.session != body.session or body.id not in f.work:
                raise Problem(409, "VERSION_CONFLICT")
            try:
                info = self.transport("/api/info")
                if info["app"] != "aimi-local-fleet-simulator-v1":
                    raise ValueError
                self.transport("/api/control", payload, info["run"])
                self.seen[identity] = payload
                if len(self.seen) > 256:
                    self.seen.popitem(last=False)
                self.pull()
            except (OSError, ValueError, KeyError) as exc:
                self.status = "offline"
                raise Problem(
                    409, "INVALID_TRANSITION", "Reconnect and check the latest unit status."
                ) from exc
