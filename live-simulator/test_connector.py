"""Integration checks for the isolated bridge. Never connect to the running demo."""

import time
import unittest
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

from aimi.core.errors import Problem
from aimi.pm.live import LivePlan, LiveStatus, LiveWork
from aimi.pm.live_connector import Connector, LiveFleet
from engine import Playback
from operations import HOURS_AFTER_RELEASE, LiveOperations


class ConnectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = Playback()

    def setUp(self):
        self.sim = LiveOperations(self.model)
        self.bridge = Connector(self.transport)
        self.bridge.model = self.model
        self.bridge.pull()

    def transport(self, path, payload=None, token=None):
        if path == "/api/info":
            return {"app": "aimi-local-fleet-simulator-v1", "run": "test-run"}
        if path == "/api/control":
            self.assertEqual(token, "test-run")
            self.sim.control(payload)
            return {"ok": True}
        query = parse_qs(urlsplit(path).query)
        return self.sim.stream(query.get("session", [""])[0], int(query["after"][0]))

    def advance(self, count):
        for _ in range(count):
            self.sim.step(time.time())
        self.bridge.pull()

    def send(self, cmd, key="CNC-05", **details):
        u = self.bridge.fleet.work[key]
        kind = LiveWork if cmd in ("start", "complete") else LivePlan
        body = kind(
            command=cmd,
            id=key,
            incident=u["incident"],
            cycle=u["cycle"],
            session=self.bridge.fleet.session,
            **details,
        )
        self.bridge.send(body, (key, cmd, u["incident"], u["cycle"]))
        return body

    def test_sensor_mapping_access_and_continuity(self):
        f = self.bridge.fleet
        self.assertEqual((len(f.identities), len(f.signals)), (40, 83))
        self.assertEqual(len({x[0] for x in f.identities.values()}), 40)
        self.assertEqual(len({x[1] for x in f.identities.values()}), 40)
        info = LiveStatus.model_validate(f.view({"FACTORY"}, "CNC-06"))
        self.assertEqual(len(info.units), 10)
        self.assertEqual({unit.scenario for unit in info.units}, {"baseline", "gradual", "recurring"})
        self.assertEqual(info.detail.signals[0].value, self.sim.monitor.units["CNC-06"].raw[0])
        motor = LiveStatus.model_validate(f.view({"FACTORY"}, "CNC-01"))
        self.assertEqual([s.name for s in motor.detail.signals], ["current", "temperature"])
        self.assertEqual([s.name for s in info.detail.signals], ["vibration", "temperature"])
        self.assertNotEqual(motor.detail.component_id, info.detail.component_id)
        with self.assertRaises(Problem):
            f.view({"FACTORY"}, "AIR-01")
        self.advance(4)
        self.assertEqual(f.monitor.seq, self.sim.feed.seq)
        packet = deepcopy(self.sim.packet)
        with self.assertRaises(ValueError):
            f.accept(packet)
        packet["sequence"] += 1
        frame = packet["units"][0]
        next(iter(frame["readings"].values()))["unit"] = "bad"
        with self.assertRaises(ValueError):
            f.accept(packet)
        self.assertEqual(f.monitor.seq, self.sim.feed.seq)
        old_session = f.session
        self.sim = LiveOperations(self.model)
        self.bridge.pull()
        self.assertNotEqual(old_session, self.bridge.fleet.session)
        self.assertEqual(self.bridge.fleet.identities, f.identities)
        self.assertEqual(self.bridge.fleet.monitor.seq, self.sim.feed.seq)

    def test_controlled_demo_assignment_and_recovery(self):
        target = self.bridge.fleet.monitor.units["CNC-05"]
        body = self.send("primary")
        self.assertIsNone(target.life)
        self.assertEqual(target.status, "Healthy")
        self.assertTrue(self.bridge.fleet.work[target.id]["controlled"])
        identity = (body.id, "primary", body.incident, body.cycle)
        self.bridge.send(body, identity)
        with self.assertRaises(Problem):
            self.bridge.send(body.model_copy(update={"command": "alternate"}), identity)
        self.send("fast")
        self.assertEqual(self.bridge.fleet.speed, 4)
        self.advance(22)
        self.assertIsNotNone(target.life)
        self.assertEqual(target.status, "Warning")
        finding = self.bridge.fleet.view({"FACTORY"}, target.id)["detail"]["workflow"]
        self.assertEqual(finding["stage"], "review")
        self.assertEqual(finding["inspection"]["signal"], target.signals[0]["name"])
        self.assertIsNone(target.order)
        self.send("watch")
        self.send("recheck")
        self.advance(8)
        self.assertEqual(self.sim.cases[target.id].stage, "review")
        self.send("assign", assignment={"task": "repair", "priority": "high", "due_in": 8})
        self.assertEqual(self.sim.cases[target.id].due_at, self.sim.feed.seq + 8)
        self.send("start")
        self.advance(10)
        self.assertEqual(target.status, "Service")
        self.assertIsNone(target.life)
        report = {
            "finding": "confirmed", "notes": "Wear confirmed and the component was serviced.",
            "repaired": True, "check": "passed",
        }
        self.send("complete", report=report)
        submitted = self.bridge.fleet.view({"FACTORY"}, target.id)["detail"]
        self.assertEqual(submitted["workflow"]["stage"], "verifying")
        self.assertEqual(submitted["workflow"]["report"], report)
        self.advance(1)
        self.assertEqual((target.services, target.status), (1, "Learning"))
        self.advance(90)
        self.assertEqual(target.status, "Healthy")
        self.assertEqual(self.sim.cases[target.id].stage, "ready")
        self.assertEqual(self.bridge.fleet.work[target.id]["order"]["status"], "Awaiting planner release")
        self.send("release")
        self.assertEqual(self.sim.cases[target.id].stage, "released")
        released = self.bridge.fleet.view({"FACTORY"}, target.id)["detail"]
        self.assertEqual(released["order"], submitted["order"])
        self.assertEqual(released["workflow"]["report"], report)
        self.assertFalse(self.sim.can_inject(self.sim.monitor.units[target.id]))
        self.assertNotIn(target.id, self.sim.feed.wear_due)
        self.assertIsNone(self.bridge.fleet.work[target.id]["controlled"])
        with self.assertRaises(ValueError):
            self.sim.control(body.model_dump())
        self.send("normal")
        self.assertEqual(self.bridge.fleet.speed, 1)

    def test_failed_technician_check_and_buffer_replay(self):
        key = "LND-05"
        self.send("assign", key, assignment={"task": "inspection", "priority": "high", "due_in": 4})
        self.send("start", key)
        self.send("complete", key, report={
            "finding": "different", "notes": "The pressure check also failed.",
            "repaired": False, "check": "failed",
        })
        self.advance(8)
        f = self.bridge.fleet
        self.assertEqual(f.monitor.units[key].status, "Service")
        self.assertEqual(self.sim.cases[key].stage, "follow_up")
        self.advance(94)
        replacement = LiveFleet(self.model)
        packet = self.sim.stream("", 0)
        self.assertEqual(len(packet["packets"]), 192)
        replacement.consume(packet)
        self.assertEqual(replacement.monitor.seq, self.sim.feed.seq)
        self.assertEqual(replacement.monitor.units[key].status, "Service")
        case = replacement.view({"FLEET-NORTH"}, key)["detail"]["workflow"]
        self.assertEqual(case["stage"], "follow_up")
        self.assertEqual(case["report"]["finding"], "different")
        self.assertEqual(replacement.identities, f.identities)

    def test_no_fault_report_does_not_clear_an_unrepaired_fault(self):
        key = "LND-05"
        device = self.sim.feed.devices[key]
        self.assertIsNotNone(device.fault)
        self.send("assign", key, assignment={"task": "inspection", "priority": "high", "due_in": 24})
        self.send("start", key)
        self.send("complete", key, report={
            "finding": "no_fault", "notes": "Visual inspection found no fault.",
            "repaired": False, "check": "passed",
        })
        self.advance(105)
        self.assertIsNotNone(device.fault)
        self.assertEqual(self.sim.cases[key].stage, "follow_up")
        case = self.bridge.fleet.view({"FLEET-NORTH"}, key)["detail"]["workflow"]
        self.assertEqual(case["report"]["finding"], "no_fault")
        self.assertIn("Fresh readings triggered another finding", case["decision"])

    def test_recurring_demo_reopens_after_two_healthy_runs(self):
        key = "CNC-06"
        self.assertEqual(self.bridge.fleet.monitor.units[key].status, "Warning")
        order_ids = []
        for cycle in (1, 2):
            self.assertEqual(self.sim.cases[key].stage, "review")
            self.assertIsNone(self.bridge.fleet.work[key]["order"])
            self.send("assign", key, assignment={"task": "repair", "priority": "urgent", "due_in": 4})
            self.send("start", key)
            order_ids.append(self.bridge.fleet.work[key]["order"]["id"])
            self.send("complete", key, report={
                "finding": "confirmed", "notes": "Spindle fault repaired and runout check passed.",
                "repaired": True, "check": "passed",
            })
            self.advance(100)
            self.assertEqual(self.sim.cases[key].stage, "ready")
            self.send("release", key)
            self.assertEqual(self.bridge.fleet.work[key]["order"]["status"], "Released")
            self.advance(HOURS_AFTER_RELEASE)
            self.assertEqual(self.bridge.fleet.work[key]["cycle"], cycle)
            self.assertEqual(self.bridge.fleet.monitor.units[key].status, "Healthy")
            self.assertIsNone(self.sim.feed.devices[key].fault)
            self.advance(1)
            self.assertEqual(self.sim.feed.devices[key].fault, 0)
            self.advance(44)
            self.assertEqual(self.sim.cases[key].stage, "review")
            self.assertIsNone(self.sim.cases[key].report)
        self.assertNotEqual(*order_ids)
        self.assertFalse(self.sim.cases.keys() & {"AIR-01", "SEA-04", "LND-01", "CNC-01"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
