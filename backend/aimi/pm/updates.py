"""Run- and principal-bound keyset cursor for visible operational updates."""

import hashlib
import hmac
from typing import Annotated

from fastapi import APIRouter, Query, Request

from aimi.core import commands, permissions
from aimi.core.auth import COOKIE
from aimi.core.clock import now_ms
from aimi.core.identity import Protected, requires
from aimi.core.wire import Input, Output

from . import runs

router = APIRouter(route_class=Protected, tags=["Operational updates"])


class Change(Input):
    topic: str
    object_id: str


class Updates(Output):
    run_id: str
    after: str
    reload: bool
    items: list[Change]
    feed: runs.FeedView


@router.get("/updates", response_model_exclude_none=True)
@requires(runs.READ)
def updates(
    request: Request, after: Annotated[str | None, Query(max_length=180)] = None
) -> Updates:
    def poll(c, uid):
        scope = permissions.require(c, uid, runs.READ)
        feed = runs.view(c, uid)
        run_id = feed["run_id"]
        secret = request.cookies[COOKIE].encode()

        def cursor(seq, t):
            text = f"{seq}.{t}"
            material = commands.digest([uid, scope.group_json, run_id, text])
            return text + "." + hmac.new(secret, material.encode(), hashlib.sha256).hexdigest()

        now = now_ms()
        latest = c.exec_driver_sql(
            "SELECT coalesce(max(seq),0) FROM core_change_event WHERE asset_group_id IN (SELECT value FROM json_each(?))",
            (scope.group_json,),
        ).scalar()
        reload = False
        changes = {}
        if after:
            try:
                seq, t, signature = after.split(".")
                seq, t = int(seq), int(t)
                if (
                    not signature
                    or not hmac.compare_digest(cursor(seq, t), after)
                    or seq < 0
                    or seq > latest
                    or now - t >= commands.DAY_MS
                    or now < t
                ):
                    reload = True
            except ValueError, TypeError:
                reload = True
            if not reload:
                for topic, key in c.exec_driver_sql(
                    """SELECT topic,object_id FROM core_change_event
                    WHERE asset_group_id IN (SELECT value FROM json_each(?)) AND seq>? AND seq<=?
                    ORDER BY seq LIMIT 1001""",
                    (scope.group_json, seq, latest),
                ):
                    changes[topic, key] = {"topic": topic, "object_id": key}
                if c.exec_driver_sql(
                    """SELECT 1 FROM core_change_event WHERE asset_group_id IN
                    (SELECT value FROM json_each(?)) AND seq>? LIMIT 1 OFFSET 1000""",
                    (scope.group_json, seq),
                ).first():
                    reload = True
                    changes.clear()
        return {
            "run_id": run_id,
            "after": cursor(latest, now),
            "reload": reload,
            "items": list(changes.values()),
            "feed": feed,
        }

    return runs.read(request, poll)
