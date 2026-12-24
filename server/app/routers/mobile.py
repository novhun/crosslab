"""For phones, tablets and Chromebooks, where no agent can run: a web page that sends support requests and shows
messages from IT. It is its own app on its own port. A phone proves who it is with a cookie, and can do nothing but this."""
import hmac
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import after_commit, get_db, now
from ..models import Command, Device, Ticket, uid
from ..security import client_ip, new_token, sha
from ..services import audit, settings, texts
from ..services.hub import hub
from .agent import TicketIn, add_ticket, use_token

router = APIRouter()
PAGE = Path(__file__).resolve().parent.parent / "mobile"
COOKIE = "crosslab_device"
FILES = {"app.js": "text/javascript", "app.css": "text/css", "logo.png": "image/png", "icon-192.png": "image/png", "icon-512.png": "image/png", "manifest.webmanifest": "application/manifest+json"}


async def guard(request: Request, call_next):
    if request.method == "POST" and request.headers.get("x-crosslab") != "1":  # as on the dashboard: no other site can send this
        return JSONResponse({"detail": "Missing X-CrossLab header"}, 403)
    r = await call_next(request)
    r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                      "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; frame-ancestors 'none'"})
    return r


def phone(request: Request, db: Session = Depends(get_db)) -> Device:
    id, _, key = request.cookies.get(COOKIE, "").partition(".")
    d = db.get(Device, id[:32]) if id else None
    if not d or d.revoked or d.kind != "mobile" or not hmac.compare_digest(d.key_hash, sha(key)):
        raise HTTPException(401, "Not connected")
    return d


@router.get("/")
def page():
    return FileResponse(PAGE / "index.html")


@router.get("/langs/{lang}.json")
def language(lang: str, db: Session = Depends(get_db)):
    """"default" is the language set for the company."""
    if lang == "default":
        lang = settings.get(db, "general").language
    if lang not in texts.LANGUAGES:
        raise HTTPException(404, "Not found")
    return {**texts.load(lang, "mobile"), "lang": lang}


@router.get("/{name}")
def file(name: str):
    if name not in FILES:
        raise HTTPException(404, "Not found")
    return FileResponse(PAGE / name, media_type=FILES[name])


class About(BaseModel):
    os: str = Field("", max_length=40)
    os_version: str = Field("", max_length=120)


class JoinIn(About):
    token: str = Field(max_length=200)
    name: str = Field(min_length=2, max_length=120)
    user: str = Field(min_length=2, max_length=120)


@router.post("/m/join")
def join(body: JoinIn, request: Request, response: Response, db: Session = Depends(get_db)):
    t = use_token(db, body.token)
    key = new_token()
    d = Device(id=uid(), kind="mobile", hostname=body.name.strip(), assigned_user=body.user.strip(), os=body.os or "Mobile", os_version=body.os_version, key_hash=sha(key),
               department_id=t.department_id, ip=client_ip(request), last_seen=now())
    db.add(d)
    audit.log(db, f"token:{t.label or t.id}", "device.join", d.hostname, {"os": d.os, "user": d.assigned_user}, client_ip(request))
    after_commit(db, lambda: hub.publish("devices"))
    db.commit()
    response.set_cookie(COOKIE, f"{d.id}.{key}", max_age=400 * 86400, httponly=True, secure=True, samesite="strict", path="/")
    return {"ok": True}


class BeatIn(About):
    battery: float | None = Field(None, ge=0, le=100)
    seen: list[str] = Field([], max_length=50)


@router.post("/m/sync")
def sync(body: BeatIn, request: Request, d: Device = Depends(phone), db: Session = Depends(get_db)):
    """Every 20 seconds while the page is open. Messages stay until the phone says it has shown them."""
    came_online = not d.last_seen or now() - d.last_seen > timedelta(seconds=90)
    d.last_seen, d.ip = now(), client_ip(request)
    d.os_version = body.os_version or d.os_version
    if body.battery is not None:
        d.metrics = {"battery_pct": round(body.battery)}
    waiting = db.scalars(select(Command).where(Command.device_id == d.id, Command.type == "message", Command.status.in_(["queued", "running"]), Command.expires_at > now()).order_by(Command.created_at, Command.id))
    messages = []
    for c in waiting:
        if c.id in body.seen:
            c.status, c.finished_at, c.output = "success", now(), "Shown on the phone"
        else:
            c.status, c.sent_at = "running", c.sent_at or now()
            messages.append({"id": c.id, "text": c.payload.get("text", ""), "at": c.created_at.isoformat() + "Z"})
    if messages or body.seen:
        after_commit(db, lambda: hub.publish("commands"))
    if came_online:
        after_commit(db, lambda: hub.publish("devices"))
    tickets = [{"id": x.id, "title": x.title, "status": x.status, "at": x.created_at.isoformat() + "Z"} for x in db.scalars(select(Ticket).where(Ticket.device_id == d.id).order_by(Ticket.id.desc()).limit(20))]
    out = {"org": settings.get(db, "general").org_name, "name": d.name, "user": d.assigned_user, "messages": messages, "tickets": tickets}
    db.commit()
    return out


@router.post("/m/tickets")
def ticket(body: TicketIn, d: Device = Depends(phone), db: Session = Depends(get_db)):
    body.reporter = d.assigned_user
    return add_ticket(db, d, body)


@router.post("/m/leave")
def leave(request: Request, response: Response, d: Device = Depends(phone), db: Session = Depends(get_db)):
    d.revoked = True
    audit.log(db, d.assigned_user, "device.leave", d.name, None, client_ip(request))
    after_commit(db, lambda: hub.publish("devices"))
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}
