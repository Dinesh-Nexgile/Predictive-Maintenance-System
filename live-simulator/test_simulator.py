"""End-to-end checks against the registered Playback bundle, never the demo database."""

import json
import threading
import time
import unittest
from collections import Counter
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from aimi.ml import scoring
from engine import HISTORY, SCENARIOS, TYPES, Fleet, Playback, features
from operations import LiveOperations
from server import Handler, Simulation, ThreadingHTTPServer


class FleetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = Playback()

    def setUp(self):
        self.fleet = Fleet(self.model)

    def test_reference_run(self):
        self.assertEqual(Counter(u.code for u in self.fleet.units.values()), {c: 10 for c in TYPES})
        self.assertEqual(len(self.fleet.units), 40)
        for key, unit in self.fleet.units.items():
            self.assertEqual(unit.status, "Warning" if key in SCENARIOS else "Healthy")
            self.assertEqual(unit.detail()["profile"], unit.code)
            self.assertEqual(len(unit.window), 72)
            if key in SCENARIOS:
                low, point, high = unit.life
                self.assertTrue(0 <= low <= point <= high)
                self.assertEqual(
                    unit.state["known"], ["primary_drift", "alternate_drift"][unit.fault]
                )
            else:
                self.assertIsNone(unit.life)
        self.assertNotEqual(self.fleet.units["AIR-02"].raw, self.fleet.units["AIR-03"].raw)
        json.dumps(self.fleet.snapshot("LND-05"), allow_nan=False)

    def test_invalid_remaining_life_preserves_detection_and_feed(self):
        live = LiveOperations(self.model)
        unit = live.monitor.units["LND-05"]
        self.assertEqual(unit.status, "Warning")
        self.assertIsNotNone(unit.life)
        model_scores = scoring.model_scores

        def score_with_negative_life(models, features):
            results = model_scores(models, features)
            results["point"].fill(-1)
            return results

        start = live.feed.seq
        with patch.object(scoring, "model_scores", side_effect=score_with_negative_life):
            for _ in range(2 * self.model.cadence):
                live.step(time.time())
        batch = live.stream(live.session, start)
        self.assertEqual(batch["sequence"], start + 2 * self.model.cadence)
        self.assertEqual(unit.status, "Warning")
        self.assertIsNone(unit.life)
        self.assertIn("invalid remaining-life estimate", unit.reason)

    def test_injected_fault_is_measured_not_assumed(self):
        fleet = self.fleet
        target = fleet.units["LND-02"]
        other = fleet.units["LND-03"]
        control = Fleet(self.model)
        fleet.action(target.id, "primary")
        self.assertEqual(target.status, "Healthy")
        self.assertIsNone(target.life)
        fleet.advance(24)
        control.advance(24)
        self.assertEqual(target.status, "Warning")
        self.assertEqual(target.state["known"], "primary_drift")
        self.assertIsNotNone(target.life)
        self.assertEqual(control.units[other.id].detail(), other.detail())
        with patch.object(features, "unsupported", return_value="usage"):
            fleet.advance(4)
        self.assertIsNone(target.life)
        self.assertIn("outside", target.reason)

    def test_sensor_loss_and_recovery(self):
        unit = self.fleet.units["CNC-02"]
        self.fleet.action(unit.id, "disconnect")
        self.assertIsNone(unit.life)
        self.assertEqual(unit.status, "Offline")
        self.assertTrue(all(v is None for v in unit.raw))
        self.fleet.advance(4)
        self.fleet.action(unit.id, "restore")
        self.fleet.advance(70)
        self.assertIsNone(unit.last_score)
        self.assertIsNone(unit.life)
        self.fleet.advance(22)
        self.assertIsNotNone(unit.last_score)
        self.assertEqual(unit.status, "Warning")

    def test_stopped_unit_and_new_epoch(self):
        unit = self.fleet.units["AIR-01"]
        self.fleet.advance(50)
        self.assertEqual(unit.status, "Limit")
        self.assertIsNone(unit.life)
        frozen = unit.detail()
        self.fleet.advance(2)
        self.assertEqual(unit.detail(), frozen)
        self.fleet.action(unit.id, "service")
        self.assertEqual(unit.status, "Learning")
        self.assertIsNone(unit.life)
        self.assertEqual(unit.usage, 0)
        self.fleet.advance(106)
        self.assertEqual(unit.status, "Healthy")
        self.assertIsNone(unit.life)
        self.assertTrue(any(e["kind"] == "Service" for e in unit.events))
        self.assertEqual(len(unit.history), HISTORY)

    def test_continuous_feed_and_measured_recovery(self):
        live = LiveOperations(self.model)
        packet = live.packet
        self.assertEqual(len(packet["units"]), 40)
        self.assertTrue(all("fault" not in item and "life" not in item for item in packet["units"]))
        self.assertEqual(packet["source"], "synthetic")
        u = live.monitor.units["LND-05"]
        other = live.monitor.units["LND-06"]
        peer_usage = other.usage
        self.assertEqual(u.status, "Warning")
        self.assertIsNotNone(u.life)
        self.assertEqual(other.status, "Healthy")
        selected = live.snapshot(u.id)["selected"]
        analysis = selected["analysis"]
        self.assertEqual(analysis["state"], "Running")
        self.assertEqual(analysis["evidence"]["hour"], u.last_score)
        self.assertGreaterEqual(analysis["evidence"]["streak"], 3)
        self.assertEqual(analysis["history"][-1], [u.last_score, 0, u.life])
        self.assertEqual(analysis["evidence"]["slot"], 0)
        self.assertEqual(analysis["cadence"], self.model.cadence)
        self.assertTrue(selected["maintenance"]["inspection"])
        self.assertIsNone(live.snapshot(other.id)["selected"]["analysis"]["history"][-1][2])
        with self.assertRaises(ValueError):
            live.action(u.id, "repair", u.incident)
        with self.assertRaises(ValueError):
            live.action(u.id, "ack", u.incident + 1)
        live.action(u.id, "ack", u.incident)
        live.action(u.id, "repair", u.incident)
        self.assertIsNone(u.life)
        self.assertEqual(u.status, "Service")
        paused = live.snapshot(u.id)["selected"]["analysis"]
        self.assertEqual(paused["state"], "Paused")
        self.assertIsNone(paused["nextEligibleIn"])
        for i in range(1, 105):
            live.step(1770000000 + i)
            if i == 1:
                self.assertEqual(u.packet["readings"], {})
            if i == 6:
                self.assertEqual(u.status, "Learning")
                self.assertTrue(u.packet["readings"])
                self.assertEqual(u.services, 1)
                learning = live.snapshot(u.id)["selected"]["analysis"]
                self.assertEqual(learning["samplesNeeded"], 72)
                self.assertIsNone(learning["evidence"])
                self.assertEqual(learning["history"], analysis["history"])
            if i == 18:
                self.assertIsNone(u.life)
                self.assertEqual(live.monitor.units["CNC-02"].status, "Warning")
        self.assertEqual(u.order["status"], "Verified")
        recovery = live.snapshot(u.id)["selected"]["analysis"]
        self.assertEqual(recovery["state"], "Running")
        self.assertEqual(recovery["history"][-1], [u.last_score, 1, None])
        self.assertGreater(recovery["evidence"]["hour"], u.order["completed"])
        self.assertEqual(u.status, "Healthy")
        self.assertEqual(len(u.window), 72)
        self.assertEqual(other.usage, peer_usage + 104)
        self.assertGreater(u.before["values"][0], u.raw[0])
        self.assertEqual(live.packet["sequence"], packet["sequence"] + 104)
        json.dumps(live.snapshot(u.id), allow_nan=False)

    def test_assessments_follow_steady_windows_and_withhold_unsupported_life(self):
        live = LiveOperations(self.model)
        u = live.monitor.units["SEA-03"]
        previous = u.last_score
        with patch.object(features, "unsupported", return_value="usage"):
            for tick in range(1, 7):
                live.step(1770000000 + tick)
                analysis = live.snapshot(u.id)["selected"]["analysis"]
                if u.last_score != previous:
                    self.assertGreaterEqual(u.last_score - previous, self.model.cadence)
                    self.assertEqual(u.stage, "steady")
                    self.assertEqual(analysis["nextEligibleIn"], self.model.cadence)
                    self.assertEqual(analysis["evidence"]["readings"], u.raw)
                    self.assertEqual(analysis["history"][-1], [u.last_score, 0, None])
                    self.assertIn("outside", u.reason)
                    break
            else:
                self.fail("No eligible assessment observed")

    def test_http_controls_and_access(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.authority = "127.0.0.1:" + str(server.server_port)
            server.origin = "http://" + server.authority
            server.sim = Simulation()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(server.origin + "/api/fleet", timeout=5) as response:
                    summary = json.load(response)
                self.assertEqual(len(summary["units"]), 40)
                self.assertNotIn("run", summary)
                with urlopen(server.origin + "/api/units/SEA-01", timeout=5) as response:
                    initial = json.load(response)
                url = server.origin + "/api/control"
                cmd = b'{"command":"advance","id":"SEA-01"}'
                headers = {"Content-Type": "application/json"}
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(url, cmd, headers), timeout=5)
                self.assertEqual(error.exception.code, 403)
                error.exception.close()
                headers["X-Run"] = initial["run"]
                with self.assertRaises(HTTPError) as error:
                    urlopen(
                        Request(url, cmd, {**headers, "Origin": "https://example.org"}), timeout=5
                    )
                self.assertEqual(error.exception.code, 403)
                error.exception.close()
                with urlopen(Request(url, cmd, headers), timeout=5) as response:
                    after = json.load(response)
                self.assertEqual(initial["hour"] + 24, after["hour"])
            finally:
                server.shutdown()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
