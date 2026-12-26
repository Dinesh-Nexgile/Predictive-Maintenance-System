"""Offline presenter trial. Invoke with PYTHONPATH=backend;backend/tests;.

python -m playback_trial disposable-seed new-output-folder june quick
An optional --fast bypasses only review waits and feed cadence for regression checks.
"""

import argparse
import json
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx2
from aimi.api import create_app
from aimi.core import backup, db
from aimi.core.clock import iso
from aimi.feed.__main__ import PERIOD
from aimi.pm import fixtures, ledger, pipeline, playback_driver, reports
from aimi.worker.queue import Worker
from domain_journey import copy_releases, reset
from test_simulator_api import Bridge, Session


def in_budget(run):
    seconds = run["wall_seconds"] - run["held_ms"] / 1000
    target = run["target_seconds"]
    return 0.8 * target <= seconds <= 1.2 * target


class LostBooking:
    """Deliver the real booking request, then lose its first successful response."""

    lost = False

    def intercept(self):
        request = httpx2.AsyncClient.request

        async def send(client, method, url, **options):
            response = await request(client, method, url, **options)
            if not self.lost and str(url).endswith("/booking") and response.status_code == 201:
                self.lost = True
                raise InterruptedError
            return response

        return patch.object(httpx2.AsyncClient, "request", send)


def reassign(planner, model, password):
    path = "/jobs/" + model["job_id"]
    controls = "/runs/" + model["run_id"] + "/commands"
    job = planner.send(path)
    assert job["status"] == "planned" and job["booking_id"]
    tech = job["technician_user_id"]
    planner.send(path, {"technician_user_id": None}, method="PATCH", version=job["version"])
    resume = planner.command(action="resume", consent=True, technician_password=password)
    assert planner.send(controls, resume, 403)["code"] == "NOT_ASSIGNED"
    latest = planner.send(path)
    assert latest["started_at"] is None
    planner.send(path, {"technician_user_id": tech}, method="PATCH", version=latest["version"])
    assert planner.send(controls, resume)["state"] == "running"


def trial(template, out, fixture, mode, fast=False, baseline=False, interrupt=False, repeat=False):
    # A CLI caller can pass a relative directory. Keep symlinks visible to the
    # artifact integrity checks, which require absolute, non-redirected paths.
    template, out = template.absolute(), out.absolute()
    if baseline and (fast or interrupt or repeat or fixture != "june" or mode != "technical"):
        raise ValueError("The baseline needs an uninterrupted 1× June run.")
    if interrupt and not fast:
        raise ValueError("Intentional interruptions belong in an untimed regression run.")
    out.mkdir(parents=True, exist_ok=False)
    path = out / "aimi.db"
    with db.connect(template / "aimi.db") as c:
        copy_releases(template, out, c)
        backup._sqlite_copy(c.connection.driver_connection, path)
    app = create_app(path)
    site = (app, template / "demo-accounts.txt")
    # Every measured trial requires a fresh UUID, even if the seed was already June.
    reset(site, fixture)
    with ExitStack() as stack:
        fault = LostBooking() if interrupt else None
        if fault:
            stack.enter_context(fault.intercept())
        if fast:
            stack.enter_context(patch.dict(playback_driver.REVIEWS, {mode: (0,) * 6}))
            stack.enter_context(patch.object(playback_driver, "POLL", 0.12))
        first = run_case(site, out, fixture, mode, fast, baseline, fault, "playback")
        if not repeat:
            if fixture == "june" and not fast and not baseline:
                assert in_budget(first)
            return first
        previous = Session(site, "pm_planner")
        receipt = previous.send(
            f"/runs/{first['run_id']}/commands",
            previous.command(
                action="replay", confirm=True, reason="Compare an independent repeat."
            ),
        )
        assert receipt["signed_out"]
        assert previous.client.get("/api/v1/pm/feed").status_code == 401
        second = run_case(site, out, fixture, mode, fast, False, None, "replay")
        assert second["run_id"] != first["run_id"]
        assert second["matches_previous"] and second["result_digest"] == first["result_digest"]
        if fixture == "june" and not fast:
            for view in (first, second):
                assert in_budget(view)
        return first, second


def run_case(site, out, fixture, mode, fast, baseline, fault, filename):
    planner = Session(site, "pm_planner")
    bridge = Bridge(site)
    # Keep each ASGI client alive for the whole run just as the local browser
    # and feed do. Avoid creating an event loop and worker threads per request.
    with planner.client, bridge.session.client:
        return measure(site, planner, bridge, out, fixture, mode, fast, baseline, fault, filename)


def measure(site, planner, bridge, out, fixture, mode, fast, baseline, fault, filename):
    path = site[0].state.db_path
    worker = Worker(path)
    worker.register("pm.batch", ledger.batch_handler(path))
    worker.register("pm.reassess_component", pipeline.handler(path))
    worker.register("pm.report", reports.report_handler(path))
    endpoint = f"/runs/{planner.command()['run_id']}/playback"
    model = planner.send(endpoint)
    assert model["state"] == "ready", model
    password = dict(line.split("\t") for line in site[1].read_text().splitlines())["pm_technician"]
    start = planner.command(
        **{
            k: model[k]
            for k in ("fixture", "journey", "script_digest", "planner_id", "technician_id")
        },
        mode=mode,
        technician_password=password,
        consent=True,
    )
    if baseline:
        planner.send("/feed/speed", planner.command(speed=1), method="PUT")
        planner.send("/feed/pause-points", planner.command(enabled=False), method="PUT")
    began = time.monotonic()
    if baseline:
        planner.send("/feed/start", planner.command())
    else:
        planner.send(endpoint, start)
    next_tick, last, count = began, None, 0
    recovered = False
    while True:
        with db.connect(path) as c:
            running = c.exec_driver_sql("SELECT state='running' FROM core_feed").scalar()
            busy = c.exec_driver_sql(
                "SELECT 1 FROM core_task WHERE status NOT IN ('succeeded','failed') LIMIT 1"
            ).scalar()
            version = c.exec_driver_sql("SELECT checkpoint_json FROM demo_run").scalar()
        if running and time.monotonic() >= next_tick:
            now = time.monotonic()
            if not baseline or count < 120:
                if bridge.tick():
                    count += 1
                    busy = True
                    next_tick = now if fast else max(next_tick, now) + PERIOD
                    if baseline and count % 10 == 0:
                        print("Baseline interval", count, f"{now - began:.1f}s", flush=True)
                else:
                    next_tick = now + 0.05
        if busy:
            while worker.once():
                pass
        elapsed = time.monotonic() - began
        if elapsed > 1350:
            raise TimeoutError("The journey did not finish within 1350 seconds.")
        if baseline and count == 120 and elapsed >= PERIOD * count:
            result = {"wall_seconds": elapsed, "intervals": count, "feed": planner.send("/feed")}
            (out / "baseline.json").write_text(json.dumps(result, indent=2))
            print(result)
            assert result["feed"]["clock"] == iso(fixtures.START + 10 * fixtures.DAY)
            assert result["feed"]["processed_seq"] == result["feed"]["committed_seq"] == count
            assert abs(elapsed - 360) < 4
            return result
        if baseline:
            time.sleep(min(0.2, max(0, next_tick - time.monotonic())))
            continue
        cp = json.loads(version)
        if (
            not busy
            and last
            and cp.get("processed_seq", 0) == last[1]
            and cp["playback"]["message"] == last[2]
        ):
            time.sleep(0.15)
            continue
        model = planner.send(endpoint)
        current = model["phase"], model["processed_seq"], model["message"]
        if current != last:
            print(f"{elapsed:.1f}s", *current, flush=True)
            last = current
        if model["state"] == "paused" and fault and fault.lost and not recovered:
            assert "interrupted" in model["message"]
            reassign(planner, model, password)
            recovered = True
            continue
        if model["state"] != "running":
            with db.connect(path) as c:
                manifest = fixtures.load_manifest(c)
            (out / (filename + ".json")).write_text(
                json.dumps(
                    {
                        "wall_seconds": elapsed,
                        "active_seconds": elapsed - model["held_ms"] / 1000,
                        "holds": [
                            {"event": row["action"], "at": row["real_at"]}
                            for row in model["steps"]
                            if row["action"] in ("pause", "resume")
                        ],
                        "timed": not fast,
                        "seed": manifest["seed"],
                        "manifest_digest": manifest["digest"],
                        "profiles": {
                            code: info["revision"] for code, info in manifest["profiles"].items()
                        },
                        "interruption_recovered": recovered,
                        "view": model,
                    },
                    indent=2,
                )
            )
            assert model["state"] == "done", model["message"]
            assert model["outcome"] == "resolved" and model["report_id"]
            assert model["verification_samples"] == 5
            assert model["fixture_digest"] == manifest["digest"]
            assert (
                model["stop_readiness"]
                == {"june": "8/10", "factory": "4/5", "air": "2/3", "marine": "2/3"}[fixture]
            )
            assert (
                model["readiness"]
                == {"june": "9/10", "factory": "5/5", "air": "3/3", "marine": "3/3"}[fixture]
            )
            with db.connect(path) as c:
                assert c.exec_driver_sql("SELECT count(*) FROM pm_booking").scalar() == 1
                assert c.exec_driver_sql("SELECT count(*) FROM pm_job_completion").scalar() == 1
                assert (
                    c.exec_driver_sql(
                        "SELECT count(*) FROM demo_event WHERE kind='playback.booking'"
                    ).scalar()
                    == 1
                )
            if fault:
                assert recovered
            return {**model, "wall_seconds": elapsed}
        time.sleep(0.08 if fast else 0.25)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("template", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("fixture", choices=["june", "factory", "air", "marine"])
    cli.add_argument("mode", choices=["quick", "standard", "technical"])
    cli.add_argument("--fast", action="store_true")
    cli.add_argument("--baseline", action="store_true")
    cli.add_argument("--interrupt", action="store_true")
    cli.add_argument("--repeat", action="store_true")
    trial(**vars(cli.parse_args()))
