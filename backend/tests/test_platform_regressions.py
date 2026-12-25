"""Wave 1 boundary, replay, queue ordering and restart regressions."""

import json
from unittest.mock import patch

import pytest
from aimi.api import create_app
from aimi.cli import demo, migrate
from aimi.core import commands, db
from aimi.core.clock import parse_instant
from aimi.core.wire import RunCommand
from aimi.worker import queue
from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import ValidationError


@pytest.mark.parametrize("value", ["0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-05:30"])
def test_reject_unserializable_utc(value):
    with pytest.raises(ValueError):
        parse_instant(value)


@pytest.mark.parametrize("value", [" ", "demo", "00000000000000000000000000000000"])
def test_run_command_requires_uuid(value):
    with pytest.raises(ValidationError):
        RunCommand(run_id=value, expected_version=1)


@pytest.mark.parametrize(
    ("body", "headers"),
    [
        ('{"n":1,"n":2}', []),
        ('{"n":NaN}', []),
        ('{"n":1e1000}', []),
        ('{"n":"\\ud800"}', []),
        ("{}", [("Idempotency-Key", "k"), ("Idempotency-Key", "k2")]),
        ("{}", [("If-Match", '"1"'), ("If-Match", '"2"')]),
        ("{}", [("Content-Type", "application/octet-stream")]),
        ("{}", [("Origin", "http://testserver"), ("Origin", "https://bad.invalid")]),
    ],
)
def test_ambiguous_body_or_headers_rejected_before_action(fresh_db, body, headers):
    app = create_app(fresh_db)
    writes = []

    @app.post("/api/v1/test")
    def mutate(data: dict):
        writes.append(data)
        return {"ok": True}

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/test", content=body, headers=[("Content-Type", "application/json"), *headers]
        )
    assert not writes
    assert response.status_code in {400, 403, 422}
    assert response.json()["correlation_id"] == response.headers["X-Correlation-ID"]


def test_protected_body_validation_follows_auth(fresh_db):
    app = create_app(fresh_db)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/admin/users",
            content='{"name":"first","name":"second"}',
            headers={"Content-Type": "application/json"},
        )
    assert response.status_code == 401
    with db.connect(fresh_db) as c:
        assert c.exec_driver_sql("SELECT action FROM core_audit_event").scalar() == "access.denied"


def test_replay_preserves_committed_http_status(fresh_db):
    db.write(
        fresh_db,
        lambda c: c.exec_driver_sql(
            "INSERT INTO core_user(id,username,display_name,password_hash,created_at) "
            "VALUES('owner','test','test','disabled',0)"
        ),
    )
    app = create_app(fresh_db)
    statuses = [202, 200]
    writes = []

    @app.post("/api/v1/pm/new")
    def produce(request: Request):
        status = statuses.pop(0)

        def action():
            writes.append(1)
            return {"id": "committed"}

        return db.write(
            fresh_db, lambda c: commands.execute(c, request, "owner", {}, action, status=status)
        )

    with TestClient(app) as client:
        for _ in range(2):
            response = client.post("/api/v1/pm/new", json={}, headers={"Idempotency-Key": "once"})
            assert response.status_code == 202
            assert response.json() == {"id": "committed"}
    assert len(writes) == 1


def test_late_stale_attempt_cannot_hide_new_success(fresh_db):
    def check(c):
        c.exec_driver_sql(
            "INSERT INTO demo_run(id,seed,fixture,manifest_json,script_digest,state,started_at)"
            " VALUES('run',1,'june','{}',?,'paused',0)",
            ("0" * 64,),
        )

        def lease(n):
            queue.enqueue(
                c,
                "reassessment",
                {"component_id": "one"},
                version=n,
                run_id="run",
                dedupe_key="one",
                now=n,
            )
            return queue.claim(c, n)

        first, second = lease(1), lease(2)
        handler = queue.Handler(lambda c, d: 2, lambda d: 1, lambda *args: None)
        assert queue.finish(c, second, handler, 1, 3)
        assert not queue.finish(c, first, handler, 1, 4)
        assert queue.assessment_status(c, "run", "one") is None

    db.write(fresh_db, check)


def test_worker_rejects_modified_claim_input(fresh_db):
    def check(c):
        queue.enqueue(c, "example", {"id": 1}, version=1, run_id=None, now=0)
        job = queue.claim(c, 0)
        job.data["id"] = 2
        effects = []
        handler = queue.Handler(lambda c, d: 1, lambda d: 1, lambda *args: effects.append(1))
        assert not queue.finish(c, job, handler, 1, 1)
        assert not effects

    db.write(fresh_db, check)


@pytest.mark.parametrize("status", ["running", "queued"])
def test_invalid_task_does_not_block_queue(fresh_db, status):
    def check(c):
        c.exec_driver_sql(
            "INSERT INTO core_task(id,kind,payload_json,not_before_at,created_at,status)"
            " VALUES('broken','test',?,0,0,?)",
            (json.dumps({"version": 0, "input": {}}), status),
        )
        good = queue.enqueue(c, "test", {}, version=1, run_id=None, now=2)
        rejected = []
        assert queue.claim(c, 3, rejected=rejected) is None
        assert rejected == [("broken", "INVALID_TASK")]
        assert queue.claim(c, 3).id == good

    db.write(fresh_db, check)


def test_partial_start_with_existing_feed_resumes_last_checkpoint(tmp_path):
    path = tmp_path / "aimi.db"
    db.initialize(path)
    db.write(
        path,
        lambda c: c.exec_driver_sql(
            "INSERT INTO core_feed(id,scenario_code,scenario_seed,batch_from_at,batch_to_at,batch_no) "
            "VALUES(1,'S02',123,50,150,4)"
        ),
    )
    demo.prepare(tmp_path)
    with db.connect(path) as c:
        assert c.exec_driver_sql(
            "SELECT scenario_seed,batch_to_at,batch_no FROM core_feed"
        ).one() == (123, 150, 4)
        run = c.exec_driver_sql("SELECT seed,id,checkpoint_json FROM demo_run").one()
        assert run.seed == 123
        assert json.loads(run.checkpoint_json) == {"batch_no": 4, "confirmed_at": 150}
    demo.prepare(tmp_path)
    with db.connect(path) as c:
        assert c.exec_driver_sql("SELECT id FROM demo_run").scalar() == run.id


def test_partial_start_rollback_and_pending_review(tmp_path):
    path = tmp_path / "aimi.db"
    db.initialize(path)

    def seed(c):
        c.exec_driver_sql(
            "INSERT INTO core_feed(id,scenario_code,scenario_seed,batch_from_at,batch_to_at,"
            "batch_no,batch_confirmed,items_sent,state) VALUES(1,'S02',123,50,150,4,0,6,'running')"
        )

    db.write(path, seed)
    with (
        patch.object(migrate, "legacy_run", side_effect=RuntimeError("interrupted")),
        pytest.raises(RuntimeError, match="interrupted"),
    ):
        demo.prepare(tmp_path)
    with db.connect(path) as c:
        assert c.exec_driver_sql("SELECT COUNT(*) FROM core_role").scalar() == 0
        assert c.exec_driver_sql("SELECT COUNT(*) FROM demo_run").scalar() == 0
        assert c.exec_driver_sql("SELECT batch_to_at FROM core_feed").scalar() == 150
    demo.prepare(tmp_path)
    with db.connect(path) as c:
        assert c.exec_driver_sql("SELECT batch_no,batch_to_at,state FROM core_feed").one() == (
            3,
            50,
            "paused",
        )
        manifest = json.loads(c.exec_driver_sql("SELECT manifest_json FROM demo_run").scalar())
        assert manifest["source"] == "V3" and manifest["pending_review"]["sent"] == 6
        assert c.exec_driver_sql("SELECT COUNT(*) FROM core_user").scalar() == 0
    assert not (tmp_path / "demo-accounts.txt").exists()
