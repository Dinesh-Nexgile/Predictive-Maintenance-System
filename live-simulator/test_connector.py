"""Integration checks for the isolated bridge. Never connect to the running demo."""

import time
import unittest
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

from aimi.core.errors import Problem
from aimi.pm.live import LivePlan, LiveStatus, LiveWork
from aimi.pm.live_connector import Connector, LiveFleet
from engine import Playback
from operations import DEMO_STOP_UNIT, LiveOperations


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

    def send(self, cmd, key="CNC-07"):
        u = self.bridge.fleet.work[key]
        kind = LiveWork if cmd in ("start", "complete") else LivePlan
        body = kind(
            command=cmd,
            id=key,
            incident=u["incident"],
            cycle=u["cycle"],
            session=self.bridge.fleet.session,
        )
        self.bridge.send(body, ("actor", cmd))
        return body

    def test_sensor_mapping_access_and_continuity(self):
        f = self.bridge.fleet
        self.assertEqual((len(f.identities), len(f.signals)), (40, 90))
        self.assertEqual(len(f.rows), 88)
        self.assertEqual(len({x[0] for x in f.identities.values()}), 40)
        self.assertEqual(len({x[1] for x in f.identities.values()}), 40)
        info = LiveStatus.model_validate(f.view({"FACTORY"}, "CNC-07"))
        self.assertEqual(len(info.units), 10)
        self.assertEqual(info.detail.signals[0].value, self.sim.monitor.units["CNC-07"].raw[0])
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
        target = self.bridge.fleet.monitor.units["CNC-07"]
        body = self.send("primary")
        self.assertIsNone(target.life)
        self.assertEqual(target.status, "Healthy")
        self.assertTrue(self.bridge.fleet.work[target.id]["controlled"])
        self.bridge.send(body, ("actor", "primary"))
        with self.assertRaises(Problem):
            self.bridge.send(body.model_copy(update={"command": "alternate"}), ("actor", "primary"))
        self.send("fast")
        self.assertEqual(self.bridge.fleet.speed, 4)
        self.advance(22)
        self.assertIsNotNone(target.life)
        self.assertEqual(target.status, "Warning")
        self.send("ack")
        self.send("assign")
        self.send("start")
        self.advance(10)
        self.assertEqual(target.status, "Service")
        self.assertIsNone(target.life)
        self.send("complete")
        self.advance(1)
        self.assertEqual((target.services, target.status), (1, "Learning"))
        self.advance(90)
        self.assertEqual(target.status, "Healthy")
        self.assertEqual(self.bridge.fleet.work[target.id]["order"]["status"], "Verified")
        self.assertIsNone(self.bridge.fleet.work[target.id]["controlled"])
        with self.assertRaises(ValueError):
            self.sim.control(body.model_dump())
        self.send("normal")
        self.assertEqual(self.bridge.fleet.speed, 1)

    def test_simulated_crew_and_buffer_replay(self):
        key = "LND-05"
        self.send("ack", key)
        self.send("repair", key)
        self.advance(8)
        f = self.bridge.fleet
        self.assertEqual(f.monitor.units[key].status, "Learning")
        self.advance(94)
        self.assertEqual(f.monitor.units[key].status, "Healthy")
        replacement = LiveFleet(self.model)
        packet = self.sim.stream("", 0)
        self.assertEqual(len(packet["packets"]), 192)
        replacement.consume(packet)
        self.assertEqual(replacement.monitor.seq, self.sim.feed.seq)
        self.assertEqual(replacement.monitor.units[key].status, "Healthy")
        self.assertEqual(replacement.identities, f.identities)

    def test_demo_stop_survives_replay_until_repaired(self):
        key = DEMO_STOP_UNIT
        stopped = self.bridge.fleet.monitor.units[key]
        self.assertEqual((stopped.status, stopped.crossing), ("Limit", 0))
        self.assertIn("Warning", {u.status for u in self.bridge.fleet.monitor.units.values()})
        self.assertIn("Healthy", {u.status for u in self.bridge.fleet.monitor.units.values()})

        self.advance(192)
        replacement = LiveFleet(self.model)
        replacement.consume(self.sim.stream("", 0))
        self.assertIsNone(replacement.monitor.units[key].crossing)
        self.assertEqual(replacement.monitor.units[key].status, "Limit")
        self.assertIn(key, self.sim.controlled)

        self.advance(1)
        self.send("ack", key)
        self.send("repair", key)
        self.advance(100)
        self.assertEqual(stopped.status, "Healthy")
        self.assertEqual(self.bridge.fleet.work[key]["order"]["status"], "Verified")
        self.assertNotIn(key, self.sim.controlled)


if __name__ == "__main__":
    unittest.main(verbosity=2)
