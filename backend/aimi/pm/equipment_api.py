"""Shared transaction, authentication and origin handling for the equipment endpoints."""

from fastapi import APIRouter, Depends
from fastapi.security import APIKeyCookie

from aimi.core import auth, commands, db, history, permissions
from aimi.core.clock import synthetic_ms
from aimi.core.errors import Problem
from aimi.core.identity import Protected


def routes(tag):
    return APIRouter(
        tags=[tag],
        route_class=Protected,
        dependencies=[Depends(APIKeyCookie(name=auth.COOKIE, auto_error=False))],
    )


def now(c):
    cutoff = synthetic_ms(c)
    if cutoff is None:
        raise Problem(409, "INVALID_TRANSITION", "Initialize the synthetic clock first.")
    return cutoff


def transact(request, payload, operation, *, created=False, preflight=None):
    def apply(c):
        user = auth.authenticate(c, request)
        scope = permissions.require(c, user.user_id, request.scope["endpoint"].permission)
        if preflight:
            preflight(c, scope)
        run = c.exec_driver_sql("SELECT id,version FROM demo_run").first()
        supplied = payload.get("run_id")
        if supplied is not None:
            permissions.require(c, user.user_id, "pm.feed.run")

        def action():
            if (
                supplied is None
                and c.exec_driver_sql(
                    "SELECT 1 FROM demo_batch WHERE state<>'committed' LIMIT 1"
                ).first()
            ):
                raise Problem(409, "INVALID_TRANSITION", "Wait for the current feed batch.")
            return operation(c, history.actor(request))

        return commands.execute(
            c,
            request,
            user.user_id,
            payload,
            action,
            status=201 if created else 200,
            run_id=supplied,
            expected_version=payload.get("expected_version"),
            namespace_run_id=run.id if run and not supplied else None,
        )

    return db.write(request.app.state.db_path, apply)
