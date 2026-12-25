"""Exercise the dedicated HTTP client against an isolated loopback stub."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from aimi.feed.__main__ import Client, ServiceError


def test_reauthenticate_without_reusing_old_cookie_or_csrf(tmp_path):
    path = tmp_path / "accounts"
    path.write_text("ingest_service\tfixture-only\n")
    traffic = []
    statuses = iter([200, 200, 401, 200, 200, 503])

    class Handler(BaseHTTPRequestHandler):
        def dispatch(self):
            size = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(size)) if size else None
            status = next(statuses)
            traffic.append((self.command, self.path, self.headers, body))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            if self.path.endswith("/login"):
                self.send_header("Set-Cookie", f"aimi_session=s{len(traffic)}; HttpOnly")
                result = {"csrf_token": f"c{len(traffic)}"}
            else:
                result = {"run_id": "local", "state": "running", "version": 1}
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())

        do_GET = do_POST = dispatch

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            client = Client(server.server_port, path)
            with pytest.raises(ServiceError) as unauthorized:
                client.tick()
            assert unauthorized.value.status == 401
            assert client.cookie is client.csrf is None
            with pytest.raises(ServiceError) as retry:
                client.tick()
            assert retry.value.status == 503
            assert client.cookie == "aimi_session=s4"
        finally:
            server.shutdown()
            worker.join()
    assert len(traffic) == 6
    for index in (0, 3):
        login, check, reserve = traffic[index : index + 3]
        assert login[:2] == ("POST", "/api/v1/auth/login")
        assert not login[2].get("Cookie") and not login[2].get("X-CSRF-Token")
        assert login[3]["username"] == "ingest_service"
        assert check[:2] == ("GET", "/api/v1/pm/feed/checkpoint")
        assert check[2]["Cookie"] == reserve[2]["Cookie"] == f"aimi_session=s{index + 1}"
        assert reserve[:2] == ("POST", "/api/v1/pm/feed/next")
        assert reserve[2]["X-CSRF-Token"] == f"c{index + 1}"
        assert reserve[2]["Idempotency-Key"]
        assert reserve[3] == {"run_id": "local", "expected_version": 1}


def test_incomplete_service_credentials_and_bad_reservation_fail_closed(tmp_path):
    path = tmp_path / "accounts"
    path.write_text("pm_planner\tfixture-only\n")
    client = Client(0, path)
    with pytest.raises(ServiceError) as denied:
        client.checkpoint()
    assert denied.value.status == 401
    data = {
        "seq": 2,
        "committed_seq": 1,
        "processed_seq": 1,
        "start_at": "2026-06-01T00:30:00Z",
        "end_at": "2026-06-01T01:30:00Z",
    }
    for change in ({"seq": 3}, {"processed_seq": 0}, {"end_at": data["start_at"]}):
        with pytest.raises(ValueError, match="Invalid interval"):
            client.submit({**data, **change})
