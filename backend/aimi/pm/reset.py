"""Exclusive, fail-closed fixture switching shared by HTTP and the stopped CLI."""

import json
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Request
from filelock import FileLock, Timeout

from aimi.core import auth, backup, commands, db, history, permissions
from aimi.core.db.schema import check_integrity
from aimi.core.errors import Problem
from aimi.core.identity import EDIT, Protected
from aimi.core.wire import Output, RunCommand

from . import fixtures, runs

router = APIRouter(route_class=Protected, tags=["Simulation"])


class ResetRequest(RunCommand):
    confirm: bool
    fixture: str | None = None


class ResetReceipt(Output):
    signed_out: bool


@contextmanager
def exclusive(state):
    with state.drain:
        if state.resetting:
            raise Problem(503, "DEMO_RESETTING", retry_after=2)
        state.resetting = True
    try:
        with state.drain:
            if not state.drain.wait_for(lambda: state.active == 1, timeout=15):
                raise Problem(503, "DATABASE_BUSY", retry_after=2)
        with FileLock(str(state.db_path.parent / "maintenance.lock"), timeout=0):
            yield
    except Timeout:
        raise Problem(503, "DATABASE_BUSY", retry_after=2) from None
    finally:
        with state.drain:
            state.resetting = False
            state.drain.notify_all()


def _authorize(c, request, body):
    user = auth.authenticate(c, request)
    rights = permissions.scopes_for(c, user.user_id)
    run = runs.current(c)
    permissions.require_run(c, user.user_id, runs.groups(c), reset=True)
    if not body.confirm:
        raise Problem(422, "VALIDATION_FAILED", "Confirm archival and sign-out before resetting.")
    target = getattr(body, "fixture", None)
    if target is None:
        target = run["fixture"]
    if target not in fixtures.FIXTURES:
        raise Problem(422, "VALIDATION_FAILED", "Choose a supported fixture.")
    if target not in runs.fixture_options(c, rights):
        raise Problem(403, "PERMISSION_DENIED")
    if runs.owned(c):
        raise Problem(409, "INVALID_TRANSITION", "Wait for the reserved interval to finish.")
    commands.match(request, run["version"])
    # The prior file remains usable if seeding or replacement fails.
    if run["state"] == "running":
        runs.apply_control(c, "pause", {}, history.actor(request))
    receipt = {"target": target, "seed": run["seed"], "run_no": runs.feed_row(c)["run_no"] + 1}
    if getattr(body, "action", None) == "replay":
        permissions.require_run(c, user.user_id, runs.groups(c))
        playback = runs.checkpoint(run).get("playback", {})
        if (
            playback.get("state") not in ("done", "stopped")
            or playback["planner_id"] != user.user_id
        ):
            raise Problem(409, "INVALID_TRANSITION")
        # Only the action timetable and comparison digest cross this boundary.
        # No old IDs, authorizations or operational records survive replacement.
        receipt["reason"] = history.required_reason(body.reason)
        receipt["replay"] = {
            "mode": playback["mode"],
            "script_digest": playback["script_digest"],
            "trace": playback["trace"],
            "result_digest": playback["facts"].get("result_digest"),
        }
    return receipt


def _candidate(path, archive, actor, receipt, new_id):
    db.initialize(path)

    def build(c):
        # Copy the security boundary from the sealed snapshot, never its sessions,
        # operational rows, command receipts, jobs, or change cursors.
        for table in (
            "core_user",
            "core_role",
            "core_permission",
            "core_role_permission",
            "pm_asset_group",
            "core_role_assignment",
            "core_setting",
        ):
            records = src.execute(f"SELECT * FROM {table}").fetchall()
            if records:
                placeholders = ",".join(["?"] * len(records[0]))
                c.exec_driver_sql(f"INSERT INTO {table} VALUES({placeholders})", records)
        history.record(
            c,
            actor,
            "feed.reset",
            "run",
            new_id,
            after={
                "archive": archive.name,
                "run_no": receipt["run_no"],
                "reason": receipt.get("reason"),
            },
            notify=False,
        )
        target = receipt["target"]
        previous = set(c.exec_driver_sql("SELECT id FROM pm_asset_group").scalars())
        selected = set(fixtures.ensure_groups(c, target).values())
        if selected - previous:
            permissions.require(c, actor.uid, runs.RESET)
            # Grant only new synthetic groups to the originating demo accounts.
            # A disabled role or a previous revocation must never be recreated.
            for role in permissions.MATRIX.keys() - permissions.GLOBAL:
                uid = c.exec_driver_sql(
                    """SELECT u.id FROM core_user u JOIN core_role_assignment a
                    ON u.id=a.user_id WHERE u.username=? AND u.status='active'
                    AND a.role_code=? AND a.revoked_at IS NULL
                    AND NOT EXISTS(SELECT 1 FROM core_role_assignment old WHERE old.user_id=u.id
                       AND old.role_code=? AND old.revoked_at IS NOT NULL) LIMIT 1""",
                    (role.lower(), role, role),
                ).scalar()
                if uid:
                    for group in sorted(selected - previous):
                        permissions.grant(c, actor, uid, role, group)
        fixtures.seed(c, target, new_id, receipt["seed"])
        if replay := receipt.get("replay"):
            cp = runs.checkpoint(runs.current(c))
            cp["replay"] = replay
            c.exec_driver_sql("UPDATE demo_run SET checkpoint_json=?", (json.dumps(cp),))
        # Only frozen revisions identically installed in the destination can serve results.
        catalogue = dict(c.exec_driver_sql("SELECT id,digest FROM demo_profile").all())
        for version in src.execute("""SELECT v.*,p.digest FROM pm_model_version v
                JOIN demo_profile p ON v.profile_id=p.id"""):
            if catalogue.get(version[-2]) == version[-1]:
                columns = ",".join("?" for _ in version[:-1])
                c.exec_driver_sql(
                    f"INSERT INTO pm_model_version VALUES({columns})", tuple(version[:-1])
                )
        c.exec_driver_sql("UPDATE core_feed SET run_no=?", (receipt["run_no"],))
        if selected != runs.groups(c):
            raise ValueError("FIXTURE_SCOPE")
        permissions.require_run(c, actor.uid, selected, reset=True)

    # Copy grants and compatible model versions from the same sealed snapshot.
    with backup._snapshot(archive) as src:
        db.write(path, build)
    verify_seed(path, new_id, receipt)


def verify_seed(path, new_id, receipt):
    with db.connect(path) as c:
        check_integrity(c, 3)
        manifest = fixtures.load_manifest(c)
        feed = runs.feed_row(c)
        if (
            runs.current(c)["id"] != new_id
            or feed["run_no"] != receipt["run_no"]
            or feed["state"] != "paused"
            or feed["batch_no"]
            or feed["batch_to_at"] != fixtures.START
            or manifest["fixture"] != receipt["target"]
            or c.exec_driver_sql(
                "SELECT 1 FROM core_session UNION ALL SELECT 1 FROM core_task"
            ).first()
            or c.exec_driver_sql(
                "SELECT action FROM core_audit_event ORDER BY seq LIMIT 1"
            ).scalar()
            != "feed.reset"
        ):
            raise ValueError("RESET_VERIFICATION_FAILED")


def replace(request, body):
    path = Path(request.app.state.db_path)

    def authorize(c):
        user = auth.authenticate(c, request)
        permissions.require_run(c, user.user_id, runs.groups(c), reset=True)
        # A failed replacement may leave a preparation receipt in the old
        # file. Revalidate ownership, state and target even on such a retry.
        receipt = commands.execute(
            c,
            request,
            user.user_id,
            body.model_dump(),
            lambda: _authorize(c, request, body),
            run_id=body.run_id,
            expected_version=body.expected_version,
        )
        if hasattr(request.state, "replay_status"):
            return _authorize(c, request, body)
        return receipt

    try:
        with FileLock(str(path.parent / "worker.lock"), timeout=15):
            receipt = db.write(path, authorize)
            actor = history.actor(request)
            archive = backup.backup(path)
            backup.verify_archive(archive)
            new_id = str(uuid4())
            with tempfile.TemporaryDirectory(prefix=".seed-", dir=path.parent) as tmp:
                candidate = Path(tmp) / "candidate.db"
                _candidate(candidate, archive, actor, receipt, new_id)
                backup._replace(candidate, path)
                try:
                    verify_seed(path, new_id, receipt)
                except Exception:
                    backup.recover_upgrade(archive, path)
                    raise
    except Problem:
        raise
    except Exception as exc:
        raise Problem(
            503,
            "DATABASE_BUSY",
            "Reset failed. Check local space and the verified archive before retrying.",
        ) from exc
    return {"signed_out": True}


@router.post("/feed/reset", dependencies=EDIT)
def reset(request: Request, body: ResetRequest) -> ResetReceipt:
    def check(c, uid):
        permissions.require_run(c, uid, runs.groups(c), reset=True)

    runs.read(request, check)
    with exclusive(request.app.state):
        return replace(request, body)
