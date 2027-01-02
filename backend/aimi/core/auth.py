"""Local Argon2id credentials and server-side, immediately revocable sessions."""

import hashlib
import hmac
import json
import math
import secrets
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Request
from sqlalchemy.engine import Connection

from . import db, history, permissions
from .clock import iso, now_ms
from .errors import Problem
from .identity_models import GroupView, Login, SessionView, UserView

COOKIE = "aimi_session"
IDLE_MS = 60 * 60_000
ABSOLUTE_MS = 12 * IDLE_MS
LOCK_MS = 60_000
HASHER = PasswordHasher(type=Type.ID)


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def csrf(token: str) -> str:
    # Only the browser knows the 256-bit token. Reproduce the same CSRF value
    # on a hard reload without persisting a plaintext secret or breaking other tabs.
    return hmac.new(token.encode(), b"aimi:csrf:v1", hashlib.sha256).hexdigest()


def verify(encoded: str, password: str) -> bool:
    try:
        return HASHER.verify(encoded, password)
    except VerificationError, InvalidHashError:
        return False


def user_view(c: Connection, uid: str) -> UserView:
    row = (
        c.exec_driver_sql(
            """SELECT id,username,display_name,status,must_change_password,version
           FROM core_user WHERE id=?""",
            (uid,),
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise Problem(404, "NOT_FOUND")
    assignments = c.exec_driver_sql(
        """SELECT id,role_code,asset_group_id FROM core_role_assignment
           WHERE user_id=? AND revoked_at IS NULL ORDER BY role_code,asset_group_id""",
        (uid,),
    ).mappings()
    return UserView(
        **{**row, "must_change_password": bool(row["must_change_password"])},
        assignments=[dict(a) for a in assignments],
    )


def revoke(c: Connection, uid: str, at: int) -> None:
    c.exec_driver_sql(
        "UPDATE core_session SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL",
        (at, uid),
    )


@dataclass(frozen=True)
class Principal:
    user_id: str
    token_hash: str
    roles: tuple[str, ...]
    expires_at: int
    last_seen_at: int
    must_change: bool


def authenticate(
    c: Connection, request: Request, *, allow_change: bool = False, touch: bool = False
) -> Principal:
    """Recheck this inside every write transaction, including command replays."""
    token = request.cookies.get(COOKIE)
    if not token:
        raise Problem(401, "SESSION_EXPIRED")
    at = now_ms()
    hashed = digest(token)
    row = (
        c.exec_driver_sql(
            """SELECT s.user_id,s.csrf_hash,s.expires_at,s.last_seen_at,u.must_change_password
           FROM core_session s JOIN core_user u ON u.id=s.user_id
           WHERE s.token_hash=? AND s.revoked_at IS NULL AND u.status='active'
             AND s.expires_at>? AND s.last_seen_at>?""",
            (hashed, at, at - IDLE_MS),
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise Problem(401, "SESSION_EXPIRED")
    uid = row["user_id"]
    roles = permissions.roles_for(c, uid)
    request.state.user_id = uid
    request.state.roles = roles
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        supplied = request.headers.getlist("X-CSRF-Token")
        if len(supplied) != 1 or not hmac.compare_digest(digest(supplied[0]), row["csrf_hash"]):
            raise Problem(403, "CSRF_FAILED")
    if row["must_change_password"] and not allow_change:
        raise Problem(403, "PERMISSION_DENIED", "Change your password to continue.")
    seen = row["last_seen_at"]
    if touch:
        seen = max(at, seen)
        c.exec_driver_sql(
            "UPDATE core_session SET last_seen_at=? WHERE token_hash=?", (seen, hashed)
        )
    return Principal(uid, hashed, roles, row["expires_at"], seen, bool(row["must_change_password"]))


def session_view(c: Connection, uid: str, token: str, seen: int, expires: int) -> SessionView:
    user = user_view(c, uid)
    scopes = {} if user.must_change_password else permissions.scopes_for(c, uid)
    group_ids = sorted({group for ids in scopes.values() for group in ids})
    groups = c.exec_driver_sql(
        """SELECT id,code,name FROM pm_asset_group
           WHERE id IN (SELECT value FROM json_each(?)) ORDER BY name,code""",
        (json.dumps(group_ids),),
    ).mappings()
    dates = c.exec_driver_sql(
        """SELECT u.created_at AS account_created_at, s.created_at AS signed_in_at
           FROM core_session s JOIN core_user u ON u.id=s.user_id
           WHERE s.token_hash=? AND s.user_id=?""",
        (digest(token), uid),
    ).one()
    return SessionView(
        user=user,
        scopes=scopes,
        permissions=sorted(scopes),
        groups=[GroupView(**group) for group in groups],
        account_created_at=iso(dates.account_created_at),
        signed_in_at=iso(dates.signed_in_at),
        csrf_token=csrf(token),
        expires_at=iso(expires),
        idle_expires_at=iso(min(seen + IDLE_MS, expires)),
    )


class MissingAccounts:
    """Mirror lock responses for nonexistent users without storing arbitrary names."""

    def __init__(self):
        self.entries: OrderedDict[str, tuple[int, int]] = OrderedDict()
        self.lock = Lock()

    def failed(self, username: str, at: int) -> int:
        with self.lock:
            key = digest(username.lower())
            count, until = self.entries.pop(key, (0, 0))
            if until <= at:
                count = 1 if until else count + 1
                until = at + LOCK_MS if count >= 5 else 0
            self.entries[key] = (count, until)
            if len(self.entries) > 1024:
                self.entries.popitem(last=False)
            return until


def login(request: Request, body: Login) -> tuple[SessionView, str]:
    path = request.app.state.db_path
    with db.connect(path) as c:
        stored = c.exec_driver_sql(
            "SELECT password_hash FROM core_user WHERE username=?", (body.username,)
        ).scalar()
        # Do the same Argon2id work even if the requested account doesn't exist.
        comparison = (
            stored or c.exec_driver_sql("SELECT password_hash FROM core_user LIMIT 1").scalar()
        )
    if comparison:
        valid = verify(comparison, body.password) and bool(stored)
    else:
        HASHER.hash(body.password)
        valid = False
    factor = getattr(request.app.state, "second_factor", None)
    if factor and valid:
        valid = bool(factor(request, body.username))
    token = secrets.token_urlsafe(32)

    def attempt(c: Connection):
        at = now_ms()
        row = (
            c.exec_driver_sql(
                """SELECT id,status,password_hash,failed_login_count,locked_until_at
               FROM core_user WHERE username=?""",
                (body.username,),
            )
            .mappings()
            .one_or_none()
        )
        uid = row["id"] if row else None
        if uid:
            request.state.user_id = uid
            request.state.roles = permissions.roles_for(c, uid)
        ctx = history.actor(request, at)
        until = row["locked_until_at"] or 0 if row else 0
        if (
            not row
            or until > at
            or not valid
            or row["password_hash"] != stored
            or row["status"] != "active"
        ):
            if not row:
                until = request.app.state.missing_accounts.failed(body.username, at)
            elif until <= at:
                count = 1 if until else row["failed_login_count"] + 1
                until = at + LOCK_MS if count >= 5 else 0
                c.exec_driver_sql(
                    "UPDATE core_user SET failed_login_count=?,locked_until_at=? WHERE id=?",
                    (count, until or None, uid),
                )
            action = "auth.lockout" if until > at else "auth.failed"
            history.record(c, ctx, action, "user", uid or "anonymous", notify=False)
            if until > at:
                return Problem(
                    429,
                    "TOO_MANY_ATTEMPTS",
                    "Try again later.",
                    retry_after=math.ceil((until - at) / 1000),
                )
            return Problem(401, "SESSION_EXPIRED", "Invalid username or password.")
        c.exec_driver_sql(
            "UPDATE core_user SET failed_login_count=0,locked_until_at=NULL WHERE id=?", (uid,)
        )
        old = request.cookies.get(COOKIE)
        if old:
            c.exec_driver_sql(
                "UPDATE core_session SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",
                (at, digest(old)),
            )
        c.exec_driver_sql(
            """INSERT INTO core_session
               (token_hash,user_id,csrf_hash,client_address,created_at,last_seen_at,expires_at)
               VALUES (?,?,?,?,?,?,?)""",
            (digest(token), uid, digest(csrf(token)), ctx.address, at, at, at + ABSOLUTE_MS),
        )
        history.record(c, ctx, "auth.login", "user", uid, notify=False)
        return session_view(c, uid, token, at, at + ABSOLUTE_MS)

    result = db.write(path, attempt)
    if isinstance(result, Problem):
        history.log_security(request, "auth.lockout" if result.status == 429 else "auth.failed")
        raise result
    return result, token


def change_password(request: Request, current: str, new: str) -> None:
    path = request.app.state.db_path
    with db.connect(path) as c:
        user = authenticate(c, request, allow_change=True)
        previous = c.exec_driver_sql(
            "SELECT password_hash FROM core_user WHERE id=?", (user.user_id,)
        ).scalar_one()
    if not verify(previous, current):
        raise Problem(403, "PERMISSION_DENIED", "Incorrect current password.")
    if current == new:
        raise Problem(
            422,
            "VALIDATION_FAILED",
            "Choose a new password.",
            errors=[{"field": "new_password", "message": "Choose a different password."}],
        )
    encoded = HASHER.hash(new)

    def change(c: Connection):
        actor = authenticate(c, request, allow_change=True)
        ctx = history.actor(request)
        count = c.exec_driver_sql(
            """UPDATE core_user SET password_hash=?,must_change_password=0,version=version+1
               WHERE id=? AND password_hash=?""",
            (encoded, actor.user_id, previous),
        ).rowcount
        if count != 1:
            raise Problem(409, "VERSION_CONFLICT")
        revoke(c, actor.user_id, ctx.at)
        history.record(
            c,
            ctx,
            "auth.password",
            "user",
            actor.user_id,
            before={"must_change_password": actor.must_change},
            after={"must_change_password": False},
        )

    db.write(path, change)
