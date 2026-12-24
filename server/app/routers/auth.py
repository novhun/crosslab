import hmac
import time
from datetime import timedelta

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import config, version
from ..db import as_dict, get_db, now
from ..models import User, UserSession
from ..security import (COOKIE, ROLES, SESSION_HOURS, admin, check_password, client_ip, current_user, decrypt, encrypt, hash_password,
                        new_token, open_session, sha, write_private)
from ..services import audit
from ..services.alerts import raise_alert

router = APIRouter(tags=["auth"])
HIDDEN = ("password_hash", "totp_secret", "failed_logins")
MAX_FAILS, LOCK_MINUTES = 5, 15
_ip_fails: dict[str, list[float]] = {}


def setup_code() -> str:
    """Printed on the server console; proves that whoever creates the first admin controls the server."""
    path = config.path("setup-code.txt")
    if not path.exists():
        write_private(path, new_token()[:12].encode())
    return path.read_text().strip()


def set_cookie(response: Response, token: str):
    response.set_cookie(COOKIE, token, max_age=SESSION_HOURS * 3600, httponly=True, samesite="strict", secure=config.admin_tls, path="/")


@router.get("/session")
def session_info(request: Request, db: Session = Depends(get_db)):
    if not db.scalar(select(func.count(User.id))):
        return {"setup_required": True, "user": None, "version": version()}
    try:
        user = as_dict(current_user(request, db), *HIDDEN)
    except HTTPException:
        user = None
    return {"setup_required": False, "user": user, "version": version()}


class SetupIn(BaseModel):
    code: str
    username: str = Field(min_length=3, max_length=80)
    full_name: str = ""
    password: str


@router.post("/setup")
def setup(body: SetupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if db.scalar(select(func.count(User.id))):
        raise HTTPException(409, "Setup is already done")
    _check_ip(client_ip(request))
    if not hmac.compare_digest(body.code.strip().encode(), setup_code().encode()):
        _ip_fails.setdefault(client_ip(request), []).append(time.time())
        raise HTTPException(403, "Wrong setup code")
    u = User(username=body.username.strip(), full_name=body.full_name, password_hash=hash_password(body.password), role="admin")
    db.add(u)
    db.flush()
    set_cookie(response, open_session(db, u, client_ip(request)))
    audit.log(db, u.username, "setup", ip=client_ip(request))
    db.commit()
    config.path("setup-code.txt").unlink(missing_ok=True)
    return {"ok": True}


def _check_ip(ip: str):
    recent = [t for t in _ip_fails.get(ip, []) if time.time() - t < 900]
    if recent:
        _ip_fails[ip] = recent
    else:
        _ip_fails.pop(ip, None)
    if len(recent) >= 20:
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")


class LoginIn(BaseModel):
    username: str
    password: str
    otp: str = ""


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    _check_ip(ip)
    u = db.scalar(select(User).where(User.username == body.username.strip()))
    locked = bool(u and u.locked_until and u.locked_until > now())
    ok = check_password(body.password, u.password_hash if u else None) and u.is_active and not locked
    if ok and u.totp_enabled:
        if not body.otp:
            return {"otp_required": True}
        ok = pyotp.TOTP(decrypt(u.totp_secret)).verify(body.otp.strip(), valid_window=1)
    if not ok:
        _ip_fails.setdefault(ip, []).append(time.time())
        if u and not locked:
            u.failed_logins += 1
            if u.failed_logins >= MAX_FAILS:
                u.failed_logins, u.locked_until = 0, now() + timedelta(minutes=LOCK_MINUTES)
                raise_alert(db, "login_lockout", "critical", f"Account {u.username} locked after {MAX_FAILS} failed sign-ins", f"From {ip}", key=u.username)
        audit.log(db, body.username[:80], "login.failed", ip=ip)
        db.commit()
        raise HTTPException(401, "Wrong username, password or code. After 5 wrong tries the account is locked for 15 minutes.")
    u.failed_logins, u.locked_until, u.last_login = 0, None, now()
    set_cookie(response, open_session(db, u, ip))
    audit.log(db, u.username, "login", ip=ip)
    db.commit()
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(UserSession).where(UserSession.token_hash == sha(request.cookies[COOKIE])))
    audit.log(db, user.username, "logout", ip=client_ip(request))
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


class PasswordIn(BaseModel):
    current: str
    new: str


@router.post("/me/password")
def change_password(body: PasswordIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not check_password(body.current, user.password_hash):
        raise HTTPException(403, "Wrong current password")
    user.password_hash = hash_password(body.new)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.token_hash != sha(request.cookies[COOKIE])))
    audit.log(db, user.username, "password.change", ip=client_ip(request))
    db.commit()
    return {"ok": True}


@router.post("/me/totp/start")
def totp_start(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.totp_enabled:
        raise HTTPException(409, "Two-step sign-in is already on")
    secret = pyotp.random_base32()
    user.totp_secret = encrypt(secret)
    db.commit()
    return {"secret": secret, "uri": pyotp.TOTP(secret).provisioning_uri(user.username, issuer_name="CrossLab")}


class OtpIn(BaseModel):
    otp: str
    password: str = ""


@router.post("/me/totp/enable")
def totp_enable(body: OtpIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not user.totp_secret or not pyotp.TOTP(decrypt(user.totp_secret)).verify(body.otp.strip(), valid_window=1):
        raise HTTPException(422, "Wrong code")
    user.totp_enabled = True
    audit.log(db, user.username, "totp.enable", ip=client_ip(request))
    db.commit()
    return {"ok": True}


@router.post("/me/totp/disable")
def totp_disable(body: OtpIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not check_password(body.password, user.password_hash):
        raise HTTPException(403, "Wrong password")
    user.totp_enabled, user.totp_secret = False, None
    audit.log(db, user.username, "totp.disable", ip=client_ip(request))
    db.commit()
    return {"ok": True}


# ---------- user management ----------
class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    full_name: str = ""
    role: str
    password: str = ""
    is_active: bool = True


def _role(r: str) -> str:
    if r not in ROLES:
        raise HTTPException(422, "Unknown role")
    return r


@router.get("/users")
def users(_: User = Depends(admin), db: Session = Depends(get_db)):
    return [as_dict(u, *HIDDEN) for u in db.scalars(select(User).order_by(User.username))]


@router.post("/users")
def add_user(body: UserIn, request: Request, me: User = Depends(admin), db: Session = Depends(get_db)):
    if db.scalar(select(User.id).where(User.username == body.username.strip())):
        raise HTTPException(409, "That username is taken")
    u = User(username=body.username.strip(), full_name=body.full_name, role=_role(body.role), is_active=body.is_active, password_hash=hash_password(body.password))
    db.add(u)
    audit.log(db, me.username, "user.create", u.username, {"role": u.role}, client_ip(request))
    db.commit()
    return as_dict(u, *HIDDEN)


@router.put("/users/{id}")
def edit_user(id: int, body: UserIn, request: Request, me: User = Depends(admin), db: Session = Depends(get_db)):
    u = db.get(User, id) or _missing()
    if u.id == me.id and (body.role != "admin" or not body.is_active):
        raise HTTPException(409, "You cannot take away your own admin access")
    detail = {"role": [u.role, body.role], "active": [u.is_active, body.is_active], "password_reset": bool(body.password)}
    u.full_name, u.role, u.is_active = body.full_name, _role(body.role), body.is_active
    if body.password:
        u.password_hash = hash_password(body.password)
        u.locked_until = None
    if body.password or not body.is_active:
        db.execute(delete(UserSession).where(UserSession.user_id == u.id))
    audit.log(db, me.username, "user.update", u.username, detail, client_ip(request))
    db.commit()
    return as_dict(u, *HIDDEN)


def _missing():
    raise HTTPException(404, "Not found")
