"""The simulator is a separate, loopback-only HTTP client with no database access."""

import json
import sys
import time
from http.client import HTTPConnection, HTTPException
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from .protocol import milliseconds, payload_digest, wire_rows
from .simulation import generate_slice

PERIOD = 3.0


class ServiceError(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__("Service unavailable")


class Client:
    def __init__(self, port, accounts):
        self.port = port
        self.accounts = accounts
        self.cookie = None
        self.csrf = None

    def request(self, method, path, body=None, *, key=None, version=None):
        client = HTTPConnection("127.0.0.1", self.port, timeout=8)
        headers = {"Accept": "application/json"}
        if version is not None:
            headers["If-Match"] = f'"{version}"'
        if self.cookie:
            headers["Cookie"] = self.cookie
            if method != "GET":
                headers["X-CSRF-Token"] = self.csrf
        if body is not None:
            headers["Content-Type"] = "application/json"
            headers["Idempotency-Key"] = key or str(uuid4())
        try:
            client.request(
                method,
                path,
                headers=headers,
                body=None if body is None else json.dumps(body, allow_nan=False).encode(),
            )
            response = client.getresponse()
            if response.status >= 400:
                if response.status in (401, 403):
                    self.cookie = self.csrf = None
                raise ServiceError(response.status)
            result = json.load(response)
            if path == "/api/v1/auth/login":
                token = SimpleCookie(response.getheader("Set-Cookie"))["aimi_session"].value
                self.cookie = "aimi_session=" + token
                self.csrf = result["csrf_token"]
            return result
        finally:
            client.close()

    def checkpoint(self):
        if not self.cookie:
            with self.accounts.open(encoding="utf8") as credentials:
                password = next(
                    (
                        line.rstrip().split("\t", 1)[1]
                        for line in credentials
                        if line.startswith("ingest_service\t")
                    ),
                    None,
                )
            if not password:
                raise ServiceError(401)
            self.request(
                "POST", "/api/v1/auth/login", {"username": "ingest_service", "password": password}
            )
        return self.request("GET", "/api/v1/pm/feed/checkpoint")

    def submit(self, reservation):
        def internal(obj):
            return {
                k: milliseconds(v) if k.endswith("_at") and isinstance(v, str) else v
                for k, v in obj.items()
            }

        start, end = milliseconds(reservation["start_at"]), milliseconds(reservation["end_at"])
        if (
            reservation["seq"] != reservation["committed_seq"] + 1
            or start >= end
            or reservation["processed_seq"] != reservation["committed_seq"]
        ):
            raise ValueError("Invalid interval")
        result = generate_slice(
            internal(reservation["manifest"]),
            start,
            end,
            [internal(s) for s in reservation["scenarios"]],
            [internal(e) for e in reservation["events"]],
        )
        if result["expected"] != reservation["expected"]:
            raise ValueError("Slot count mismatch")
        rows = wire_rows(result["readings"])
        gaps = wire_rows(result["gaps"])
        statuses = wire_rows(result["statuses"])
        digest = payload_digest(reservation["variant_digest"], rows, gaps, statuses)
        token = reservation["token"]
        seq = reservation["seq"]
        prefix = "/api/v1/pm"
        common = {
            "run_id": reservation["run_id"],
            "expected_version": reservation["version"],
            "seq": seq,
            "token": token,
        }
        imported = self.request(
            "POST",
            prefix + "/readings",
            {**common, "digest": digest, "rows": rows, "gaps": gaps},
            key=token + "-rows",
        )
        for i, item in enumerate(statuses):
            aid = quote(item["asset_id"], safe="")
            fields = {k: v for k, v in item.items() if k != "asset_id"}
            self.request(
                "POST",
                prefix + f"/assets/{aid}/availability",
                {**common, **fields},
                key=f"{token}-status-{i}",
            )
        common.pop("seq")
        return self.request(
            "POST",
            prefix + f"/feed/batches/{seq}/ack",
            dict(
                **common,
                import_id=imported["import_id"],
                digest=digest,
                expected=reservation["expected"],
                received=len(rows),
                missing=len(gaps),
                end_at=reservation["end_at"],
            ),
            key=token + "-ack",
        )

    def tick(self):
        current = self.checkpoint()
        if current["state"] != "running":
            return False
        reservation = self.request(
            "POST",
            "/api/v1/pm/feed/next",
            {"run_id": current["run_id"], "expected_version": current["version"]},
        )
        if not reservation.get("seq"):
            return False
        self.submit(reservation)
        return True


def serve(port: int, stop: Path):
    pulse = stop.parent / "feed.pulse"
    client = Client(port, stop.parent / "demo-accounts.txt")
    try:
        while not stop.exists():
            started = time.monotonic()
            delay = 0.5
            try:
                if not client.accounts.is_file():
                    # A historical installation may have no local service account.
                    # Keep the API usable for administration, never generate anonymously.
                    if client.request("GET", "/health").get("db") != "ok":
                        raise ServiceError(503)
                    delay = 3
                elif client.tick():
                    delay = PERIOD
                pulse.touch()
            except ServiceError as exc:
                if exc.status == 429:
                    delay = 60
                elif exc.status in (401, 403):
                    delay = 3
                if exc.status in (401, 403, 429):
                    # The service is reachable but the account cannot advance the
                    # clock. The separate last-contact field stays unchanged.
                    pulse.touch()
            except OSError, ValueError, HTTPException, KeyError:
                delay = 1
            while not stop.exists() and (remaining := started + delay - time.monotonic()) > 0:
                time.sleep(min(remaining, 0.1))
    finally:
        pulse.unlink(missing_ok=True)


if __name__ == "__main__":
    serve(int(sys.argv[1]), Path(sys.argv[2]))
