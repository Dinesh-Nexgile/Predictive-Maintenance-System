"""P12 recovery. All process exits and replacements target private pytest copies."""

import errno
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import test_simulator_api as simulator
from aimi.api import create_app
from aimi.cli import demo
from aimi.core import backup, db
from aimi.core.clock import iso, now_ms
from aimi.feed.simulation import generate_slice
from aimi.pm import condition, fixtures, ingest, ledger, pipeline, playback_driver, reports, runs
from aimi.worker import queue
from test_db_maintenance import prepare
from test_playback import form
from test_reports import frozen, selection
from test_simulator_api import Bridge, Session

site = simulator.site
seeded = simulator.seeded


def _snapshot(path, *, rebuild=False):
    with db.connect(path) as c:
        query = c.exec_driver_sql
        run, feed = runs.current(c), runs.feed_row(c)
        meta = json.loads(run["manifest_json"])
        projection = query("SELECT * FROM pm_asset_state ORDER BY asset_id").all()
        integrity = query("PRAGMA integrity_check").scalars().all()
        foreign = query("PRAGMA foreign_key_check").all()
        assert integrity == ["ok"] and not foreign
        if rebuild:
            assert not condition.rebuild(c, feed["batch_to_at"], check=True)
        return {
            "fixture": run["fixture"],
            "fixture_digest": meta["digest"],
            "run_id": run["id"],
            "run_no": feed["run_no"],
            "state": feed["state"],
            "clock": iso(feed["batch_to_at"]),
            "confirmed": feed["batch_no"],
            "processed": runs.checkpoint(run).get("processed_seq", 0),
            "decisions": query("SELECT id FROM pm_action_decision ORDER BY id").scalars().all(),
            "readings": query("SELECT count(*) FROM pm_observation").scalar(),
            "imports": query("SELECT count(*) FROM core_import_batch").scalar(),
            "commits": query(
                "SELECT count(*) FROM demo_event WHERE kind='batch.committed'"
            ).scalar(),
            "publications": query(
                "SELECT count(*) FROM demo_event WHERE kind='batch.processed'"
            ).scalar(),
            "sessions": query("SELECT count(*) FROM core_session").scalar(),
            "projection": hashlib.sha256(
                json.dumps([list(row) for row in projection]).encode()
            ).hexdigest(),
            "integrity": integrity[0],
            "foreign_keys": len(foreign),
            "rebuild_checked": rebuild,
        }


def _record(request, name, **fields):
    request.node.user_properties.append((name, json.dumps(fields, sort_keys=True)))


def _restart(site):
    path = site[0].state.db_path
    demo.prepare(path.parent)
    return create_app(path), site[1]


def _crash(site, point):
    """Run all participating ASGI and feed threads inside the expendable process."""
    started = time.monotonic()
    proc = subprocess.run(
        [sys.executable, __file__, point, str(site[0].state.db_path), str(site[1])],
        timeout=240,
        check=False,
    )
    assert proc.returncode == 83
    return round(time.monotonic() - started, 3)


def _exit(*args, **kwargs):
    os._exit(83)


def _child(point, path, credentials):
    isolated = create_app(path), credentials
    if point == "reset":
        planner = Session(isolated, "pm_planner")
        backup._replace = _exit
        planner.send("/feed/reset", planner.command(confirm=True))
    else:
        feed = Bridge(isolated)
        send = feed.request

        def interrupt(method, route, *a, **kw):
            if point == "before-stage" and route.endswith("/readings"):
                _exit()
            reply = send(method, route, *a, **kw)
            if point == "lost-ack" and route.endswith("/ack"):
                # The database has committed. Stop before the feed receives its reply.
                _exit()
            return reply

        feed.request = interrupt
        if point == "before-commit":
            ledger.enqueue = _exit
        feed.tick()
    raise AssertionError("Fault barrier was not reached")


def _processed(site, before):
    path = site[0].state.db_path
    final = _snapshot(path, rebuild=True)
    assert (
        final["confirmed"] == final["processed"] == final["commits"] == final["publications"] == 1
    )
    assert final["decisions"] == before["decisions"]
    assert final["clock"] == iso(fixtures.START + 2 * runs.HOUR)
    assert final["readings"] == before["readings"] + 118
    assert final["imports"] == before["imports"] + 1
    with db.connect(path) as c:
        row = c.exec_driver_sql("SELECT * FROM demo_batch WHERE state='committed'").one()
        slots = c.exec_driver_sql(
            """SELECT component_signal_id,observed_at FROM pm_observation
               WHERE import_batch_id=? ORDER BY component_signal_id,observed_at""",
            (row.import_id,),
        ).all()
        assert (row.seq, row.received, row.missing, row.expected) == (1, 118, 2, 120)
        gaps = json.loads(row.payload_json)["gaps"]
        assert len(gaps) == 2 and len(set(slots)) == 118
        actual = {(key, iso(at)) for key, at in slots}
        actual.update((gap["component_signal_id"], gap["observed_at"]) for gap in gaps)
        expected = {
            (signal["component_signal_id"], iso(at))
            for comp in fixtures.load_manifest(c)["components"]
            for signal in comp["signals"]
            for at in (fixtures.START, fixtures.START + runs.HOUR)
        }
        assert actual == expected
        final.update(
            received=row.received, missing=row.missing, slots=row.expected, digest=row.digest
        )
    return final


@pytest.mark.parametrize(
    ("point", "phase"),
    [("before-stage", "reserved"), ("before-commit", "staged"), ("lost-ack", "committed")],
)
def test_restart_at_publication_boundary(site, request, point, phase):
    planner = Session(site, "pm_planner")
    before = _snapshot(planner.path, rebuild=True)
    planner.send("/feed/start", planner.command())
    elapsed = _crash(site, point)
    interrupted = _snapshot(planner.path)
    committed = int(phase == "committed")
    assert interrupted["run_id"] == before["run_id"]
    assert interrupted["confirmed"] == interrupted["commits"] == committed
    assert interrupted["processed"] == interrupted["publications"] == 0
    assert interrupted["projection"] == before["projection"]
    assert interrupted["readings"] == before["readings"] + 118 * committed
    assert simulator.scalar(site, "SELECT state FROM demo_batch") == phase
    site = _restart(site)
    feed = Bridge(site)
    if committed:
        assert not feed.tick()
        with db.connect(planner.path) as c:
            row = c.exec_driver_sql("SELECT * FROM demo_batch").one()
            receipt = json.loads(row.payload_json)["receipt"]
        # Force the permanent ledger path after the short-lived cache is gone.
        db.write(planner.path, lambda c: c.exec_driver_sql("DELETE FROM core_idempotency"))
        ack = {
            "run_id": row.run_id,
            "expected_version": receipt["version"] - 1,
            "token": row.token,
            "digest": row.digest,
            "import_id": row.import_id,
            "expected": row.expected,
            "received": row.received,
            "missing": row.missing,
            "end_at": iso(row.end_at),
        }
        replay = feed.session.send("/feed/batches/1/ack", ack)
        assert {k: replay[k] for k in receipt} == receipt
    else:
        assert feed.tick()
    simulator.process(site)
    after = _processed(site, before)
    assert after["run_id"] == before["run_id"]
    assert planner.send("/feed")["processed_seq"] == 1
    _record(request, point, seconds=elapsed, before=before, interrupted=interrupted, after=after)


def _claim_reused_id(c):
    key = queue.enqueue(c, "test", {}, version=1, run_id=queue.current_run(c), now=0)
    c.exec_driver_sql("UPDATE core_task SET id='1' WHERE id=?", (key,))
    return queue.claim(c, 1)


def test_reset_interruption_then_verified_replacement_and_fencing(site, request):
    planner = Session(site, "pm_planner")
    leader = Session(site, "pm_leader")
    before = _snapshot(planner.path, rebuild=True)
    original = planner.command()
    old = db.write(planner.path, _claim_reused_id)
    planner.send("/feed/start", original)
    elapsed = _crash(site, "reset")
    site = _restart(site)
    interrupted = _snapshot(planner.path, rebuild=True)
    assert interrupted["state"] == "paused" and interrupted["run_id"] == old.run_id
    assert interrupted["projection"] == before["projection"]
    (archive,) = (planner.path.parent / "archive").glob("aimi-*.db")
    meta = backup.verify_archive(archive)
    assert meta["run_id"] == old.run_id
    planner.send("/feed/reset", planner.command(confirm=True))
    after = _snapshot(planner.path, rebuild=True)
    assert after["sessions"] == 0 and after["run_no"] == before["run_no"] + 1
    assert after["run_id"] != old.run_id and after["state"] == "paused"
    for key in ("fixture_digest", "clock", "projection", "readings", "imports"):
        assert before[key] == after[key]
    planner.send("/feed", status=401)
    leader.send("/feed", status=401)
    fresh = Session(site, "pm_planner")
    fresh.send("/feed/start", original, 409)
    new = db.write(fresh.path, _claim_reused_id)
    assert new.id == old.id and new.run_id == after["run_id"] and new.token != old.token
    handler = queue.Handler(lambda c, data: 1, lambda data: 1, lambda *a: None)
    assert not db.write(fresh.path, lambda c: queue.finish(c, old, handler, 1, 2))
    assert db.write(fresh.path, lambda c: queue.finish(c, new, handler, 1, 2))
    _record(
        request,
        "reset",
        seconds=elapsed,
        before=before,
        interrupted=interrupted,
        after=after,
        verified_archive=meta["sha256"],
        stale_worker_rejected=True,
    )


def test_storage_failure_and_damaged_archive_keep_paused_source(site, request, monkeypatch):
    planner = Session(site, "pm_planner")
    before = _snapshot(planner.path, rebuild=True)
    planner.send("/feed/start", planner.command())

    def full(candidate, target):
        assert target == planner.path and candidate.is_file()
        raise OSError(errno.ENOSPC, "No space for replacement")

    with monkeypatch.context() as m:
        m.setattr(backup, "_replace", full)
        started = time.monotonic()
        planner.send("/feed/reset", planner.command(confirm=True), 503)
        elapsed = round(time.monotonic() - started, 3)
    after = _snapshot(planner.path, rebuild=True)
    assert after["state"] == "paused" and after["run_id"] == before["run_id"]
    assert after["projection"] == before["projection"]
    (archive,) = (planner.path.parent / "archive").glob("aimi-*.db")
    meta = backup.verify_archive(archive)
    assert meta["run_id"] == before["run_id"]
    _record(request, "disk-full", seconds=elapsed, before=before, after=after)
    damaged = backup.backup(planner.path)
    damaged.write_bytes(b"interrupted copy")
    started = time.monotonic()
    with pytest.raises(ValueError, match="ARCHIVE_CHECKSUM_FAILED"):
        backup.restore(damaged, planner.path)
    intact = _snapshot(planner.path, rebuild=True)
    assert intact == after
    assert backup.verify_archive(archive) == meta
    _record(
        request,
        "damaged-archive",
        seconds=round(time.monotonic() - started, 3),
        after=intact,
        verified_archive=meta["sha256"],
    )


def test_reverse_arrival_reproduces_ordered_business_values(site, request):
    """Use one seed, two independent transactions and no generated keys in the digest."""
    path = site[0].state.db_path
    baseline = _snapshot(path)
    end = fixtures.START + 2 * runs.HOUR
    results = []
    for reverse in (False, True):
        with db.connect(path) as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            manifest = fixtures.load_manifest(c)
            batch = generate_slice(manifest, fixtures.START, end, [])
            rows = batch["readings"]
            uid = c.exec_driver_sql(
                "SELECT id FROM core_user WHERE username='ingest_service'"
            ).scalar_one()
            c.exec_driver_sql("UPDATE core_feed SET batch_to_at=?", (end,))
            receipt = ingest.import_rows(
                c,
                uid,
                rows[::-1] if reverse else rows,
                now=end,
                queue=False,
                interval=(fixtures.START, end),
            )
            assert receipt["accepted_count"] == 118
            pipeline.publish(c, pipeline.prepare(c, [end - runs.HOUR, end]))
            assert not condition.rebuild(c, end, check=True)
            digest = hashlib.sha256()
            for sql in (
                """SELECT component_signal_id,observed_at,value,usage_reading,context_json
                   FROM pm_observation WHERE observed_at>=?
                   ORDER BY component_signal_id,observed_at""",
                """SELECT * FROM pm_asset_state WHERE assessed_at>=? ORDER BY asset_id""",
                """SELECT component_id,version_no,issued_at,status,method,remaining_early,
                   remaining_expected,remaining_late,act_by_date FROM pm_forecast
                   WHERE issued_at>=? ORDER BY component_id,version_no""",
                """SELECT component_id,assessed_at,method,problem_class,remaining_expected
                   FROM pm_model_result WHERE assessed_at>=? ORDER BY component_id,assessed_at""",
            ):
                values = [list(r) for r in c.exec_driver_sql(sql, (fixtures.START,))]
                assert values
                digest.update(json.dumps(values, allow_nan=False).encode())
            results.append(digest.hexdigest())
            c.rollback()
    assert results[0] == results[1]
    assert _snapshot(path) == baseline
    _record(request, "arrival-order", before=baseline, forward=results[0], reverse=results[1])


def test_restore_retains_newest_revision_without_lease(tmp_path):
    path = tmp_path / "versions.db"
    prepare(path, 3)

    def pending(c):
        run = queue.current_run(c)
        queue.enqueue(c, "index", {"rev": 1}, version=1, run_id=run, dedupe_key="item", now=1)
        old = queue.claim(c, 1)
        new = queue.enqueue(c, "index", {"rev": 2}, version=2, run_id=run, dedupe_key="item", now=2)
        return old, new

    old, new = db.write(path, pending)
    assert old.id != new and old.version == 1
    restored = backup.restore(backup.backup(path), path)
    assert restored and restored != old.run_id
    with db.connect(path) as c:
        row = c.exec_driver_sql("SELECT * FROM core_task WHERE kind='index'").one()
        assert row.id == new and row.status == "queued" and row.lease_until_at is None
        assert json.loads(row.payload_json) == {"version": 2, "input": {"rev": 2}}
        assert json.loads(row.dedupe_key) == [restored, "index", "item"]
        assert queue.enqueue(c, "index", {}, version=1, run_id=restored, dedupe_key="item") == new
        current = queue.claim(c, 2)
        assert current.version == 2 and current.token != old.token
        assert not queue.claim(c, 3)


def test_restore_resumes_claimed_batch_and_frozen_report(site, request):
    planner = Session(site, "pm_planner")
    before = _snapshot(planner.path)
    planner.send("/feed/start", planner.command())
    assert Bridge(site).tick()
    claim = db.write(planner.path, lambda c: queue.claim(c, now_ms()))
    assert claim.kind == "pm.batch"
    report = planner.send("/reports", selection(planner.path), 202)["report_id"]
    original = frozen(planner.path, report)
    saved = backup.backup(planner.path)
    restored = backup.restore(saved, planner.path)
    assert restored and restored != before["run_id"]
    planner.send("/feed", status=401)
    site = _restart(site)
    fresh = Session(site, "pm_planner")
    assert fresh.send("/feed")["state"] == "paused"
    assert not db.write(
        fresh.path, lambda c: queue.finish(c, claim, ledger.batch_handler(), [], now_ms())
    )
    worker = queue.Worker(fresh.path)
    worker.register("pm.batch", ledger.batch_handler(fresh.path))
    worker.register("pm.report", reports.report_handler(fresh.path))
    assert worker.once() and worker.once() and not worker.once()
    assert frozen(fresh.path, report) == original
    assert fresh.send("/reports/" + report)["state"] == "ready"
    final = _processed(site, before)
    assert final["run_id"] == restored
    assert backup.verify_archive(saved)["run_id"] == before["run_id"]
    _record(request, "restore-committed", before=before, after=final)


def test_restore_discards_unpublished_stage_and_queued_control(site, request):
    planner = Session(site, "pm_planner")
    before = _snapshot(planner.path)
    planner.send("/feed/start", planner.command())
    api = Bridge(site)
    api.pause_at = "/ack"
    with pytest.raises(InterruptedError):
        api.tick()
    stale = api.calls[-1][1]
    planner.send("/feed/pause", planner.command())
    restored = backup.restore(backup.backup(planner.path), planner.path)
    assert restored != before["run_id"]
    assert _snapshot(planner.path)["imports"] == before["imports"]
    site = _restart(site)
    fresh = Session(site, "pm_planner")
    state = fresh.send("/feed")
    assert not state.get("pending") and state["state"] == "paused"
    fresh.send("/feed/start", fresh.command())
    bridge = Bridge(site)
    bridge.session.send("/feed/batches/1/ack", stale, 409)
    assert bridge.tick()
    simulator.process(site)
    _record(request, "restore-staged", before=before, after=_processed(site, before))


def test_restore_pauses_playback_until_new_consent(site, request, monkeypatch):
    planner = Session(site, "pm_planner")
    url, data = form(site, planner)
    launches = []
    monkeypatch.setattr(playback_driver, "launch", lambda *args: launches.append(args[2]))
    assert planner.send(url + "/playback", data)["state"] == "running"
    restored = backup.restore(backup.backup(planner.path), planner.path)
    assert restored != data["run_id"]
    planner.send("/feed", status=401)
    site = _restart(site)
    fresh = Session(site, "pm_planner")
    url = "/runs/" + restored
    state = fresh.send(url + "/playback")
    assert state["state"] == "paused" and "consent" in state["message"]
    cp = json.loads(simulator.scalar(site, "SELECT checkpoint_json FROM demo_run"))
    assert cp["playback"]["state"] == "paused" and "intent" not in cp["playback"]
    body = fresh.command(action="resume")
    fresh.send(url + "/commands", body, 422)
    assert len(launches) == 1
    body.update(consent=True, technician_password=data["technician_password"])
    assert fresh.send(url + "/commands", body)["state"] == "running"
    assert len(set(launches)) == 2
    _record(request, "restore-playback", before=data["run_id"], after=restored, renewed=True)


if __name__ == "__main__":
    _child(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
