"""Computer users: accounts, their requests for more time, and who sits where."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AfterValidator, BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import after_commit, as_dict, get_db
from ..models import ComputerUser, Department, Device, SeatSession, TimeRequest, User
from ..security import admin, client_ip, operator, viewer
from ..services import apps, audit, seats, settings
from ..services.hub import hub
from .crud import Days, Time, _date

router = APIRouter(tags=["computer users"])
HIDDEN = ("password_hash", "failed_logins")


class ComputerUserIn(BaseModel):
    username: str = Field(min_length=2, max_length=80, pattern=r"^[A-Za-z0-9._@-]+$")
    full_name: str = Field("", max_length=120)
    department_id: int | None = None
    password: str = Field("", max_length=200)
    must_change: bool = True
    is_active: bool = True
    days: Days = "0,1,2,3,4,5,6"
    start_time: Time = None
    end_time: Time = None
    minutes_per_day: int = Field(0, ge=0, le=1440)
    expires_on: Annotated[str | None, AfterValidator(_date)] = None
    apps_only: bool = False
    apps: list[Annotated[str, Field(max_length=120)]] = Field([], max_length=200)

    @model_validator(mode="after")
    def _apps(self):
        self.apps = list({a.lower(): a for x in self.apps if (a := x.strip())}.values())
        if any(not a.strip("*?.[] ") for a in self.apps):
            raise ValueError("Enter the name of an app; a * alone would allow everything")
        if self.apps_only and not self.apps:
            raise ValueError("Choose at least one app, or let this person use all apps")
        return self

    @model_validator(mode="after")
    def _hours(self):
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValueError("The end time must be later than the start time")
        return self


def get_user(id: int, db: Session = Depends(get_db)) -> ComputerUser:
    u = db.get(ComputerUser, id)
    if not u:
        raise HTTPException(404, "Not found")
    return u


@router.get("/computer-users")
def computer_users(_: User = Depends(viewer), db: Session = Depends(get_db)):
    names = {d.id: d.name for d in db.scalars(select(Device))}
    here = {s.user_id: s for s in db.scalars(select(SeatSession).where(SeatSession.ended_at.is_(None)))}
    out = []
    for u in db.scalars(select(ComputerUser).order_by(ComputerUser.username)):
        a, s = seats.allowance(db, u), here.get(u.id)
        out.append({**as_dict(u, *HIDDEN), "used": a["used"], "extra": a["extra"], "remaining": a["remaining"], "why": a["why"], "device": names.get(s.device_id) if s else None, "device_id": s.device_id if s else None})
    return {"users": out, "signin": settings.get(db, "signin").model_dump()}


def _apply(db: Session, u: ComputerUser, body: ComputerUserIn) -> None:
    if body.department_id and not db.get(Department, body.department_id):
        raise HTTPException(422, "Unknown department")
    for k, v in body.model_dump(exclude={"password"}).items():
        setattr(u, k, v)
    u.username = body.username.lower()
    if body.password:
        try:
            u.password_hash = seats.hash_password(body.password)
        except ValueError as e:
            raise HTTPException(422, str(e))
        u.failed_logins, u.locked_until = 0, None


def _save(db: Session, request: Request, user: User, action: str, u: ComputerUser, detail) -> dict:
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That username is taken")
    audit.log(db, user.username, f"computer-user.{action}", u.username, detail, client_ip(request))
    after_commit(db, lambda: hub.publish("seats"))
    after_commit(db, hub.wake_all)
    db.commit()
    return as_dict(u, *HIDDEN)


@router.get("/app-choices")
def app_choices(_: User = Depends(viewer), db: Session = Depends(get_db)):
    return apps.choices(db)


@router.post("/computer-users")
def add(body: ComputerUserIn, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    if not body.password:
        raise HTTPException(422, "Choose a first password")
    u = ComputerUser(password_hash="")
    _apply(db, u, body)
    db.add(u)
    return _save(db, request, user, "create", u, body.model_dump(exclude={"password"}))


@router.put("/computer-users/{id}")
def edit(body: ComputerUserIn, request: Request, u: ComputerUser = Depends(get_user), user: User = Depends(admin), db: Session = Depends(get_db)):
    before = as_dict(u, *HIDDEN)
    _apply(db, u, body)
    after = as_dict(u, *HIDDEN)
    return _save(db, request, user, "update", u, {**{k: [before[k], v] for k, v in after.items() if before[k] != v}, "password_reset": bool(body.password)})


@router.delete("/computer-users/{id}")
def remove(request: Request, u: ComputerUser = Depends(get_user), user: User = Depends(admin), db: Session = Depends(get_db)):
    audit.log(db, user.username, "computer-user.delete", u.username, None, client_ip(request))
    db.delete(u)
    after_commit(db, hub.wake_all)
    after_commit(db, lambda: hub.publish("seats"))
    db.commit()
    return {"ok": True}


@router.post("/computer-users/{id}/sign-out")
def sign_out(request: Request, u: ComputerUser = Depends(get_user), user: User = Depends(operator), db: Session = Depends(get_db)):
    for s in db.scalars(select(SeatSession).where(SeatSession.user_id == u.id, SeatSession.ended_at.is_(None))):
        seats.end(db, s, "by_it")
    audit.log(db, user.username, "computer-user.sign-out", u.username, None, client_ip(request))
    db.commit()
    return {"ok": True}


class GiveIn(BaseModel):
    minutes: int = Field(ge=0, le=720)


@router.post("/computer-users/{id}/time")
def give(body: GiveIn, request: Request, u: ComputerUser = Depends(get_user), user: User = Depends(operator), db: Session = Depends(get_db)):
    """More time today without having been asked."""
    if not body.minutes:
        raise HTTPException(422, "At least one minute")
    s = db.scalar(select(SeatSession).where(SeatSession.user_id == u.id, SeatSession.ended_at.is_(None)).limit(1))
    r = TimeRequest(user_id=u.id, device_id=s.device_id if s else None, day=seats.local(db).date().isoformat(), minutes=body.minutes, reason="", status="pending")
    db.add(r)
    db.flush()
    seats.decide(db, r, user.username, body.minutes)
    audit.log(db, user.username, "time.give", u.username, {"minutes": body.minutes}, client_ip(request))
    db.commit()
    return {"ok": True}


@router.get("/time-requests")
def requests(_: User = Depends(viewer), db: Session = Depends(get_db)):
    names = {d.id: d.name for d in db.scalars(select(Device))}
    users = {u.id: u for u in db.scalars(select(ComputerUser))}
    return [{**as_dict(r), "device": names.get(r.device_id), "user": users[r.user_id].full_name or users[r.user_id].username} for r in db.scalars(select(TimeRequest).order_by(TimeRequest.id.desc()).limit(300))]


@router.post("/time-requests/{id}")
def answer(id: int, body: GiveIn, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    r = db.get(TimeRequest, id)
    if not r:
        raise HTTPException(404, "Not found")
    try:
        seats.decide(db, r, user.username, body.minutes)
    except ValueError as e:
        raise HTTPException(409, str(e))
    audit.log(db, user.username, "time.approve" if body.minutes else "time.deny", f"#{id}", {"asked": r.minutes, "minutes": body.minutes}, client_ip(request))
    db.commit()
    return as_dict(r)


@router.get("/seat-sessions")
def sessions(_: User = Depends(viewer), db: Session = Depends(get_db)):
    names = {d.id: d.name for d in db.scalars(select(Device))}
    users = {u.id: u for u in db.scalars(select(ComputerUser))}
    return [{**as_dict(s), "device": names.get(s.device_id), "user": users[s.user_id].full_name or users[s.user_id].username} for s in db.scalars(select(SeatSession).order_by(SeatSession.id.desc()).limit(500))]
