"""Serialize local maintenance and remember process identities across CLI invocations."""

import json
import os
import socket
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from uuid import uuid4

import psutil

SITE = Path(__file__).resolve().parents[3] / "frontend/dist/aimi/browser"


def prepare(home: Path, seed_hook=None):
    from aimi.core import db, history
    from aimi.core.identity import seed_accounts
    from aimi.core.permissions import seed_permissions
    from aimi.pm import fixtures

    from .migrate import migrate, needs_refresh

    path = home / "aimi.db"
    prepared = path.is_file() and path.stat().st_size > 0
    try:
        db.initialize(path)
    except ValueError as exc:
        if str(exc) != "MIGRATION_REQUIRED":
            raise
        migrate(path, seed_permissions=seed_permissions)
    with db.connect(path) as conn:
        existing = conn.exec_driver_sql("SELECT 1 FROM demo_run").first() is not None
        platform = conn.exec_driver_sql("""SELECT id FROM demo_run WHERE fixture='june'
            AND json_extract(manifest_json,'$.provider')='platform'
            AND json_extract(manifest_json,'$.assets_loaded')=0
            AND NOT EXISTS(SELECT 1 FROM pm_asset)
            AND EXISTS(SELECT 1 FROM core_feed WHERE batch_no=0 AND state='paused')""").scalar()
        has_feed = conn.exec_driver_sql("SELECT 1 FROM core_feed").first() is not None
        refresh = prepared and needs_refresh(conn)
    if refresh or (has_feed and not existing):
        # Adopt a standalone feed and refresh permissions in one backed-up
        # transaction. Never introduce demo grants on a historical run.
        migrate(path, seed_permissions=seed_permissions, adopt_feed=True)
    if platform:
        from aimi.core.backup import backup

        backup(path)

        def upgrade(c):
            c.exec_driver_sql("DELETE FROM core_feed")
            c.exec_driver_sql("DELETE FROM demo_run")
            fixtures.seed(c, "june", platform)

        db.write(path, upgrade)
    if existing or has_feed:
        return
    seed_accounts(path, home / "demo-accounts.txt")
    if seed_hook:
        seed_hook(path)
        return

    def seed_demo(c):
        fixtures.provision_demo_fixtures(c, history.system())
        fixtures.seed(c, "june", str(uuid4()))

    db.write(path, seed_demo)


def read_state(home):
    file = home / "processes.json"
    return json.loads(file.read_text("utf8")) if file.is_file() else None


def owned(state, *, include_interpreters=False):
    if not state:
        return []
    children = []
    for child in state["children"]:
        # Windows venv python.exe can be a redirector. Keep the verified
        # interpreter identity even if the redirector subsequently exits.
        for entry in [child, *child.get("interpreters", [])]:
            try:
                p = psutil.Process(entry["pid"])
                if (
                    p.create_time() == entry["started"]
                    and state["stop"] in p.cmdline()
                    and child["module"] in p.cmdline()
                ):
                    children.append(p)
                    if not include_interpreters:
                        break
            except psutil.NoSuchProcess:
                continue
    return children


def save_state(home, state):
    temp = home / "processes.next"
    temp.write_text(json.dumps(state), encoding="utf8")
    os.replace(temp, home / "processes.json")


def stop(home):
    state = read_state(home)
    if not state:
        return
    signal = Path(state["stop"])
    if signal.parent != home or not signal.name.endswith(".stop"):
        raise ValueError("Invalid supervisor state")
    signal.touch()
    _, survivors = psutil.wait_procs(owned(state, include_interpreters=True), timeout=10)
    for child in survivors:
        if child.is_running():
            child.terminate()
    _, survivors = psutil.wait_procs(survivors, timeout=5)
    if survivors:
        raise RuntimeError("Services still draining")
    (home / "processes.json").unlink(missing_ok=True)
    signal.unlink(missing_ok=True)
    for name in ("worker", "feed"):
        (home / f"{name}.pulse").unlink(missing_ok=True)


def ready(port, *, timeout=1):
    conn = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", "/health")
        reply = conn.getresponse()
        data = json.load(reply)
        if (
            reply.status != 200
            or data.get("db") != "ok"
            or data.get("schema_version") != 3
            or data.get("worker") != "ready"
            or data.get("feed") not in ("paused", "ready")
        ):
            return False
        conn.request("GET", "/")
        page = conn.getresponse()
        return page.status == 200 and b"<app-root" in page.read()
    except HTTPException, OSError, ValueError:
        return False
    finally:
        conn.close()


def start(home: Path, port: int, started: float, site=SITE, seed_hook=None, timeout=60):
    if owned(read_state(home)):
        raise RuntimeError("Already active")
    stop(home)
    if not (site / "index.html").is_file() or not 1 <= port <= 65535:
        raise ValueError("Check build and port")
    with socket.socket() as probe:
        if os.name == "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind(("127.0.0.1", port))
    prepare(home, seed_hook)
    # A previous abrupt exit can leave fresh timestamps but no live children.
    for name in ("worker", "feed"):
        (home / f"{name}.pulse").unlink(missing_ok=True)
    signal = home / f"{uuid4()}.stop"
    state = {"stop": str(signal), "children": [], "port": port}
    children = []
    try:
        for module, args in [
            ("aimi.cli.server", [home, signal, port, site]),
            ("aimi.worker", [home, signal]),
            ("aimi.feed", [port, signal]),
        ]:
            child = subprocess.Popen(
                [sys.executable, "-m", module, *map(str, args)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                start_new_session=os.name != "nt",
            )
            children.append(child)
            state["children"].append(
                {
                    "pid": child.pid,
                    "started": psutil.Process(child.pid).create_time(),
                    "module": module,
                }
            )
            save_state(home, state)
        while time.perf_counter() - started < timeout:
            if any(child.poll() is not None for child in children):
                raise RuntimeError("Service failed")
            # A cold health check verifies the installed model release and runs probes.
            # Give it time to finish before issuing another check for the same release.
            remaining = timeout - (time.perf_counter() - started)
            if ready(port, timeout=max(0.1, min(30, remaining))) and all(
                child.poll() is None for child in children
            ):
                for entry in state["children"]:
                    entry["interpreters"] = [
                        {"pid": p.pid, "started": p.create_time()}
                        for p in psutil.Process(entry["pid"]).children()
                        if str(signal) in p.cmdline() and entry["module"] in p.cmdline()
                    ]
                save_state(home, state)
                return round((time.perf_counter() - started) * 1000)
            time.sleep(0.2)
        raise TimeoutError("Services unavailable")
    except BaseException:
        try:
            stop(home)
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=5)
        raise
