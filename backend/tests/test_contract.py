import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from aimi.api import MAX_BYTES, create_app
from aimi.core import commands, db
from aimi.core.clock import iso, parse_instant
from aimi.core.errors import Problem
from aimi.core.wire import Estimate, Measurement, RunCommand
from fastapi import Request
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError


def test_openapi(fresh_db):
    locked = json.loads((Path(__file__).parents[1] / "openapi.json").read_text("utf8"))
    assert create_app(fresh_db).openapi() == locked
    assert all(p == "/health" or p.startswith("/api/v1/") for p in locked["paths"])


def test_time_and_nullable_units(clocks):
    start = "2026-06-01T06:00:00+05:30"
    assert parse_instant(start) == clocks.synthetic() != clocks.real()
    r = Measurement(
        basis="recorded",
        value=0.0,
        unit="deg C",
        observed_at=start,
        received_at="2026-06-01T06:01:00+05:30",
        as_of=start,
    ).model_dump()
    assert r["as_of"] == r["observed_at"] == "2026-06-01T00:30:00.000Z"
    assert r["received_at"] != r["observed_at"] and r["value"] == 0
    obj = Estimate(
        usage=0.0,
        usage_unit="h",
        minutes=0,
        minor_units=None,
        basis="estimated",
        site_date="2026-06-01",
        currency="INR",
    )
    assert Estimate.model_validate_json(obj.model_dump_json()).minor_units is None
    for v in (0, "1", True):
        with pytest.raises(ValidationError):
            RunCommand(run_id="demo", expected_version=v)


@given(st.integers(-2_000_000_000_000, 3_000_000_000_000))
def test_utc_preserves_milliseconds(ms):
    assert parse_instant(iso(ms)) == ms


@pytest.mark.parametrize(
    "bad", ["2026-06-01T12:00:00", "2026-06-01", 1780000000, "2026-06-01T12:00:00+00:66"]
)
def test_bad_time(bad):
    with pytest.raises(ValueError):
        parse_instant(bad)


def test_error_and_binary_contract(fresh_db, tmp_path):
    root = tmp_path / "site"
    root.mkdir()
    (root / "index.html").write_text("<app-root ngCspNonce=__AIMI_CSP_NONCE__>")
    (root / "image.png").write_bytes(b"image")
    app = create_app(fresh_db, root)

    @app.post("/_failure")
    def fail():
        raise RuntimeError("SELECT private FROM confidential")

    with TestClient(app) as client:
        res = client.get("/admin/users")
        assert "__AIMI" not in res.text and "nonce-" in res.headers["Content-Security-Policy"]
        assert res.text != client.get("/").text
        binary = client.get("/image.png")
        assert binary.content == b"image" and binary.headers["X-Data-Origin"] == "synthetic"
        assert client.get("/aimi.db").status_code == 404
        login = "/api/v1/auth/login"
        for code, r in [
            (404, client.get("/api/v1/unknown")),
            (413, client.post(login, content=b"x" * (MAX_BYTES + 1))),
            (415, client.post(login, content=b"PK", headers={"content-type": "application/zip"})),
            (422, client.post(login, json={"username": "x", "password": "private", "extra": 1})),
            (403, client.post(login, json={}, headers={"Origin": "https://example.invalid"})),
            (500, client.post("/_failure")),
        ]:
            assert r.status_code == code
            assert r.headers["content-type"] == "application/problem+json"
            assert r.headers["cache-control"] == "no-store"
            assert r.json()["correlation_id"] == r.headers["x-correlation-id"]
            assert r.json()["data_origin"] == "synthetic"
            assert "private" not in r.text
        assert client.get("/health").json()["data_origin"] == "synthetic"


def test_loopback_is_enforced_before_auth(fresh_db):
    app = create_app(fresh_db)
    with TestClient(app, base_url="http://127.0.0.1", client=("192.0.2.5", 3210)) as remote:
        assert remote.get("/health").status_code == 403
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 3210)) as local:
        assert local.get("/health").status_code == 200
        assert local.get("/health", headers={"Host": "unexpected.invalid"}).status_code == 403


def request(key, version=1):
    headers = [(b"if-match", f'"{version}"'.encode())]
    if key:
        headers.append((b"idempotency-key", key.encode()))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/pm/example",
            "query_string": b"",
            "headers": headers,
        }
    )


def test_atomic_replay_and_run_fencing(fresh_db, next_id, monkeypatch):
    uid, run = next_id(), next_id()

    def seed(c):
        c.exec_driver_sql(
            "INSERT INTO core_user(id,username,display_name,password_hash,created_at) "
            "VALUES(?,?,?,?,0)",
            (uid, "test", "test", "disabled"),
        )
        c.exec_driver_sql(
            "INSERT INTO demo_run(id,seed,fixture,manifest_json,script_digest,state,started_at) "
            "VALUES(?,1,'june','{}',?,'ready',0)",
            (run, "0" * 64),
        )

    db.write(fresh_db, seed)

    def command(key="key", payload=1, version=1, scope=True, run_id=run, permanent=None):
        def apply(c):
            if not scope:
                raise Problem(403, "PERMISSION_DENIED")

            def once():
                commands.match(
                    request(key, version),
                    c.exec_driver_sql("SELECT version FROM demo_run").scalar(),
                )
                c.exec_driver_sql("UPDATE demo_run SET version=version+1")
                return {"id": next_id(), "data_origin": "synthetic"}

            return commands.execute(
                c,
                request(key, version),
                uid,
                {"n": payload},
                once,
                run_id=run_id,
                expected_version=version,
                permanent_lookup=permanent,
            )

        return db.write(fresh_db, apply)

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(command, ["key", "key"])
    assert first == second
    for kwargs, code in [
        ({"payload": 2}, "IDEMPOTENCY_MISMATCH"),
        ({"key": "new"}, "VERSION_CONFLICT"),
        ({"scope": False}, "PERMISSION_DENIED"),
        ({"run_id": next_id()}, "VERSION_CONFLICT"),
        ({"key": None}, "VALIDATION_FAILED"),
    ]:
        with pytest.raises(Problem, match=code):
            command(**kwargs)
    with db.connect(fresh_db) as c:
        assert c.exec_driver_sql("SELECT version FROM demo_run").scalar() == 2
        assert c.exec_driver_sql("SELECT COUNT(*) FROM core_idempotency").scalar() == 1
    later = commands.now_ms() + commands.DAY_MS + 1
    monkeypatch.setattr(commands, "now_ms", lambda: later)
    assert command(permanent=lambda conn, digest: first) == first
    assert command(version=2) != first
