"""People who sign in at the managed computers, and how long they may use them.

Time is counted per local day. An approved request adds minutes to that day: to the daily allowance and to the
closing hour alike, so "one hour more" means one hour more whatever would have ended the session."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from argon2.exceptions import VerificationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import after_commit, now
from ..models import ComputerUser, Device, DeviceUser, SeatSession, TimeRequest
from ..security import _DUMMY_HASH, _hasher
from . import settings
from .hub import hub

MIN_PASSWORD, MAX_FAILS, LOCK_MINUTES = 8, 5, 15


def local(db: Session, at: datetime | None = None) -> datetime:
    """Local wall time for a stored (naive UTC) time, or for now."""
    return (at or now()).replace(tzinfo=timezone.utc).astimezone(ZoneInfo(settings.get(db, "general").timezone)).replace(tzinfo=None)


def required(db: Session, d: Device) -> bool:
    return wanted(d, settings.get(db, "signin"))


def wanted(d: Device, s) -> bool:
    if d.kind != "agent" or d.signin_mode == "off":
        return False
    return d.signin_mode == "on" or s.enabled and s.department_id in (None, d.department_id)


def assigned(db: Session, d: Device) -> list[int]:
    return list(db.scalars(select(DeviceUser.user_id).where(DeviceUser.device_id == d.id)))


def may_sit(db: Session, d: Device, u: ComputerUser) -> bool:
    people = assigned(db, d)
    return not people or not d.only_assigned or u.id in people


def anybody(db: Session, d: Device | None = None) -> bool:
    """Is there an account that could open this machine? Without one, switching the sign-in on would shut everybody out."""
    users = list(db.scalars(select(ComputerUser).where(ComputerUser.is_active.is_(True))))
    return any(may_sit(db, d, u) for u in users) if d else bool(users)


def people(db: Session) -> dict[str, dict]:
    """{device id: {"seat_user", "assigned"}} for lists of machines."""
    names = {u.id: u.full_name or u.username for u in db.scalars(select(ComputerUser))}
    out: dict[str, dict] = {}
    for x in db.scalars(select(DeviceUser).order_by(DeviceUser.id)):
        out.setdefault(x.device_id, {"seat_user": None, "assigned": []})["assigned"].append({"id": x.user_id, "name": names[x.user_id]})
    for s in db.scalars(select(SeatSession).where(SeatSession.ended_at.is_(None))):
        out.setdefault(s.device_id, {"seat_user": None, "assigned": []})["seat_user"] = names[s.user_id]
    return out


def used_today(db: Session, u: ComputerUser, day: str) -> int:
    return db.scalar(select(func.coalesce(func.sum(SeatSession.seconds), 0)).where(SeatSession.user_id == u.id, SeatSession.day == day))


def allowance(db: Session, u: ComputerUser) -> dict:
    """{"why": None or the reason it is refused, "remaining": seconds or None for no limit, "used", "extra"}"""
    t = local(db)
    day = t.date().isoformat()
    grants = list(db.scalars(select(TimeRequest).where(TimeRequest.user_id == u.id, TimeRequest.day == day, TimeRequest.status == "approved")))
    extra = sum(g.granted for g in grants) * 60
    used = used_today(db, u, day)
    out = {"why": None, "remaining": None, "used": used, "extra": extra, "at": ""}

    def no(why, at=""):
        return {**out, "why": why, "remaining": 0, "at": at or ""}
    if not u.is_active:
        return no("disabled")
    if u.expires_on and u.expires_on < day:
        return no("expired")
    left = []
    today = str(t.weekday()) in u.days.split(",")
    midnight = t.replace(hour=0, minute=0, second=0, microsecond=0)
    clock = lambda v: midnight + timedelta(hours=int(v[:2]), minutes=int(v[3:]))
    # A grant opens the computer from when it was given, also before opening time or on a free day.
    granted_until = max((local(db, g.decided_at) + timedelta(minutes=g.granted) for g in grants), default=None)
    by_grant = granted_until is not None and t < granted_until
    if not today:
        if not by_grant:
            return no("not_today")
        left.append(granted_until - t)
    else:
        if u.start_time and t < clock(u.start_time) and not by_grant:
            return no("too_early", u.start_time)
        if u.end_time:
            end = max(clock(u.end_time) + timedelta(seconds=extra), granted_until or midnight)
            if t >= end:
                return no("hours_over", u.end_time)
            left.append(end - t)
    if u.minutes_per_day:
        quota = u.minutes_per_day * 60 + extra - used
        if quota <= 0:
            return no("used_up")
        left.append(timedelta(seconds=quota))
    if left:
        out["remaining"] = max(0, int(min(left).total_seconds()))
        if not out["remaining"]:
            return no("used_up")
    return out


def active(db: Session, d: Device) -> SeatSession | None:
    return db.scalar(select(SeatSession).where(SeatSession.device_id == d.id, SeatSession.ended_at.is_(None)).order_by(SeatSession.id.desc()).limit(1))


def end(db: Session, s: SeatSession, reason: str) -> None:
    s.ended_at, s.end_reason = now(), reason
    after_commit(db, lambda: hub.publish("seats"))
    after_commit(db, lambda: hub.wake(s.device_id))


def check_password(db: Session, username: str, password: str) -> tuple[ComputerUser | None, str | None]:
    """(user, None) or (None, reason). Five wrong tries lock the account for 15 minutes, wherever they were made."""
    u = db.scalar(select(ComputerUser).where(ComputerUser.username == username.strip().lower()))
    if u and u.locked_until and u.locked_until > now():
        return None, "locked_out"
    try:
        ok = _hasher.verify(u.password_hash if u else _DUMMY_HASH, password) and u is not None
    except VerificationError:
        ok = False
    if ok:
        u.failed_logins, u.locked_until = 0, None
        return u, None
    if u:
        u.failed_logins += 1
        if u.failed_logins >= MAX_FAILS:
            u.failed_logins, u.locked_until = 0, now() + timedelta(minutes=LOCK_MINUTES)
    return None, "wrong"


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"The password must have at least {MIN_PASSWORD} characters")
    return _hasher.hash(password)


def state(db: Session, d: Device, s: SeatSession | None, a: dict | None = None, why: str = "") -> dict:
    if not s:
        return {"user": None, "why": why, "at": (a or {}).get("at", "")}
    u = db.get(ComputerUser, s.user_id)
    a = a or allowance(db, u)
    asked = db.scalar(select(TimeRequest).where(TimeRequest.user_id == u.id, TimeRequest.day == local(db).date().isoformat()).order_by(TimeRequest.id.desc()).limit(1))
    return {"user": u.full_name or u.username, "username": u.username, "remaining": a["remaining"], "request": asked and {"id": asked.id, "status": asked.status, "minutes": asked.granted or asked.minutes}}


def sign_in(db: Session, d: Device, u: ComputerUser) -> dict:
    a = allowance(db, u)
    if a["why"]:
        return {"ok": False, "code": a["why"], "at": a["at"]}
    if not may_sit(db, d, u):
        return {"ok": False, "code": "not_here"}
    # One seat per person: signing in here ends it elsewhere. And one person per machine.
    for s in db.scalars(select(SeatSession).where((SeatSession.user_id == u.id) | (SeatSession.device_id == d.id), SeatSession.ended_at.is_(None))):
        end(db, s, "elsewhere" if s.device_id != d.id else "signed_out")
    s = SeatSession(user_id=u.id, device_id=d.id, day=local(db).date().isoformat(), started_at=now(), last_seen=now(), seconds=0)
    db.add(s)
    db.flush()
    after_commit(db, lambda: hub.publish("seats"))
    return {"ok": True, "state": state(db, d, s, a)}


def sync(db: Session, d: Device, seconds: float) -> dict:
    """The agent counts, because it goes on while the network is down; but never more than the time that has passed."""
    s = active(db, d)
    if not s:
        last = db.scalar(select(SeatSession).where(SeatSession.device_id == d.id).order_by(SeatSession.id.desc()).limit(1))
        return state(db, d, None, why=last.end_reason if last and last.ended_at and now() - last.ended_at < timedelta(minutes=2) else "")
    t = now()
    s.seconds += int(max(0, min(seconds, (t - s.last_seen).total_seconds() + 5)))
    s.last_seen = t
    today = local(db).date().isoformat()
    if s.day != today:  # past midnight: the new day has its own allowance
        user_id = s.user_id
        end(db, s, "midnight")
        s = SeatSession(user_id=user_id, device_id=d.id, day=today, started_at=t, last_seen=t, seconds=0)
        db.add(s)
    db.flush()
    u = db.get(ComputerUser, s.user_id)
    a = allowance(db, u)
    if not a["why"] and not may_sit(db, d, u):
        a = {**a, "why": "not_here"}
    if a["why"]:
        end(db, s, a["why"])
        return state(db, d, None, a, a["why"])
    return state(db, d, s, a)


def ask(db: Session, d: Device, u: ComputerUser, minutes: int, reason: str) -> dict:
    from .alerts import raise_alert
    day = local(db).date().isoformat()
    if db.scalar(select(TimeRequest.id).where(TimeRequest.user_id == u.id, TimeRequest.status == "pending", TimeRequest.day == day).limit(1)):
        return {"ok": False, "code": "already_asked"}
    if db.scalar(select(func.count(TimeRequest.id)).where(TimeRequest.user_id == u.id, TimeRequest.day == day)) >= 10:
        return {"ok": False, "code": "too_many"}
    r = TimeRequest(user_id=u.id, device_id=d.id, day=day, minutes=minutes, reason=reason[:255])
    db.add(r)
    db.flush()
    raise_alert(db, "time_request", "warning", f"{u.full_name or u.username} asks for {minutes} more minutes", f"{reason}\nBot: /approve {r.id} or /deny {r.id}".strip(), d, str(r.id))
    after_commit(db, lambda: hub.publish("seats"))
    return {"ok": True, "id": r.id}


def decide(db: Session, r: TimeRequest, by: str, minutes: int) -> None:
    """minutes 0 refuses."""
    from .alerts import clear_alert
    if r.status != "pending":
        raise ValueError("This request was already answered")
    if r.day != local(db).date().isoformat():
        raise ValueError("This request was for another day")
    r.status, r.granted, r.decided_by, r.decided_at = "approved" if minutes else "denied", minutes, by, now()
    d = db.get(Device, r.device_id) if r.device_id else None
    if d:
        clear_alert(db, "time_request", d, str(r.id))
        after_commit(db, lambda: hub.wake(d.id))
    after_commit(db, lambda: hub.publish("seats"))


def clean_up(db: Session) -> None:
    for s in db.scalars(select(SeatSession).where(SeatSession.ended_at.is_(None), SeatSession.last_seen < now() - timedelta(hours=24))):
        s.ended_at, s.end_reason = s.last_seen, "lost"
    today = local(db).date().isoformat()
    for r in db.scalars(select(TimeRequest).where(TimeRequest.status == "pending", TimeRequest.day < today)):
        r.status = "expired"
