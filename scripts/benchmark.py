"""P12 offline laptop benchmark. See docs/benchmark.md before running."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from http.client import HTTPConnection
from itertools import groupby
from pathlib import Path
from time import perf_counter as clock

import psutil
from aimi.cli import demo
from aimi.core import db
from aimi.core.clock import iso, parse_instant
from aimi.pm import fixtures
from benchmark_check import DURATION, HOUR, PAGES, judge, slots, summarize
from filelock import FileLock
from verify_feed import Operator

from runtime import ROOT, probe

PM = "/api/v1/pm"
PROBE = ROOT / "frontend/scripts/benchmark.mjs"


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def script(home, port, mode):
    return ["node", str(PROBE), str(home), str(port), mode]


def read_seed(home):
    with db.connect(home / "aimi.db") as c:
        manifest = fixtures.load_manifest(c)
        uid = c.exec_driver_sql("SELECT id FROM demo_run").scalar_one()
        count = c.exec_driver_sql("SELECT count(*) FROM pm_asset WHERE in_scope=1").scalar()
        require(
            count == 12 and manifest["fixture"] == "june" and manifest["slots_per_hour"] == 60,
            "Unexpected June fixture",
        )
        return uid, manifest


def reset(home, port, report):
    uid, seed = read_seed(home)
    result = subprocess.run(
        script(home, port, "reset"), capture_output=True, timeout=180, check=True
    )
    events = [json.loads(line) for line in result.stdout.splitlines()]
    version = next(e["version"] for e in events if e["type"] == "browser")
    require(report["environment"].setdefault("browser", version) == version, "Browser changed")
    seconds = next(e["seconds"] for e in events if e["type"] == "reset")
    new, manifest = read_seed(home)
    require(new != uid and seed["digest"] == manifest["digest"], "Reset did not restore seed")
    report["resets"].append({"seconds": seconds, "from_run": uid, "run_id": new})
    return new, manifest


@contextmanager
def live_pages(home, port, version):
    visible = {name: [] for name in PAGES}
    ready = threading.Event()
    errors = []
    process = subprocess.Popen(
        script(home, port, "observe"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )

    def read():
        matched = False
        for line in process.stdout:
            event = json.loads(line)
            if event["type"] == "browser":
                matched = event["version"] == version
            if event["type"] == "visible":
                visible[event["name"]].append((event["end"], clock()))
            if event["type"] == "ready" and matched:
                ready.set()
            if event["type"] == "error":
                errors.append(f"{event.get('stage', 'observer')} ({event.get('error', 'failed')})")
                ready.set()

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    observing = False
    try:
        require(ready.wait(90), "Live pages unavailable")
        require(not errors, "Browser observation failed at " + ", ".join(errors))
        observing = True
        yield visible, psutil.Process(process.pid)
    finally:
        if process.poll() is None:
            process.stdin.close()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)
        thread.join(timeout=5)
        process.stdout.close()
        if observing:
            detail = " at " + ", ".join(errors) if errors else ""
            require(
                process.returncode == 0 and not thread.is_alive(),
                "Browser observation failed" + detail,
            )


def rss(services, browser_host):
    """Include active application and browser processes, excluding test drivers."""
    try:
        browsers = browser_host.children(recursive=True)
        if not browsers or not all(p.is_running() for p in services):
            return None
        return sum(p.memory_info().rss for p in set(services + browsers))
    except psutil.Error:
        return None


def monitor(path, services, browser, client, duration, session):
    # Read the latest committed WAL snapshot on each SELECT. Use conservative
    # latency bounds from just BEFORE the last unchanged poll to just AFTER
    # the first changed poll. Do not compare clocks on separate processes.
    events = {"commit": {}, "worker": {}}
    sample = 0
    start = clock()
    previous = start
    client.change("start")
    running = clock()
    contact = None
    last_contact = running
    paused = None
    with db.connect(path) as c:
        c.exec_driver_sql("PRAGMA query_only=ON")
        while True:
            before = clock()
            r = c.exec_driver_sql(
                """SELECT f.state,f.speed,f.pause_points_on,f.batch_no,f.last_contact_real_at,
                    coalesce(json_extract(r.checkpoint_json,'$.processed_seq'),0) AS processed,
                    (SELECT count(*) FROM core_task WHERE status IN ('queued','running')) AS depth
                FROM core_feed f CROSS JOIN demo_run r"""
            ).one()
            after = clock()
            if r.last_contact_real_at != contact:
                contact = r.last_contact_real_at
                last_contact = after
            for key, seq in (("commit", r.batch_no), ("worker", r.processed)):
                if seq and seq not in events[key]:
                    events[key][seq] = (previous, after)
            if after >= sample:
                session["samples"].append(
                    {
                        "elapsed_s": after - running,
                        "queue": r.depth,
                        "rss_bytes": rss(services, browser),
                        "committed": r.batch_no,
                        "processed": r.processed,
                        "heartbeat_age_s": after - last_contact,
                        "disk_free_bytes": shutil.disk_usage(path.parent).free,
                    }
                )
                sample = after + 1
            previous = before
            if paused is None:
                session["uninterrupted"] &= (
                    r.state == "running"
                    and r.speed == 4
                    and not r.pause_points_on
                    and after - last_contact < 10
                )
                if after - running >= duration:
                    session["duration_s"] = after - running
                    client.change("pause")
                    paused = clock()
            elif r.state == "paused" and r.processed == r.batch_no and not r.depth:
                session["drained"] = True
                break
            elif after - paused > 60:
                break
            time.sleep(0.05)
    time.sleep(5.5)  # Include the final processed batch's next visible refresh.
    return events, start


def reconcile(path, manifest, events, visible, start, session):
    channels = {s["component_signal_id"] for m in manifest["components"] for s in m["signals"]}
    with db.connect(path) as c:
        c.exec_driver_sql("BEGIN")
        row = c.exec_driver_sql(
            """SELECT f.batch_no,f.batch_to_at,r.checkpoint_json FROM core_feed f CROSS JOIN demo_run r"""
        ).one()
        cp = json.loads(row.checkpoint_json)
        session.update(
            processed=cp.get("processed_seq"),
            committed=row.batch_no,
            end_at=row.batch_to_at,
            carry_to=cp.get("carry_to"),
        )
        audit = c.exec_driver_sql(
            """SELECT action,object_id,correlation_id FROM core_audit_event
            WHERE action IN ('batch.committed','batch.processed') ORDER BY seq"""
        ).all()
        session["db_ok"] = (
            len(audit) == 2 * row.batch_no
            and c.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
            and not c.exec_driver_sql("PRAGMA foreign_key_check").first()
            and c.exec_driver_sql(
                "SELECT count(*) FROM core_task WHERE kind='pm.batch' AND status='succeeded'"
            ).scalar()
            == row.batch_no
            and not c.exec_driver_sql("SELECT 1 FROM core_task WHERE status='failed'").first()
        )
        # One scan, bounded memory. Sequence order must agree with the actual
        # persisted insertion order, including the batch's own import identity.
        observations = c.exec_driver_sql(
            """SELECT import_batch_id,component_signal_id,observed_at,received_at
            FROM pm_observation WHERE observed_at>=? ORDER BY id""",
            (session["start_at"],),
        )
        groups = groupby(observations, lambda r: r[0])
        for b in c.exec_driver_sql("SELECT * FROM demo_batch ORDER BY seq"):
            seq = b.seq
            batch, items = next(groups, (None, []))
            samples = [x[1:] for x in items]
            gaps = [
                (x["component_signal_id"], parse_instant(x["observed_at"]))
                for x in json.loads(b.payload_json).get("gaps", [])
            ]
            ok = (
                batch == b.import_id
                and b.state == "committed"
                and len(samples) == b.received
                and len(gaps) == b.missing
                and slots(channels, b.start_at, b.end_at, samples, gaps)
            )
            pair = audit[2 * seq - 2 : 2 * seq]
            committed, processed = (events[k].get(seq) for k in ("commit", "worker"))
            refresh = {
                name: next((t for end, t in values if end >= b.end_at), None)
                for name, values in visible.items()
            }
            session["batches"].append(
                {
                    "seq": seq,
                    "start_at": b.start_at,
                    "end_at": b.end_at,
                    "expected": b.expected,
                    "received": b.received,
                    "missing": b.missing,
                    "slots_ok": ok,
                    "ordered": [(r.action, r.object_id) for r in pair]
                    == [("batch.committed", str(seq)), ("batch.processed", str(seq))],
                    "correlations": [r.correlation_id for r in pair],
                    "commit_s": [t - start for t in committed] if committed else None,
                    "processed_s": [t - start for t in processed] if processed else None,
                    "completion_s": processed[1] - committed[0]
                    if processed and committed
                    else None,
                    "visibility_s": {
                        k: t - processed[0]
                        for k, t in refresh.items()
                        if t and processed and t >= processed[0]
                    },
                }
            )
        if next(groups, None):
            session["db_ok"] = False
    summarize(session)


def sustained(home, port, report, uid, manifest, duration):
    session = {
        "run_id": uid,
        "start_at": manifest["start_at"],
        "digest": manifest["digest"],
        "samples": [],
        "batches": [],
        "uninterrupted": True,
        "drained": False,
    }
    client = Operator(home, port)
    for name, values in (("speed", {"speed": 4}), ("pause-points", {"enabled": False})):
        state = client.state()
        require(state["run_id"] == uid and not state["committed_seq"], "Unexpected start")
        client.request(
            "PUT",
            PM + "/feed/" + name,
            {"run_id": uid, "expected_version": state["version"], **values},
            version=state["version"],
        )
    path = home / "aimi.db"
    services = demo.owned(demo.read_state(home), include_interpreters=True)
    require(len(services) >= 3, "Service identity unavailable")
    with live_pages(home, port, report["environment"]["browser"]) as (visible, browser):
        events, start = monitor(path, services, browser, client, duration, session)
    session["visible"] = {
        key: [{"end_at": at, "visible_s": t - start} for at, t in rows]
        for key, rows in visible.items()
    }
    reconcile(path, manifest, events, visible, start, session)
    report["sessions"].append(session)
    return client


def export(home, port, client):
    # Fleet South has ten reporting channels and no masked sensor. Select
    # exactly 100 hours from the prepared history, without modifying the seed.
    with db.connect(home / "aimi.db") as c:
        group = c.exec_driver_sql(
            "SELECT id FROM pm_asset_group WHERE code='FLEET-SOUTH'"
        ).scalar_one()
    cutoff = fixtures.START
    body = {
        "kind": "sensors",
        "format": "pdf",
        "scope_ids": [group],
        "from_at": iso(cutoff - 100 * HOUR),
        "to_at": iso(cutoff - 1),
        "as_of": iso(cutoff),
    }
    started = clock()
    state = client.request("POST", PM + "/reports", body)
    endpoint = PM + "/reports/" + state["report_id"]
    while state["state"] == "queued" and clock() - started <= 90:
        time.sleep(0.1)
        state = client.request("GET", endpoint)
    require(state["state"] == "ready", "Export unavailable")
    connection = HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        connection.request("GET", endpoint + "/file", headers={"Cookie": client.cookie})
        response = connection.getresponse()
        data = response.read()
        verified = (
            response.status == 200
            and response.getheader("Content-Type") == "application/pdf"
            and response.getheader("X-Data-Origin") == "synthetic"
            and data.startswith(b"%PDF-")
            and response.getheader("Content-Length") == str(len(data)) == str(state["size"])
            and response.getheader("X-Content-SHA256")
            == hashlib.sha256(data).hexdigest()
            == state["digest"]
        )
        elapsed = clock() - started
    finally:
        connection.close()
    with db.connect(home / "aimi.db") as c:
        rows = c.exec_driver_sql(
            "SELECT json_array_length(snapshot_json,'$.rows') FROM demo_report WHERE id=?",
            (state["report_id"],),
        ).scalar_one()
    return {
        "seconds": elapsed,
        "rows": rows,
        "verified": verified,
        "sha256": state["digest"],
        "report_id": state["report_id"],
        "run_id": state["run_id"],
    }


def save(report, output):
    judge(report)
    report["updated_at"] = datetime.now(UTC).isoformat()
    with tempfile.NamedTemporaryFile("w", dir=output.parent, encoding="utf8", delete=False) as temp:
        json.dump(report, temp, indent=2, allow_nan=False)
    os.replace(temp.name, output)


def run(args):
    report = {
        "issue": 82,
        "build": args.build,
        "mode": "smoke" if args.smoke else "full",
        "timestamp": datetime.now(UTC).isoformat(),
        "method": "formula",
        "fixture": "june",
        "environment": {},
        "starts": [],
        "resets": [],
        "sessions": [],
        "exports": [],
        "errors": [],
        "clock": time.get_clock_info("perf_counter").implementation,
        "percentile": "nearest rank",
        "reviewer": args.reviewer,
    }
    output = args.output.resolve()
    output.parent.mkdir(exist_ok=True, parents=True)
    with output.open("x", encoding="utf8"):
        pass
    try:
        report["environment"] = {**probe(), "processor": platform.processor()}
        with socket.socket() as s:
            s.bind(("127.0.0.1", args.port))
            port = s.getsockname()[1]
        repeats = 1 if args.smoke else 5
        with tempfile.TemporaryDirectory(prefix="aimi-benchmark-", dir=ROOT / ".artifacts") as work:
            homes = []
            for trial in range(repeats):
                home = Path(work) / str(trial)
                home.mkdir()
                prep = clock()
                demo.prepare(home)
                prepared = clock() - prep
                uid, manifest = read_seed(home)
                report.setdefault(
                    "dataset",
                    {
                        k: manifest[k]
                        for k in (
                            "digest",
                            "catalogue_digest",
                            "script_digest",
                            "history",
                            "seed",
                            "slots_per_hour",
                        )
                    },
                )
                homes.append(home)
                try:
                    started = clock()
                    subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "aimi.cli.main",
                            "demo",
                            "start",
                            "--home",
                            str(home),
                            "--port",
                            str(port),
                        ],
                        check=True,
                        capture_output=True,
                        timeout=90,
                    )
                    elapsed = clock() - started
                    require(demo.ready(port), "Health verification failed")
                    report["starts"].append(
                        {"run_id": uid, "seconds": elapsed, "preparation_seconds": prepared}
                    )
                    save(report, output)
                finally:
                    demo.stop(home)
            for index, home in enumerate(homes, 1):
                try:
                    demo.start(home, port, clock())
                    uid, manifest = reset(home, port, report)
                    save(report, output)
                    planner = sustained(
                        home, port, report, uid, manifest, 15 if args.smoke else DURATION
                    )
                    save(report, output)
                    if index == repeats:
                        for _ in range(1 if args.smoke else 20):
                            report["exports"].append(export(home, port, planner))
                            save(report, output)
                finally:
                    demo.stop(home)
    except Exception as exc:
        report["errors"].append(str(exc) if type(exc) is RuntimeError else type(exc).__name__)
        raise
    finally:
        save(report, output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build", required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--reviewer", default=None)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    folder = ROOT / ".artifacts"
    folder.mkdir(exist_ok=True)
    with FileLock(str(folder / "benchmark.lock"), timeout=0):
        result = run(args)
    print(
        json.dumps(
            {
                "status": result["status"],
                "gates": result["gates"],
                "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
            }
        )
    )
    return int(not args.smoke and result["status"] != "passed")


if __name__ == "__main__":
    sys.exit(main())
