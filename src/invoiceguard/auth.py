"""Who is using the app: people, passwords and sign-in sessions.

The name on an approval comes from the signed-in session, never from the request,
so "two different people" (bound B11) means two accounts, not two typed names.

- Passwords are stored as salted scrypt hashes, never as text.
- A session is a random token in a cookie. Only its hash is stored, so a leaked
  database holds nothing that can be used to sign in.
- Five wrong passwords lock that name for a while (kept in memory, per process).
"""

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from invoiceguard.db.models import SignIn, User

SESSION_LENGTH = timedelta(hours=8)  # one working day
MIN_PASSWORD, MAX_PASSWORD = 12, 200
SALT_BYTES, TOKEN_BYTES = 16, 32
# OWASP's scrypt settings for 16 MB of memory per try.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 5
MAX_WRONG, LOCK_SECONDS = 5, 15 * 60


class Role(StrEnum):
    APPROVER = "approver"  # may approve, reject and stop payments
    VIEWER = "viewer"  # may only look


class NotAllowed(ValueError):
    """The account can't be made or changed as asked."""


def name_key(name: str) -> str:
    """Two names that differ only in case or spacing are the same person."""
    return " ".join(name.split()).casefold()


def _scrypt(password: str, salt: bytes) -> str:
    key = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    return key.hex()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    return f"{salt.hex()}${_scrypt(password, salt)}"


def password_fits(password: str, stored: str) -> bool:
    salt, key = stored.split("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), key)


_NOBODY = f"{'00' * SALT_BYTES}${'00' * 64}"  # checked for unknown names, so they take as long


def find_user(session: Session, name: str) -> User | None:
    return session.scalar(select(User).filter_by(name_key=name_key(name)))


def add_user(session: Session, name: str, role: Role, password: str | None) -> User:
    """`password=None` makes an account nobody can sign in to with a password (the demo)."""
    clean = " ".join(name.split())
    if not clean:
        raise NotAllowed("a name is needed")
    if find_user(session, clean) is not None:
        raise NotAllowed(f"{clean} already has an account")
    if password is not None and not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise NotAllowed(f"use {MIN_PASSWORD} to {MAX_PASSWORD} characters for the password")
    user = User(
        name=clean,
        name_key=name_key(clean),
        role=role.value,
        password_hash=None if password is None else hash_password(password),
        disabled=False,
    )
    session.add(user)
    session.flush()
    return user


def disable_user(session: Session, name: str) -> None:
    """Block an account and end its sessions. Kept, because the audit log names it."""
    user = find_user(session, name)
    if user is None:
        raise NotAllowed(f"no account for {name}")
    user.disabled = True
    session.execute(delete(SignIn).where(SignIn.user_id == user.id))


def check_password(session: Session, name: str, password: str) -> User | None:
    user = find_user(session, name)
    stored = user.password_hash if user is not None and user.password_hash else _NOBODY
    fits = password_fits(password, stored)
    return user if user is not None and fits and not user.disabled else None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(session: Session, user: User, now: datetime | None = None) -> str:
    """Sign a person in; returns the token for their cookie. Clears expired sessions."""
    when = now or datetime.now(UTC)
    session.execute(delete(SignIn).where(SignIn.expires_at <= when.isoformat()))
    token = secrets.token_urlsafe(TOKEN_BYTES)
    expires = (when + SESSION_LENGTH).isoformat()
    session.add(SignIn(token_hash=_token_hash(token), user_id=user.id, expires_at=expires))
    session.flush()
    return token


def session_user(session: Session, token: str, now: datetime | None = None) -> User | None:
    when = (now or datetime.now(UTC)).isoformat()
    row = session.get(SignIn, _token_hash(token))
    if row is None or row.expires_at <= when:
        return None
    user = session.get(User, row.user_id)
    return None if user is None or user.disabled else user


def end_session(session: Session, token: str) -> None:
    session.execute(delete(SignIn).where(SignIn.token_hash == _token_hash(token)))


@dataclass
class Lockout:
    """Counts wrong passwords per name, so a password can't be guessed by trying many."""

    clock: Callable[[], float] = time.monotonic
    wrong: dict[str, list[float]] = field(default_factory=dict)

    def locked(self, name: str) -> bool:
        since = self.clock() - LOCK_SECONDS
        self.wrong = {
            k: kept for k, v in self.wrong.items() if (kept := [t for t in v if t > since])
        }
        return len(self.wrong.get(name_key(name), [])) >= MAX_WRONG

    def failed(self, name: str) -> None:
        self.wrong.setdefault(name_key(name), []).append(self.clock())

    def passed(self, name: str) -> None:
        self.wrong.pop(name_key(name), None)
