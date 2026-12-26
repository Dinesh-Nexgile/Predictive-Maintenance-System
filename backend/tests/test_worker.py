import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from aimi.core import db, logs
from aimi.core.health import inspect_health
from aimi.worker.queue import (
    DAY_MS,
    Handler,
    Worker,
    assessment_status,
    claim,
    cleanup,
    enqueue,
    finish,
)


def recorder(c, data, result):
    c.exec_driver_sql(
        "INSERT INTO core_change_event(occurred_at,topic,object_id) VALUES(1,'task',?)",
        (str(result),),
    )


def test_worker_ready_includes_cold_formula_dependencies(fresh_db):
    # A real new interpreter has no imports cached from other tests.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from pathlib import Path
from aimi.worker import __main__ as service

home = Path(sys.argv[1])
stop = home / 'finish.stop'
def first_claim(worker):
    stop.touch()
    assert (home / 'worker.pulse').is_file()
    assert 'scipy.stats' in sys.modules
    return True

service.Worker.once = first_claim
service.run(home, stop)
assert stop.exists()
""",
            str(fresh_db.parent),
        ],
        check=True,
        timeout=60,
    )


def test_expired_lease_and_crash(fresh_db):
    p = fresh_db

    def setup(c):
        for version in (1, 3, 2):
            enqueue(
                c,
                "assessment",
                {"v": version},
                version=version,
                run_id=None,
                dedupe_key="key",
                now=0,
            )

    db.write(p, setup)
    with ThreadPoolExecutor(2) as pool:
        jobs = list(pool.map(lambda _: db.write(p, lambda c: claim(c, 0, 10)), range(2)))
    assert jobs.count(None) == 1
    first = next(filter(None, jobs))
    assert first.data == {"v": 3}
    handler = Handler(lambda c, d: 3, lambda d: 1, recorder)
    second = db.write(p, lambda c: claim(c, 11, 10))
    assert second.token != first.token
    assert not db.write(p, lambda c: finish(c, first, handler, 1, 12))
    assert db.write(p, lambda c: finish(c, second, handler, 2, 12))
    assert not db.write(p, lambda c: finish(c, second, handler, 2, 12))
    with db.connect(p) as c:
        assert c.exec_driver_sql("SELECT object_id FROM core_change_event").scalars().all() == ["2"]
        assert c.exec_driver_sql("SELECT status FROM core_task").scalar() == "succeeded"


def test_worker_process_exit_releases_one_result(fresh_db):
    # A real interpreter exits mid-task, leaving only the committed lease.
    db.write(fresh_db, lambda c: enqueue(c, "test", {}, version=1, run_id=None, now=1))
    program = """
import os,sys
from aimi.worker.queue import Handler,Worker
w=Worker(sys.argv[1],clock=lambda:10)
w.register("test",Handler(lambda c,d:1,lambda d:os._exit(17),lambda *args:None))
w.once()
"""
    child = subprocess.run([sys.executable, "-c", program, str(fresh_db)], check=False, timeout=40)
    assert child.returncode == 17
    clock = [60_009]
    worker = Worker(fresh_db, lambda: clock[0])
    worker.register("test", Handler(lambda c, d: 1, lambda d: 42, recorder))
    assert not worker.once()
    clock[0] += 1
    assert worker.once()
    assert not worker.once()
    with db.connect(fresh_db) as c:
        assert c.exec_driver_sql("SELECT object_id FROM core_change_event").scalars().all() == [
            "42"
        ]
        assert c.exec_driver_sql("SELECT attempts FROM core_task").scalar() == 2


def test_active_dedupe_and_newer_checkpoint(fresh_db):
    def put(c, n):
        return enqueue(c, "assessment", {"n": n}, version=n, run_id=None, dedupe_key="one", now=0)

    uid = db.write(fresh_db, lambda c: put(c, 1))
    assert db.write(fresh_db, lambda c: claim(c, 1, 10)).id == uid
    assert db.write(fresh_db, lambda c: put(c, 1)) == uid
    assert db.write(fresh_db, lambda c: put(c, 2)) != uid


def test_exhausted_lease_logged(fresh_db, monkeypatch):
    notices = []
    monkeypatch.setattr(logs, "event", lambda name, **info: notices.append((name, info["result"])))
    db.write(fresh_db, lambda c: enqueue(c, "assessment", {}, version=1, run_id=None, now=0))
    for t in [1, 2, 3]:
        db.write(fresh_db, lambda c, t=t: claim(c, t, 1))
    Worker(fresh_db, lambda: 4).once()
    assert ("task.failed", "LEASE_EXHAUSTED") in notices


def test_run_replacement_and_input_revision(fresh_db):
    def put(c, run):
        c.exec_driver_sql(
            "INSERT INTO demo_run(id,seed,fixture,manifest_json,script_digest,state,started_at)"
            " VALUES(?,1,'june','{}',?,'paused',0)",
            (run, "0" * 64),
        )
        enqueue(c, "assessment", {}, version=1, run_id=run, now=1)
        c.exec_driver_sql("UPDATE core_task SET id='reused'")
        return claim(c, 1)

    old = db.write(fresh_db, lambda c: put(c, "original"))

    def reset(c):
        c.exec_driver_sql("DELETE FROM core_task")
        c.exec_driver_sql("DELETE FROM demo_run")
        return put(c, "replacement")

    new = db.write(fresh_db, reset)
    handler = Handler(lambda c, d: 2, lambda d: 0, recorder)
    assert not db.write(fresh_db, lambda c: finish(c, old, handler, 1, 2))
    assert not db.write(fresh_db, lambda c: finish(c, new, handler, 1, 2))
    with db.connect(fresh_db) as c:
        assert c.exec_driver_sql("SELECT error FROM core_task").scalar() == "STALE_INPUT"
        assert c.exec_driver_sql("SELECT count(*) FROM core_change_event").scalar() == 0


def test_three_failures_and_expiry(fresh_db, tmp_path):
    def start(c):
        c.exec_driver_sql(
            "INSERT INTO demo_run(id,seed,fixture,manifest_json,script_digest,state,started_at)"
            " VALUES('run',1,'june','{}',?,'paused',0)",
            ("0" * 64,),
        )
        enqueue(
            c,
            "reassessment",
            {"component_id": "device", "reading": "protected"},
            version=1,
            run_id="run",
            now=1,
        )

    db.write(fresh_db, start)
    logs.configure(tmp_path, "worker")

    def bad(c, data, result):
        recorder(c, data, result)
        raise ValueError("token password protected finding")

    def compute(data):
        db.write(fresh_db, lambda c: c.exec_driver_sql("SELECT 1"))
        return 7

    try:
        for t, expected in [
            (1, True),
            (1000, False),
            (1001, True),
            (3000, False),
            (3001, True),
            (99999, False),
        ]:
            w = Worker(fresh_db, lambda t=t: t)
            w.register("reassessment", Handler(lambda c, d: 1, compute, bad))
            assert w.once() == expected
        assert inspect_health(fresh_db).failed_tasks == 1
        with db.connect(fresh_db) as c:
            assert assessment_status(c, "run", "device") == "Reassessment failed"
            assert c.exec_driver_sql("SELECT count(*) FROM core_change_event").scalar() == 0
        text = (tmp_path / "worker.jsonl").read_text()
        assert "protected" not in text and "password" not in text and "token" not in text
        assert [json.loads(l)["event"] for l in text.splitlines()] == [
            "task.queued",
            "task.queued",
            "task.failed",
        ]
    finally:
        for handler in list(logs.logger.handlers):
            handler.close()
            logs.logger.removeHandler(handler)


def test_cleanup_and_invalid_run(fresh_db):
    def check(c):
        recorder(c, {}, 1)
        c.exec_driver_sql(
            "INSERT INTO core_change_event(occurred_at,topic,object_id) VALUES(2,'test','new')"
        )
        cleanup(c, DAY_MS + 1)
        assert c.exec_driver_sql("SELECT object_id FROM core_change_event").scalar() == "new"
        with pytest.raises(Exception, match="VERSION_CONFLICT"):
            enqueue(c, "stale", {}, run_id="unknown", version=1)

    db.write(fresh_db, check)
