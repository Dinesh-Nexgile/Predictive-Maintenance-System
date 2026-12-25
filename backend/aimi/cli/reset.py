"""Authenticate a local operator while holding the supervisor's maintenance lock."""

from getpass import getpass
from uuid import uuid4

from fastapi import Request

from aimi.api import create_app
from aimi.core import auth, db
from aimi.core.identity_models import Login
from aimi.pm import reset, runs


def reset_demo(path, fixture, username):
    if not path.is_file():
        raise ValueError("Initialize the demo before switching.")
    app = create_app(path)

    def local(endpoint, headers=()):
        request = Request(
            {
                "type": "http",
                "app": app,
                "client": ("127.0.0.1", 0),
                "method": "POST",
                "headers": [(k.encode(), v.encode()) for k, v in headers],
                "query_string": b"",
                "path": "/api/v1/" + endpoint,
            }
        )
        request.state.correlation_id = str(uuid4())
        request.scope["route"] = request.url
        return request

    credentials = Login(username=username or input("Username: "), password=getpass("Password: "))
    _, token = auth.login(local("auth/login"), credentials)
    try:
        with db.connect(path) as c:
            run = runs.current(c)
        request = local(
            "pm/feed/reset",
            [
                ("cookie", f"{auth.COOKIE}={token}"),
                ("x-csrf-token", auth.csrf(token)),
                ("idempotency-key", str(uuid4())),
                ("if-match", f'"{run["version"]}"'),
            ],
        )
        reset.replace(
            request,
            reset.ResetRequest(
                confirm=True, run_id=run["id"], expected_version=run["version"], fixture=fixture
            ),
        )
    finally:
        db.write(
            path,
            lambda c: c.exec_driver_sql(
                "DELETE FROM core_session WHERE token_hash=?", (auth.digest(token),)
            ),
        )
