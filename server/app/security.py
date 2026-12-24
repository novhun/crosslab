"""Secrets, passwords, admin sessions and role checks."""
import hashlib
import hmac
import os
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import config
from .db import get_db, now
from .models import User, UserSession

COOKIE = "crosslab_session"
SESSION_HOURS = 12
ROLES = {"manager": 1, "viewer": 1, "auditor": 1, "operator": 2, "admin": 3}
_hasher = PasswordHasher()
# Verified against when the username does not exist, so both cases take the same time.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


def write_private(path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _load_key() -> bytes:
    path = config.path("secret.key")
    if not path.exists():
        write_private(path, Fernet.generate_key())
    return path.read_bytes().strip()


SECRET = _load_key()
_fernet = Fernet(SECRET)


def encrypt(s: str) -> str:
    return _fernet.encrypt(s.encode()).decode()


def decrypt(s: str) -> str:
    return _fernet.decrypt(s.encode()).decode()


def sign(text: str) -> str:
    return hmac.new(SECRET, text.encode(), hashlib.sha256).hexdigest()


def sha(token: str) -> str:
    """Enough for random 256-bit tokens; passwords go through Argon2."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_password(pw: str) -> str:
    if len(pw) < 10:
        raise HTTPException(422, "Password must be at least 10 characters")
    return _hasher.hash(pw)


def check_password(pw: str, hashed: str | None) -> bool:
    try:
        ok = _hasher.verify(hashed or _DUMMY_HASH, pw)
    except VerificationError:
        return False
    return ok and hashed is not None


def open_session(db: Session, user: User, ip: str) -> str:
    token = new_token()
    db.add(UserSession(token_hash=sha(token), user_id=user.id, ip=ip, expires_at=now() + timedelta(hours=SESSION_HOURS)))
    return token


def session_user(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    s = db.scalar(select(UserSession).where(UserSession.token_hash == sha(token), UserSession.expires_at > now()))
    user = db.get(User, s.user_id) if s else None
    return user if user and user.is_active else None


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = session_user(db, request.cookies.get(COOKIE))
    if not user:
        raise HTTPException(401, "Not signed in")
    return user


def need(role: str):
    def check(user: User = Depends(current_user)) -> User:
        if ROLES[user.role] < ROLES[role]:
            raise HTTPException(403, f"This needs the {role} role")
        return user
    return check


def need_audit(user: User = Depends(current_user)) -> User:
    if user.role not in ("admin", "auditor"):
        raise HTTPException(403, "This needs the admin or auditor role")
    return user


def _technical(user: User = Depends(current_user)) -> User:
    if user.role == "manager":
        raise HTTPException(403, "The manager role can only open reports and productivity")
    return user


def need_history(user: User = Depends(current_user)) -> User:
    """Window titles and visited pages: for the people responsible for staff, not for all of IT."""
    if user.role not in ("admin", "manager"):
        raise HTTPException(403, "This needs the admin or manager role")
    return user


# A manager (HR) sees reports and productivity only; a viewer sees everything technical, read-only.
report_viewer, viewer, operator, admin = current_user, _technical, need("operator"), need("admin")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""
