"""Loopback-only web interface to the independent demo fleet."""

import argparse
import json
import secrets
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 19915
APP = "aimi-local-fleet-simulator-v1"
FRONTEND = HERE.parent / "frontend"
STATIC = {
    # Reuse only the signed-in application's public theme and its exact local assets.
    "/theme/styles.css": ("text/css; charset=utf-8", FRONTEND / "src/styles.css"),
    "/theme/workspace-theme.css": ("text/css; charset=utf-8", FRONTEND / "src/workspace-theme.css"),
    "/theme/field-theme.css": ("text/css; charset=utf-8", FRONTEND / "src/field-theme.css"),
    "/theme/workspace.css": ("text/css; charset=utf-8", FRONTEND / "src/app/core/workspace.css"),
    "/fonts/ibm-plex-sans-latin-wght-normal.woff2": (
        "font/woff2",
        FRONTEND / "public/fonts/ibm-plex-sans-latin-wght-normal.woff2",
    ),
    **{
        "/" + name: ("image/svg+xml", FRONTEND / "public" / name)
        for name in ("aimi.svg", "field-chevron.svg", "field-chevron-up.svg", "field-calendar.svg")
    },
    "/": ("text/html; charset=utf-8", HERE / "monitor.html"),
    "/lab": ("text/html; charset=utf-8", HERE / "index.html"),
    "/monitor.js": ("text/javascript; charset=utf-8", HERE / "monitor.js"),
    "/monitor.css": ("text/css; charset=utf-8", HERE / "monitor.css"),
    "/assets.webp": ("image/webp", HERE.parent / "frontend/public/category-equipment.webp"),
    "/app.js": ("text/javascript; charset=utf-8", HERE / "app.js"),
    "/style.css": ("text/css; charset=utf-8", HERE / "style.css"),
    "/plex.woff2": (
        "font/woff2",
        HERE.parent / "frontend/public/fonts/ibm-plex-sans-latin-wght-normal.woff2",
    ),
}


class Simulation:
    def __init__(self):
        from engine import Fleet

        self.fleet = Fleet()
        self.lock = threading.RLock()
        self.stopped = threading.Event()
        self.interval = 5
        self.paused = False
        self.next_tick = None
        self.error = None
        self.version = 0
        self.token = secrets.token_urlsafe(24)

    def run(self):
        from engine import TICK_HOURS

        while not self.stopped.wait(0.1):
            with self.lock:
                if (
                    self.paused
                    or self.error
                    or self.next_tick is None
                    or time.monotonic() < self.next_tick
                ):
                    continue
                try:
                    self.fleet.advance(TICK_HOURS)
                    self.version += 1
                    self.next_tick = time.monotonic() + self.interval
                except Exception:  # noqa: BLE001 - halt the clock on any estimator failure
                    traceback.print_exc()
                    self.error = (
                        "Scoring stopped. Restart the simulator to reload the verified models."
                    )

    def snapshot(self, key, version=None):
        with self.lock:
            if self.next_tick is None:
                self.next_tick = time.monotonic() + self.interval
            if self.error:
                return {"error": self.error}
            if key not in self.fleet.units:
                raise KeyError(key)
            if version == str(self.version):
                return None
            return dict(
                **self.fleet.snapshot(key),
                paused=self.paused,
                interval=self.interval,
                version=self.version,
                run=self.token,
            )

    def command(self, cmd, key):
        from engine import Fleet

        with self.lock:
            if key not in self.fleet.units:
                raise KeyError(key)
            if self.error:
                raise ValueError(self.error)
            if cmd in ("pause", "play"):
                self.paused = cmd == "pause"
            elif cmd == "advance":
                self.fleet.advance(24)
            elif cmd == "reset":
                self.fleet = Fleet(self.fleet.model)
                self.paused = False
                self.interval = 5
            elif cmd in ("speed1", "speed5", "speed10"):
                self.interval = int(cmd[5:])
            else:
                self.fleet.action(key, cmd)
            if cmd in ("play", "advance", "reset") or cmd.startswith("speed"):
                self.next_tick = time.monotonic() + self.interval
            self.version += 1
            return self.snapshot(key)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, obj=None, mime="application/json; charset=utf-8"):
        if obj is None:
            body = b""
        elif isinstance(obj, bytes):
            body = obj
        else:
            body = json.dumps(
                obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError, ConnectionResetError, ConnectionAbortedError:
            pass

    def trusted(self):
        return (
            self.headers.get("Host") == self.server.authority
            and self.headers.get("Origin", self.server.origin) == self.server.origin
        )

    def do_GET(self):
        if not self.trusted():
            return self.send(403)
        path = urlsplit(self.path).path
        sim = self.server.sim
        if path in STATIC:
            mime, file = STATIC[path]
            return self.send(200, file.read_bytes(), mime)
        if path == "/api/info":
            return self.send(200, {"app": APP, "run": sim.token})
        if path == "/api/stream":
            query = parse_qs(urlsplit(self.path).query)
            try:
                data = self.server.live.stream(
                    query.get("session", [""])[0], int(query.get("after", ["0"])[0])
                )
            except ValueError:
                return self.send(503, {"error": "Telemetry unavailable."})
            return self.send(200, data)
        if path == "/api/telemetry":
            live = self.server.live
            if live.error:
                return self.send(503, {"error": live.error})
            return self.send(200, live.packet)
        if path.startswith("/api/monitor/"):
            key = path.split("/")[-1]
            live = self.server.live
            if key == "priority":
                with live.lock:
                    # Start each visit on a current alert, even after a long unattended run.
                    unit = min(
                        live.monitor.units.values(),
                        key=lambda u: (
                            0
                            if u.life and u.status == "Warning"
                            else 1
                            if u.status in ("Warning", "Watch", "Review")
                            else 2
                            if u.status == "Limit"
                            else 3,
                            u.acknowledged,
                            u.life[1] if u.life else 0,
                        ),
                    )
                    key = unit.id
            if key not in live.monitor.units:
                return self.send(404)
            return self.send(200, {**live.snapshot(key), "run": sim.token})
        if path == "/api/fleet":
            with sim.lock:
                summary = {
                    k: v for k, v in sim.snapshot("AIR-01").items() if k not in ("selected", "run")
                }
            return self.send(200, summary)
        if path.startswith("/api/units/"):
            key = path.split("/")[-1]
            try:
                version = (
                    self.headers.get("X-Version")
                    if self.headers.get("X-Run") == sim.token
                    else None
                )
                result = sim.snapshot(key, version)
                return self.send(204 if result is None else 200, result)
            except KeyError:
                pass
        self.send(404, {"error": "Unknown unit or page."})

    def do_POST(self):
        sim = self.server.sim
        if not self.trusted() or self.headers.get("X-Run") != sim.token:
            return self.send(403, {"error": "Session expired. Refresh the dashboard."})
        if self.path != "/api/control":
            return self.send(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 512 or self.headers.get_content_type() != "application/json":
                return self.send(400)
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict) or not isinstance(payload.get("command"), str):
                return self.send(400)
            cmd = payload["command"]
            if cmd == "stop":
                self.send(200, {"stopped": True})
                sim.stopped.set()
                self.server.shutdown()
                return
            if not isinstance(payload.get("id"), str):
                return self.send(400)
            if "session" in payload:
                self.server.live.control(payload)
                if payload.get("snapshot") is True:
                    return self.send(
                        200, {**self.server.live.snapshot(payload["id"]), "run": sim.token}
                    )
                return self.send(200, {"ok": True})
            if cmd in ("ack", "repair"):
                live = self.server.live
                live.action(payload["id"], cmd, payload.get("incident"))
                return self.send(200, {**live.snapshot(payload["id"]), "run": sim.token})
            self.send(200, sim.command(cmd, payload["id"]))
        except ValueError, KeyError:
            self.send(400, {"error": "Action unavailable. Check the current unit status."})


def main():
    parser = argparse.ArgumentParser(description="Run the independent synthetic fleet.")
    parser.add_argument("--open", action="store_true", help="Open the dashboard in a browser")
    parser.add_argument("--stop", action="store_true", help="Stop this simulator only")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    address = f"{HOST}:{args.port}"
    origin = "http://" + address
    if args.stop or args.open:
        try:
            with urlopen(origin + "/api/info", timeout=2) as response:
                info = json.load(response)
            if info.get("app") != APP:
                raise SystemExit("That port is occupied by another application.")
            if args.stop:
                request = Request(
                    origin + "/api/control",
                    b'{"command":"stop"}',
                    {"Content-Type": "application/json", "X-Run": info["run"]},
                )
                with urlopen(request, timeout=4) as response:
                    print("Simulator stopped.")
            else:
                webbrowser.open(origin)
            return
        except OSError:
            if args.stop:
                raise SystemExit("The simulator is not responding on this port.")
    with ThreadingHTTPServer((HOST, args.port), Handler) as server:
        server.authority = address
        server.origin = origin
        print("Verifying Playback models and preparing 40 independent units...", flush=True)
        from operations import LiveOperations

        server.sim = Simulation()
        server.live = LiveOperations(server.sim.fleet.model)
        monitor = threading.Thread(target=server.live.run, args=(server.sim.stopped,), daemon=True)
        monitor.start()
        thread = threading.Thread(target=server.sim.run, daemon=True)
        thread.start()
        print(f"Simulator ready at {origin}/  (Ctrl+C to stop)", flush=True)
        if args.open:
            threading.Timer(0.3, webbrowser.open, (origin,)).start()
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
        finally:
            server.sim.stopped.set()
            thread.join(timeout=3)
            monitor.join(timeout=3)


if __name__ == "__main__":
    main()
