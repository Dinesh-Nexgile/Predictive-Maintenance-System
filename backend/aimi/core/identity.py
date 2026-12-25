"""Versioned platform API. Authentication runs before parsing protected bodies.

Read responses use one database snapshot. Commands re-authorize in the same lock
as version checks, audit, change notification and the idempotency record.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from fastapi.security import APIKeyCookie
from sqlalchemy.engine import Connection

from . import auth, commands, db, history, identity_accounts, permissions, settings
from .errors import Problem
from .identity_accounts import create_admin, seed_accounts
from .identity_models import (
    AuditPage,
    ChangePassword,
    CreateUser,
    Done,
    EditUser,
    GrantRole,
    Login,
    RevokeRole,
    SessionView,
    SettingView,
    UpdateSetting,
    UserPage,
    UserView,
)

__all__ = ["create_admin", "router", "seed_accounts"]
Limit = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(min_length=1, max_length=120)]
Filter = Annotated[str | None, Query(max_length=120)]
router = APIRouter(tags=["Identity and administration"])


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response) -> SessionView:
    view, token = auth.login(request, body)
    response.set_cookie(
        auth.COOKIE,
        token,
        path="/api/v1",
        httponly=True,
        samesite="strict",
        max_age=auth.ABSOLUTE_MS // 1000,
    )
    return view


def _check(request: Request, c: Connection, permission: str | None, *, touch=False):
    background = request.url.path == "/api/v1/pm/updates" or (
        request.method == "GET" and request.headers.get("X-Background-Refresh") == "1"
    )
    user = auth.authenticate(
        c,
        request,
        allow_change=permission is None and not request.url.path.startswith("/api/v1/pm/"),
        touch=touch and not background,
    )
    return user, permissions.require(c, user.user_id, permission) if permission else None


def _deny(request: Request, code: str):
    ctx = history.actor(request)
    db.write(
        request.app.state.db_path,
        lambda c: history.record(
            c,
            ctx,
            "access.denied",
            "route",
            request.scope["route"].path,
            after={"code": code},
            notify=False,
        ),
    )
    history.log_security(request, "access.denied")


class Protected(APIRoute):
    """Reject invalid sessions, CSRF and wrong roles even on malformed requests."""

    def get_route_handler(self):
        handler = super().get_route_handler()
        permission = getattr(self.endpoint, "permission", None)

        async def checked(request: Request):
            try:
                await run_in_threadpool(
                    db.write,
                    request.app.state.db_path,
                    lambda c: _check(request, c, permission, touch=True),
                )
                return await handler(request)
            except Problem as problem:
                if problem.status in (401, 403):
                    await run_in_threadpool(_deny, request, problem.code)
                raise

        return checked


def requires(permission: str):
    def annotate(endpoint):
        endpoint.permission = permission
        return endpoint

    return annotate


def csrf_header(x_csrf_token: Annotated[str, Header()]):
    """Expose the pre-validation check in OpenAPI."""


def version_header(if_match: Annotated[str | None, Header()] = None):
    """If-Match is checked after replay, returning 409 for missing or stale values."""


def replay_header(idempotency_key: Annotated[str | None, Header()] = None):
    """Admin commands accept optional idempotency keys."""


secured = APIRouter(
    route_class=Protected,
    dependencies=[
        Depends(APIKeyCookie(name=auth.COOKIE, auto_error=False)),
    ],
)
CSRF = [Depends(csrf_header)]
CREATE = [*CSRF, Depends(replay_header)]
EDIT = [*CREATE, Depends(version_header)]


def _read(request: Request, operation: Callable):
    with db.connect(request.app.state.db_path) as c:
        c.exec_driver_sql("BEGIN")
        user, scope = _check(request, c, getattr(request.scope["endpoint"], "permission", None))
        return operation(c, user, scope)


def _command(request: Request, response: Response, body, operation: Callable, *, status=200):
    def apply(c: Connection):
        user, _ = _check(request, c, request.scope["endpoint"].permission)

        def action():
            result = operation(c, history.actor(request))
            return result.model_dump(mode="json")

        return commands.execute(
            c, request, user.user_id, body.model_dump(exclude_unset=True), action, status=status
        )

    view = db.write(request.app.state.db_path, apply)
    response.headers["ETag"] = f'"{view["version"]}"'
    return view


@secured.get("/auth/me")
def me(request: Request) -> SessionView:
    return _read(
        request,
        lambda c, user, _: auth.session_view(
            c, user.user_id, request.cookies[auth.COOKIE], user.last_seen_at, user.expires_at
        ),
    )


@secured.post("/auth/logout", dependencies=CSRF)
def logout(request: Request, response: Response) -> Done:
    def end(c: Connection):
        user = auth.authenticate(c, request, allow_change=True)
        ctx = history.actor(request)
        c.exec_driver_sql(
            "UPDATE core_session SET revoked_at=? WHERE token_hash=?", (ctx.at, user.token_hash)
        )
        history.record(c, ctx, "auth.logout", "user", user.user_id, notify=False)

    db.write(request.app.state.db_path, end)
    response.delete_cookie(auth.COOKIE, path="/api/v1", httponly=True, samesite="strict")
    return Done()


@secured.post("/auth/password", dependencies=CSRF)
def change_password(body: ChangePassword, request: Request, response: Response) -> Done:
    auth.change_password(request, body.current_password, body.new_password)
    response.delete_cookie(auth.COOKIE, path="/api/v1", httponly=True, samesite="strict")
    return Done()


@secured.get("/admin/users")
@requires("core.user.manage")
def users(request: Request, limit: Limit = 50, cursor: Cursor = None) -> UserPage:
    return _read(request, lambda c, *_: identity_accounts.page(c, limit, cursor))


@secured.post("/admin/users", status_code=201, dependencies=CREATE)
@requires("core.user.manage")
def create_user(body: CreateUser, request: Request, response: Response) -> UserView:
    encoded = auth.HASHER.hash(body.password)
    return _command(
        request,
        response,
        body,
        lambda c, ctx: identity_accounts.create(c, ctx, body, encoded),
        status=201,
    )


def _matched_user(c: Connection, request: Request, uid: str):
    previous = auth.user_view(c, uid)
    commands.match(request, previous.version)
    return previous


@secured.patch("/admin/users/{id}", dependencies=EDIT)
@requires("core.user.manage")
def edit_user(id: str, body: EditUser, request: Request, response: Response) -> UserView:
    return _command(
        request,
        response,
        body,
        lambda c, ctx: identity_accounts.edit(c, ctx, _matched_user(c, request, id), body),
    )


@secured.post("/admin/users/{id}/role-assignments", status_code=201, dependencies=EDIT)
@requires("core.role.manage")
def grant(id: str, body: GrantRole, request: Request, response: Response) -> UserView:
    def apply(c: Connection, ctx: history.Actor):
        _matched_user(c, request, id)
        permissions.grant(c, ctx, id, body.role_code, body.asset_group_id)
        return auth.user_view(c, id)

    result = _command(request, response, body, apply, status=201)
    if not hasattr(request.state, "replay_status"):
        history.log_security(request, "role.grant")
    return result


@secured.post("/admin/role-assignments/{id}/revoke", dependencies=EDIT)
@requires("core.role.manage")
def revoke(id: str, body: RevokeRole, request: Request, response: Response) -> UserView:
    def apply(c: Connection, ctx: history.Actor):
        uid = c.exec_driver_sql(
            "SELECT user_id FROM core_role_assignment WHERE id=?", (id,)
        ).scalar()
        if not uid:
            raise Problem(404, "NOT_FOUND")
        _matched_user(c, request, uid)
        permissions.revoke_assignment(c, ctx, id, body.reason)
        return auth.user_view(c, uid)

    result = _command(request, response, body, apply)
    if not hasattr(request.state, "replay_status"):
        history.log_security(request, "role.revoke")
    return result


@secured.get("/admin/settings/{key}")
@requires("core.config.manage")
def get_setting(key: str, request: Request, response: Response) -> SettingView:
    view = _read(request, lambda c, *_: settings.read(c, key))
    response.headers["ETag"] = f'"{view.version}"'
    return view


@secured.put("/admin/settings/{key}", dependencies=EDIT)
@requires("core.config.manage")
def change_setting(
    key: str, body: UpdateSetting, request: Request, response: Response
) -> SettingView:
    def apply(c: Connection, ctx: history.Actor):
        previous = settings.read(c, key)
        commands.match(request, previous.version)
        return settings.update(c, ctx, previous, body)

    return _command(request, response, body, apply)


@secured.get("/admin/audit")
@requires("core.audit.read")
def audit(
    request: Request,
    actor: Filter = None,
    action: Filter = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> AuditPage:
    return _read(
        request,
        lambda c, _, scope: history.search(
            c, scope, actor=actor, action=action, limit=limit, cursor=cursor
        ),
    )


@secured.get("/pm/history")
@requires("pm.history.read")
def scoped_history(
    request: Request,
    actor: Filter = None,
    action: Filter = None,
    asset: Filter = None,
    job: Filter = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> AuditPage:
    return _read(
        request,
        lambda c, _, scope: history.search(
            c, scope, actor=actor, action=action, limit=limit, cursor=cursor, asset=asset, job=job
        ),
    )


router.include_router(secured)
