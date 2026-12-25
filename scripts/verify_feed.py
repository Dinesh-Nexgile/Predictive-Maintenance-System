"""Exercise the actual three processes and a fresh home for DR-02.T1–T3.

Run after building the production client. Only the newly created disposable
simulator process is interrupted. This never opens a user's runtime home.
"""

import argparse
import json
import socket
import tempfile
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

from aimi.cli import demo
from aimi.core import db
from aimi.core.clock import now_ms, parse_instant
from aimi.feed.__main__ import Client, ServiceError

HOUR = 3_600_000


class Operator(Client):
    def __init__(self, home, port):
        super().__init__(port, home / "demo-accounts.txt")
        with self.accounts.open(encoding="utf8") as file:
            secret = next(
                line.strip().split("\t")[1] for line in file if line.startswith("pm_planner\t")
            )
        self.request("POST", "/api/v1/auth/login", {"username": "pm_planner", "password": secret})

    def state(self):
        return self.request("GET", "/api/v1/pm/feed")

    def change(self, action):
        # A batch may win the write lock just as the operator tries to pause.
        for _ in range(4):
            state = self.state()
            try:
                return self.request(
                    "POST",
                    "/api/v1/pm/feed/" + action,
                    {"run_id": state["run_id"], "expected_version": state["version"]},
                    key=str(uuid4()),
                    version=state["version"],
                )
            except ServiceError as exc:
                if exc.status != 409:
                    raise
        raise RuntimeError("Controls failed to settle")

    def paused(self):
        self.change("pause")
        until = time.monotonic() + 15
        while time.monotonic() < until:
            state = self.state()
            if state["state"] == "paused" and state["processed_seq"] == state["committed_seq"]:
                return state
            time.sleep(0.2)
        raise RuntimeError("An interval or worker did not drain")


def measure(client):
    initial = client.state()
    assert initial["state"] == "paused" and initial["speed"] == 1 and initial["committed_seq"] == 0
    started = time.monotonic()
    client.change("start")
    timeline = []
    last = 0
    while time.monotonic() - started < 60:
        state = client.state()
        elapsed = time.monotonic() - started
        if state["committed_seq"] > last and elapsed <= 60:
            last = state["committed_seq"]
            assert (
                parse_instant(state["clock"]) == parse_instant(initial["clock"]) + last * 2 * HOUR
            )
            timeline.append({"seq": last, "seconds": round(elapsed, 3)})
        time.sleep(max(0, min(0.35, 60 - elapsed)))
    stopped = client.paused()
    assert last >= 18, f"Only {last} commits in 60 seconds"
    time.sleep(3.2)
    assert stopped["clock"] == client.state()["clock"]
    return initial, stopped, timeline


def verify_database(home, initial):
    with db.connect(home / "aimi.db") as c:
        batches = c.exec_driver_sql("SELECT * FROM demo_batch ORDER BY seq").all()
        end = parse_instant(initial["clock"])
        for seq, row in enumerate(batches, 1):
            assert row.seq == seq and row.state == "committed" and row.start_at == end
            assert (row.expected, row.received, row.missing) == (120, 118, 2)
            assert row.end_at == end + 2 * HOUR
            end = row.end_at
            counts = Counter(
                t
                for (t,) in c.exec_driver_sql(
                    """SELECT observed_at FROM pm_observation WHERE import_batch_id=?
                AND received_at=observed_at+3600000""",
                    (row.import_id,),
                )
            )
            assert counts == {row.start_at: 59, row.start_at + HOUR: 59}
        assert c.exec_driver_sql(
            "SELECT count(*) FROM pm_observation"
        ).scalar() == 84960 + 118 * len(batches)
        assert c.exec_driver_sql(
            "SELECT count(*) FROM core_task WHERE status='succeeded'"
        ).scalar() == len(batches)
        assert c.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
        assert c.exec_driver_sql("PRAGMA foreign_key_check").first() is None
        return len(batches)


def verify(home, port):
    try:
        startup = demo.start(home, port, time.perf_counter())
        client = Operator(home, port)
        initial, stopped, timeline = measure(client)
        # Kill the feed only, retaining the API, browser host and worker.
        state = demo.read_state(home)
        processes = demo.owned(state, include_interpreters=True)
        for proc in reversed(processes):
            if proc.is_running() and "aimi.feed" in proc.cmdline():
                proc.terminate()
                proc.wait(5)
        client.change("start")
        time.sleep(11)
        lost = client.state()
        assert lost["state"] == "running" and lost["clock"] == stopped["clock"]
        assert now_ms() - parse_instant(lost["last_contact"]) >= 10000
        assert client.request("GET", "/api/v1/pm/assets?limit=1")["total"] == 12
        client.paused()
        demo.stop(home)
        reopen = demo.start(home, port, time.perf_counter())
        client = Operator(home, port)
        resumed = client.state()
        assert resumed["run_id"] == initial["run_id"] and resumed["clock"] == stopped["clock"]
        client.change("start")
        until = time.monotonic() + 12
        while (
            client.state()["committed_seq"] == stopped["committed_seq"] and time.monotonic() < until
        ):
            time.sleep(0.2)
        final = client.paused()
        assert final["committed_seq"] > stopped["committed_seq"]
    finally:
        demo.stop(home)
    count = verify_database(home, initial)
    assert count == final["processed_seq"]
    return {
        "run_id": initial["run_id"],
        "startup_ms": startup,
        "reopen_ms": reopen,
        "commits_60s": timeline[-1]["seq"],
        "samples": timeline,
        "verified_batches_including_resume": count,
        "observations": count * 118,
        "explicit_gaps": count * 2,
        "lost_feed_verified": True,
        "paused_clock_verified": True,
        "integrity_check": "ok",
        "foreign_key_violations": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    with socket.socket() as s:
        s.bind(("127.0.0.1", args.port or 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="aimi-feed-") as tmp:
        print(json.dumps(verify(Path(tmp), port), indent=2))
