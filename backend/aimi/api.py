"""Loopback API and the production Angular shell, served from one origin."""

import json
import secrets
import threading
import time
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException

from aimi.core import logs
from aimi.core.errors import Problem
from aimi.core.health import Health, inspect_health
from aimi.core.wire import ProblemBody

MAX_BYTES = 1_048_576
READINGS = "/api/v1/pm/readings"


def _unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Repeated field")
    return obj


async def _validate_json(request: Request):
    """Run after the protected route's authentication and before any action."""
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    if (
        request.url.path == READINGS
        and request.headers.get("content-type", "").split(";")[0].strip().lower() == "text/csv"
    ):
        return
    body = await request.body()
    if not body:
        return
    try:
        data = json.loads(body.decode("utf8"), object_pairs_hook=_unique_fields)
        # Reject floating point overflow, non-standard constants and lone surrogates.
        json.dumps(data, allow_nan=False, ensure_ascii=False).encode("utf8")
    except ValueError, RecursionError:
        raise Problem(
            422,
            "VALIDATION_FAILED",
            errors=[{"field": "body", "message": "Use valid UTF-8 JSON with unique fields."}],
        ) from None


def problem_response(request: Request, exc: Problem):
    details = ProblemBody(
        type=f"urn:aimi:problem:{exc.code}",
        status=exc.status,
        code=exc.code,
        title=exc.title,
        correlation_id=request.state.correlation_id,
        errors=exc.extra.get("errors", []),
        current_version=exc.extra.get("current_version"),
        retry_after=exc.extra.get("retry_after"),
    )
    headers = {"Retry-After": str(details.retry_after)} if details.retry_after else {}
    return JSONResponse(
        details.model_dump(exclude_none=True),
        status_code=exc.status,
        media_type="application/problem+json",
        headers=headers,
    )


class LocalBoundary:
    """Cap streamed bodies before the JSON parser. No payload or raw URL in logs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = time.monotonic()
        request = Request(scope)
        headers = Headers(scope=scope)
        nonce = secrets.token_urlsafe(24)
        request.state.correlation_id = str(uuid4())
        request.state.nonce = nonce
        status = None

        async def respond(message):
            nonlocal status
            if message["type"] == "http.response.start":
                if 200 <= message["status"] < 300:
                    message["status"] = getattr(request.state, "command_status", message["status"])
                status = message["status"]
                out = MutableHeaders(scope=message)
                out["X-Correlation-ID"] = request.state.correlation_id
                out["Cache-Control"] = "no-store"
                out["X-Data-Origin"] = "synthetic"
                out["X-Content-Type-Options"] = "nosniff"
                out["Referrer-Policy"] = "no-referrer"
                out["Content-Security-Policy"] = (
                    "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
                    f"form-action 'self'; style-src 'self' 'nonce-{nonce}'; script-src 'self' 'nonce-{nonce}'"
                )
            await send(message)

        state = scope["app"].state
        admitted = False
        try:
            with state.drain:
                if state.resetting:
                    raise Problem(503, "DEMO_RESETTING", retry_after=2)
                state.active += 1
                admitted = True
            if len(headers.getlist("host")) > 1:
                raise Problem(400, "VALIDATION_FAILED")
            test = request.client and request.client.host == "testclient"
            if not test and (
                not request.client
                or request.client.host != "127.0.0.1"
                or request.url.hostname not in {"127.0.0.1", "localhost"}
            ):
                raise Problem(403, "PERMISSION_DENIED")
            if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                reading = request.url.path == READINGS
                limit = 5 * MAX_BYTES if reading else MAX_BYTES
                if any(
                    len(headers.getlist(name)) > 1
                    for name in (
                        "origin",
                        "content-type",
                        "content-length",
                        "idempotency-key",
                        "if-match",
                    )
                ):
                    raise Problem(400, "VALIDATION_FAILED")
                origin = headers.get("origin")
                if origin and origin != f"http://{headers.get('host')}":
                    raise Problem(403, "CSRF_FAILED")
                length = headers.get("content-length")
                if length is not None:
                    if not length.isdecimal() or len(length) > 16:
                        raise Problem(400, "VALIDATION_FAILED")
                    if int(length) > limit:
                        raise Problem(413, "FILE_TOO_LARGE")
                body = bytearray()
                while True:
                    piece = await receive()
                    if piece["type"] == "http.disconnect":
                        return
                    if len(body) + len(piece["body"]) > limit:
                        raise Problem(413, "FILE_TOO_LARGE")
                    body.extend(piece["body"])
                    if not piece.get("more_body"):
                        break
                media = headers.get("content-type", "").split(";")[0].strip().lower()
                if body and media != "application/json" and not (reading and media == "text/csv"):
                    raise Problem(415, "FILE_TYPE_REJECTED")
                consumed = False

                async def replay_body():
                    nonlocal consumed
                    if consumed:
                        return await receive()
                    consumed = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}

                await self.app(scope, replay_body, respond)
            else:
                await self.app(scope, receive, respond)
        except Exception as exc:
            if status is not None:
                raise
            error = exc if isinstance(exc, Problem) else Problem(500, "INTERNAL_ERROR")
            await problem_response(request, error)(scope, receive, respond)
        finally:
            if admitted:
                with state.drain:
                    state.active -= 1
                    state.drain.notify_all()
            logs.event(
                "request",
                correlation_id=request.state.correlation_id,
                user_id=getattr(request.state, "user_id", None),
                route=getattr(scope.get("route"), "path", None),
                duration_ms=round((time.monotonic() - started) * 1000),
                result=status,
            )


def create_app(path, static_dir=None):
    from fastapi.security import APIKeyCookie

    from aimi.core.auth import COOKIE, MissingAccounts
    from aimi.core.identity import router
    from aimi.pm import (
        alerts,
        assets,
        bookings,
        capacity,
        catalogue,
        continuity,
        decisions,
        demand,
        finance,
        forecasts,
        ingest,
        jobs,
        ledger,
        live,
        master,
        models,
        planning,
        plans,
        playback,
        recommendations,
        recurring,
        reports,
        reset,
        resources,
        reviews,
        runs,
        scheduling,
        subsystems,
        updates,
    )

    root = Path(static_dir).resolve() if static_dir else None
    app = FastAPI(
        title="AIMI",
        version="3.2.0",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
        dependencies=[Depends(_validate_json)],
    )
    app.state.db_path = Path(path)
    app.state.drain = threading.Condition()
    app.state.resetting = False
    app.state.active = 0
    app.state.missing_accounts = MissingAccounts()
    playback.install(app)
    live.install(app)
    app.add_middleware(LocalBoundary)

    @app.exception_handler(Problem)
    async def handle(request: Request, exc: Problem):
        return problem_response(request, exc)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code = "NOT_FOUND" if exc.status_code == 404 else "VALIDATION_FAILED"
        return problem_response(request, Problem(exc.status_code, code))

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        # Do not echo input or validation context, even for malformed credentials.
        errors = [
            {
                "field": ".".join(map(str, e["loc"][1:])) or "body",
                "message": e["msg"] if e["type"] != "extra_forbidden" else "Unexpected field.",
            }
            for e in exc.errors()[:20]
        ]
        return problem_response(request, Problem(422, "VALIDATION_FAILED", errors=errors))

    @app.get("/health")
    def health() -> Health:
        from aimi.pm.registry import status

        result = inspect_health(app.state.db_path)
        result.model_status = status(app.state.db_path)
        return result

    problems = {
        code: {"model": ProblemBody, "description": "Application problem"}
        for code in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    }
    app.include_router(router, prefix="/api/v1", responses=problems)
    for module in (
        continuity,
        reviews,
        playback,
        demand,
        plans,
        reports,
        recurring,
        decisions,
        finance,
        jobs,
        alerts,
        recommendations,
        subsystems,
        capacity,
        resources,
        planning,
        scheduling,
        bookings,
        master,
        assets,
        catalogue,
        ingest,
        runs,
        ledger,
        live,
        reset,
        updates,
        forecasts,
        models,
    ):
        dependencies = (
            []
            if module
            in (
                continuity,
                reviews,
                playback,
                demand,
                plans,
                reports,
                recurring,
                decisions,
                finance,
                jobs,
                alerts,
                recommendations,
                subsystems,
                capacity,
                resources,
                planning,
                scheduling,
                bookings,
                master,
                assets,
                catalogue,
                ingest,
                live,
                forecasts,
                models,
            )
            else [Depends(APIKeyCookie(name=COOKIE, auto_error=False))]
        )
        app.include_router(
            module.router, prefix="/api/v1/pm", responses=problems, dependencies=dependencies
        )

    @app.get("/{asset:path}", include_in_schema=False)
    def site(asset: str, request: Request):
        if root is None or asset.split("/")[0].lower() == "api" or "\\" in asset or ":" in asset:
            raise Problem(404, "NOT_FOUND")
        file = (root / asset).resolve()
        if not file.is_relative_to(root) or any(part.startswith(".") for part in asset.split("/")):
            raise Problem(404, "NOT_FOUND")
        if file.suffix and file.name != "index.html":
            if not file.is_file() or file.suffix.lower() not in {
                ".js",
                ".mjs",
                ".css",
                ".ico",
                ".svg",
                ".png",
                ".webp",
                ".jpg",
                ".woff",
                ".woff2",
                ".ttf",
                ".webmanifest",
            }:
                raise Problem(404, "NOT_FOUND")
            return FileResponse(file)
        page = root / "index.html"
        if not page.is_file():
            raise Problem(404, "NOT_FOUND")
        return HTMLResponse(
            page.read_text("utf8").replace("__AIMI_CSP_NONCE__", request.state.nonce)
        )

    schema = app.openapi

    def contract():
        doc = schema()
        for item in doc["paths"].values():
            for operation in item.values():
                for code, response in operation.get("responses", {}).items():
                    if code.isdigit() and int(code) >= 400:
                        content = response.get("content", {})
                        if "application/json" in content:
                            content["application/problem+json"] = content.pop("application/json")
        return doc

    app.openapi = contract
    return app
