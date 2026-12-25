"""Account repositories and one-time, local-only synthetic demo credentials."""

import os
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from filelock import FileLock
from sqlalchemy.engine import Connection

from . import auth, db, history, permissions, settings
from .errors import Problem
from .identity_models import CreateUser, EditUser, UserPage, UserView


def create(c: Connection, ctx: history.Actor, body: CreateUser, encoded: str) -> UserView:
    if c.exec_driver_sql("SELECT 1 FROM core_user WHERE username=?", (body.username,)).scalar():
        raise Problem(409, "INVALID_TRANSITION", "Username already in use.")
    uid = str(uuid4())
    c.exec_driver_sql(
        """INSERT INTO core_user
           (id,username,display_name,password_hash,must_change_password,created_at)
           VALUES (?,?,?,?,?,?)""",
        (uid, body.username, body.display_name, encoded, int(body.must_change_password), ctx.at),
    )
    user = auth.user_view(c, uid)
    history.record(c, ctx, "user.create", "user", uid, after=user.model_dump())
    return user


def edit(c: Connection, ctx: history.Actor, previous: UserView, body: EditUser) -> UserView:
    status = body.status or previous.status
    c.exec_driver_sql(
        """UPDATE core_user SET status=?,display_name=?,version=version+1 WHERE id=?""",
        (status, body.display_name or previous.display_name, previous.id),
    )
    if status == "disabled":
        auth.revoke(c, previous.id, ctx.at)
    updated = auth.user_view(c, previous.id)
    history.record(
        c,
        ctx,
        "user.update",
        "user",
        previous.id,
        before=previous.model_dump(),
        after=updated.model_dump(),
    )
    return updated


def page(c: Connection, limit: int, cursor: str | None) -> UserPage:
    # Usernames are immutable, case-insensitively unique and retained when disabled.
    if (
        cursor is not None
        and not c.exec_driver_sql("SELECT 1 FROM core_user WHERE username=?", (cursor,)).scalar()
    ):
        raise Problem(422, "VALIDATION_FAILED", "Invalid account cursor.")
    ids = list(
        c.exec_driver_sql(
            """SELECT id FROM core_user WHERE username>? ORDER BY username LIMIT ?""",
            (cursor or "", limit + 1),
        ).scalars()
    )
    users = [auth.user_view(c, uid) for uid in ids[:limit]]
    roles = c.exec_driver_sql("SELECT * FROM core_role ORDER BY code").mappings()
    groups = c.exec_driver_sql("SELECT * FROM pm_asset_group ORDER BY code").mappings()
    return UserPage(
        items=users,
        total=c.exec_driver_sql("SELECT count(*) FROM core_user").scalar(),
        next_cursor=users[-1].username if len(ids) > limit else None,
        roles=[dict(r) for r in roles if r["code"] in permissions.MATRIX],
        groups=[dict(g) for g in groups],
    )


def create_admin(path: db.PathLike, username: str, password: str) -> str:
    body = CreateUser(
        username=username, display_name=username, password=password, must_change_password=False
    )
    encoded = auth.HASHER.hash(password)

    def install(c: Connection):
        permissions.seed_permissions(c)
        ctx = history.system()
        settings.seed(c, ctx)
        user = create(c, ctx, body, encoded)
        permissions.grant(c, ctx, user.id, "PLATFORM_ADMIN", None, initial=True)
        return user.id

    return db.write(path, install)


def _resume_publication(destination: Path, pending: Path, existing: dict[str, str]) -> None:
    """Recover the interval between a committed seed and publishing its credentials."""
    if pending.is_symlink():
        raise ValueError("Unexpected pending credential file.")
    if not pending.exists():
        return
    prior = destination.read_text(encoding="utf8") if destination.exists() else ""
    staged = pending.read_text(encoding="utf8")
    if not staged.startswith(prior):
        raise FileExistsError("Credential file changed while publishing accounts.")
    entries = {}
    for line in staged[len(prior) :].strip().splitlines():
        name, separator, password = line.partition("\t")
        if (
            not separator
            or not password
            or name.upper() not in permissions.MATRIX
            or name in entries
        ):
            raise ValueError("Invalid pending credential file.")
        entries[name] = password
    if not entries.keys() & existing.keys():
        # No account committed before interruption. Generate fresh credentials.
        pending.unlink()
    elif all(
        name in existing and auth.verify(existing[name], value) for name, value in entries.items()
    ):
        os.replace(pending, destination)
    else:
        raise FileExistsError("Pending credentials do not match the local accounts.")


def seed_accounts(path: db.PathLike, accounts_path: db.PathLike) -> None:
    """Preserve existing users, grants, revocations, settings, and credential file."""
    destination = db.local_path(accounts_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    pending = destination.with_name(destination.stem + ".pending.txt")
    with FileLock(str(destination) + ".lock", timeout=30):
        with db.connect(path) as c:
            existing = dict(
                c.exec_driver_sql("SELECT lower(username),password_hash FROM core_user").all()
            )
        _resume_publication(destination, pending, existing)
        new_accounts = {}
        for role in permissions.MATRIX:
            if role.lower() not in existing:
                password = secrets.token_urlsafe(24)
                body = CreateUser(
                    username=role.lower(),
                    password=password,
                    display_name=role.replace("_", " ").title(),
                    must_change_password=False,
                )
                new_accounts[role] = (body, auth.HASHER.hash(password))

        def provision(c: Connection):
            permissions.seed_permissions(c)
            ctx = history.system()
            settings.seed(c, ctx)
            if not new_accounts:
                return
            for region in ("North", "South"):
                c.exec_driver_sql(
                    "INSERT OR IGNORE INTO pm_asset_group VALUES (?,?,?)",
                    (str(uuid4()), "FLEET-" + region.upper(), "Fleet " + region),
                )
            groups = (
                c.exec_driver_sql(
                    "SELECT id FROM pm_asset_group WHERE code IN ('FLEET-NORTH','FLEET-SOUTH')"
                )
                .scalars()
                .all()
            )
            for role, (body, encoded) in new_accounts.items():
                user = create(c, ctx, body, encoded)
                for group in [None] if role in permissions.GLOBAL else groups:
                    permissions.grant(c, ctx, user.id, role, group, initial=True)

        if not new_accounts:
            db.write(path, provision)
            return
        # Never overwrite a stale or unrelated credentials file for another database.
        if destination.exists() and not existing:
            raise FileExistsError("Credential file already exists for a different database.")
        prior = destination.read_text(encoding="utf8") if destination.exists() else ""
        if prior and not prior.endswith("\n"):
            prior += "\n"
        content = prior + "".join(f"{u.username}\t{u.password}\n" for u, _ in new_accounts.values())
        # Stage and flush first, outside the SQLite transaction. A restart can
        # recover the pending file by verifying the committed account hashes.
        with NamedTemporaryFile(
            "w",
            dir=destination.parent,
            encoding="utf8",
            prefix="demo-accounts-",
            suffix=".txt",
            delete=False,
        ) as output:
            temporary = Path(output.name)
            try:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            except BaseException:
                output.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary, pending)
        finally:
            temporary.unlink(missing_ok=True)
        try:
            db.write(path, provision)
        except Exception:
            pending.unlink(missing_ok=True)
            raise
        os.replace(pending, destination)
