"""The API the managed computers use. Served only on the agent port (TLS + client certificate)."""
import base64
import binascii
import hmac
import logging
import re
from datetime import timedelta
from typing import Literal

from cryptography.exceptions import UnsupportedAlgorithm
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..config import config
from ..db import SessionLocal, after_commit, get_db, now
from ..models import Command, ComputerUser, Device, EnrollmentToken, InstalledSoftware, Package, RejoinRequest, RemoteSession, Screenshot, Ticket, uid
from ..security import _fernet, client_ip, new_token, sha, write_private
from ..services import audit, icons, ingest, pki, policy, remote, seats, settings, texts, updates
from ..services.alerts import raise_alert
from ..services.commands import queue
from ..services.hub import hub

log = logging.getLogger("crosslab.agent")
router = APIRouter(prefix="/agent/v1")
# (client host, port) -> SHA-256 of its TLS client certificate; filled in by tls.py on connect.
peer_certs: dict[tuple, str] = {}
MAX_IMAGE = 12 * 1024 * 1024


def authenticate(db: Session, conn) -> Device:
    """Two independent proofs: the device's API key and the private key behind its certificate."""
    d = db.get(Device, conn.headers.get("x-device-id", "")[:32])
    key = conn.headers.get("authorization", "").removeprefix("Bearer ")
    if not d or d.revoked or d.kind != "agent" or not hmac.compare_digest(d.key_hash, sha(key)):
        raise HTTPException(401, "Unknown or revoked device")
    if config.require_mtls:
        cert = peer_certs.get(tuple(conn.client or ()), "")
        if not cert or not hmac.compare_digest(cert, d.cert_fingerprint):
            raise HTTPException(401, "Client certificate missing or not this device's")
    return d


def device(request: Request, db: Session = Depends(get_db)) -> Device:
    return authenticate(db, request)


@router.get("/ca")
def ca():
    """Public. The installer compares it with the fingerprint in the enrollment command."""
    return PlainTextResponse(pki.ca_pem())


@router.get("/setup.sh")
def setup_sh():
    """Public, like the two below: they hold no secret. The token is only in the command on the dashboard."""
    return Response(updates.setup_script("setup.sh"), media_type="text/x-shellscript")


@router.get("/setup.ps1")
def setup_ps1():
    return Response(updates.setup_script("setup.ps1"), media_type="text/plain")


@router.get("/installer.zip")
def installer_zip():
    return Response(updates.agent_installer(), media_type="application/zip")


class EnrollIn(BaseModel):
    token: str
    csr: str = Field(max_length=10000)
    hostname: str = Field(max_length=255)
    os: str = Field(max_length=40)
    os_version: str = Field("", max_length=255)


def use_token(db: Session, token: str) -> EnrollmentToken:
    # One conditional UPDATE, so two machines cannot both take the last use of a token.
    used = db.execute(update(EnrollmentToken).where(EnrollmentToken.token_hash == sha(token), EnrollmentToken.revoked.is_(False),
                                                    EnrollmentToken.expires_at > now(), EnrollmentToken.uses < EnrollmentToken.max_uses)
                      .values(uses=EnrollmentToken.uses + 1))
    if not used.rowcount:
        raise HTTPException(403, "The enrollment token is wrong, used up or expired")
    return db.scalar(select(EnrollmentToken).where(EnrollmentToken.token_hash == sha(token)))


@router.post("/enroll")
def enroll(body: EnrollIn, request: Request, db: Session = Depends(get_db)):
    t = use_token(db, body.token)
    id, key = uid(), new_token()
    try:
        cert, fp = pki.sign_device(body.csr, id)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise HTTPException(422, "Bad certificate request")
    d = Device(id=id, hostname=body.hostname, os=body.os, os_version=body.os_version, key_hash=sha(key), cert_fingerprint=fp,
               department_id=t.department_id, ip=client_ip(request), last_seen=now())
    db.add(d)
    db.execute(delete(RejoinRequest).where(RejoinRequest.hostname == body.hostname, RejoinRequest.refused.is_(False)))  # it came back this way
    audit.log(db, f"token:{t.label or t.id}", "device.enroll", body.hostname, {"os": body.os}, client_ip(request))
    after_commit(db, lambda: hub.publish("devices"))
    db.commit()
    return {"device_id": id, "api_key": key, "cert": cert, "ca": pki.ca_pem()}


class RejoinIn(BaseModel):
    hostname: str = Field(max_length=255)
    os: str = Field(max_length=40)
    os_version: str = Field("", max_length=255)


@router.post("/rejoin")
def rejoin(body: RejoinIn, request: Request, db: Session = Depends(get_db)):
    """From a machine that was deleted here. Changes nothing by itself: an admin decides on the dashboard."""
    # Always needed, whatever require_mtls says: without a certificate from our CA this would be open to anyone.
    cert = peer_certs.get(tuple(request.client or ()), "")
    id, key = request.headers.get("x-device-id", ""), request.headers.get("authorization", "").removeprefix("Bearer ")
    if not cert or not key or not re.fullmatch(r"[0-9a-f]{32}", id) or db.get(Device, id):
        raise HTTPException(403, "Not possible for this machine")
    r = db.scalar(select(RejoinRequest).where(RejoinRequest.cert_fingerprint == cert))
    if r and r.refused:
        raise HTTPException(403, "An admin refused this machine")
    if not r:
        r = RejoinRequest(cert_fingerprint=cert)
        db.add(r)
    r.device_id, r.key_hash, r.hostname, r.os, r.os_version, r.ip, r.last_seen = id, sha(key), body.hostname, body.os, body.os_version, client_ip(request), now()
    after_commit(db, lambda: hub.publish("devices"))
    try:
        db.commit()
    except IntegrityError:  # the same machine twice at this moment
        db.rollback()
    return {"waiting": True}


class HeartbeatIn(BaseModel):
    hostname: str = Field("", max_length=255)
    os_version: str = Field("", max_length=255)
    ip: str = Field("", max_length=64)
    mac: str = Field("", max_length=32)
    agent_version: str = Field("", max_length=20)
    enforcing: bool = False
    os_user: str | None = Field(None, max_length=120)
    metrics: dict | None = None


@router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, d: Device = Depends(device), db: Session = Depends(get_db)):
    d.last_seen = now()
    d.enforcing = body.enforcing
    if body.os_user is not None:
        d.os_user = body.os_user
    for k in ("hostname", "os_version", "ip", "mac", "agent_version"):
        if getattr(body, k):
            setattr(d, k, getattr(body, k))
    if body.metrics:
        ingest.metrics(db, d, body.metrics)
    if d.agent_version != updates.agent_version() and settings.get(db, "updates").auto_update_agents:
        recent = select(Command.id).where(Command.device_id == d.id, Command.type == "update_agent", Command.created_at > now() - timedelta(hours=6))
        if not db.scalar(recent.limit(1)):
            queue(db, d, "update_agent", {"version": updates.agent_version(), "sha256": updates.agent_update()[1]}, "auto-update")
    after_commit(db, lambda: hub.publish("devices"))
    db.commit()
    return {"policy": policy.device_policy(db, d)}


class InventoryIn(BaseModel):
    hardware: dict
    software: list[dict] = Field([], max_length=20000)


@router.post("/inventory")
def inventory(body: InventoryIn, d: Device = Depends(device), db: Session = Depends(get_db)):
    ingest.hardware(db, d, body.hardware)
    ingest.software(db, d, body.software)
    db.commit()
    return {"ok": True, "icons": icons.missing(db, [str(s["name"]) for s in body.software if s.get("name")])}


class IconIn(BaseModel):
    name: str = Field(max_length=500)
    png: str = Field(max_length=220_000)


class IconsIn(BaseModel):
    icons: list[IconIn] = Field(max_length=50)


@router.post("/icons")
def app_icons(body: IconsIn, d: Device = Depends(device), db: Session = Depends(get_db)):
    mine = {n.lower() for n in db.scalars(select(InstalledSoftware.name).where(InstalledSoftware.device_id == d.id))}
    n = sum(icons.store(db, i.name, i.png) for i in body.icons if i.name[:255].lower() in mine)
    try:
        after_commit(db, lambda: hub.publish("software"))
        db.commit()
    except IntegrityError:  # another machine sent the same one at this moment; what is missing is asked for again
        db.rollback()
        n = 0
    return {"stored": n}


@router.get("/policy")
def get_policy(d: Device = Depends(device), db: Session = Depends(get_db)):
    return policy.device_policy(db, d)


@router.get("/commands")
def commands(d: Device = Depends(device), db: Session = Depends(get_db)):
    """Hands each command out once. Losing one is better than running a script twice."""
    rows = list(db.scalars(select(Command).where(Command.device_id == d.id, Command.status == "queued", Command.expires_at > now()).order_by(Command.created_at, Command.id)))
    for c in rows:
        c.status, c.sent_at = "running", now()
    if rows:
        after_commit(db, lambda: hub.publish("commands"))
    db.commit()
    return [{"id": c.id, "type": c.type, "payload": c.payload} for c in rows]


class ResultIn(BaseModel):
    ok: bool
    exit_code: int | None = None
    output: str = ""


@router.post("/commands/{id}/result")
def result(id: str, body: ResultIn, d: Device = Depends(device), db: Session = Depends(get_db)):
    c = db.get(Command, id)
    if not c or c.device_id != d.id:
        raise HTTPException(404, "Not found")
    if c.finished_at is None:
        # NUL cannot be stored by PostgreSQL. 60,000 characters fit a MySQL TEXT column once cut by bytes.
        text = body.output.replace("\x00", "").encode()[-60000:].decode(errors="ignore")
        c.status, c.exit_code, c.output, c.finished_at = "success" if body.ok else "failed", body.exit_code, text, now()
        after_commit(db, lambda: hub.publish("commands"))
        db.commit()
    return {"ok": True}


class EventsIn(BaseModel):
    events: list[dict] = Field(max_length=2000)


@router.post("/events")
def events(body: EventsIn, d: Device = Depends(device), db: Session = Depends(get_db)):
    try:
        ingest.events(db, d, body.events, now())
        after_commit(db, lambda: hub.publish("events"))
        db.commit()
    except (KeyError, ValueError, TypeError) as e:
        db.rollback()
        raise HTTPException(422, f"Bad event: {type(e).__name__}")
    return {"ok": True}


def store_image(db: Session, d: Device, data: str, by: str, reason: str) -> Screenshot:
    """Encrypted on disk: the files are as sensitive as what was on the screen."""
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "Bad image")
    if not raw.startswith(b"\xff\xd8\xff") or len(raw) > MAX_IMAGE:
        raise HTTPException(422, "The image must be a JPEG of at most 12 MB")
    name = uid() + ".bin"
    write_private(config.path("screenshots", name), _fernet.encrypt(raw))
    s = Screenshot(device_id=d.id, requested_by=by, reason=reason[:255], filename=name)
    db.add(s)
    db.flush()
    return s


class ShotIn(BaseModel):
    command_id: str
    image: str = Field(max_length=MAX_IMAGE * 2)


@router.post("/screenshots")
def screenshot(body: ShotIn, d: Device = Depends(device), db: Session = Depends(get_db)):
    if body.command_id == "scheduled":
        mon = settings.get(db, "monitoring")
        last = db.scalar(select(Screenshot.at).where(Screenshot.device_id == d.id, Screenshot.requested_by == "schedule").order_by(Screenshot.id.desc()).limit(1))
        # The setting decides, not the agent; and never more often than it says.
        if not policy.periodic_screenshots(mon, d) or last and now() - last < timedelta(minutes=mon.screenshot_minutes - 1):
            raise HTTPException(404, "No screenshot is due")
        store_image(db, d, body.image, "schedule", f"Every {mon.screenshot_minutes} minutes")
        db.commit()
        return {"ok": True}
    c = db.get(Command, body.command_id)
    if not c or c.device_id != d.id or c.type != "screenshot" or c.finished_at:
        raise HTTPException(404, "Nobody asked for this screenshot")
    s = store_image(db, d, body.image, c.created_by, c.payload.get("reason", ""))
    c.status, c.finished_at, c.output = "success", now(), f"screenshot:{s.id}"
    after_commit(db, lambda: hub.publish("commands"))
    db.commit()
    return {"ok": True}


# ---------- people signing in at the machine ----------
class SeatIn(BaseModel):
    username: str = Field("", max_length=80)
    password: str = Field("", max_length=200)
    new: str = Field("", max_length=200)
    minutes: int = Field(0, ge=0, le=720)
    reason: str = Field("", max_length=255)
    seconds: float = Field(0, ge=0)


def _seat_user(db: Session, d: Device, body: SeatIn):
    """Whoever is signed in here, or the person who just typed a name and password."""
    if body.username:
        return seats.check_password(db, body.username, body.password)
    s = seats.active(db, d)
    return (db.get(ComputerUser, s.user_id), None) if s else (None, "wrong")


@router.post("/seat/{action}")
def seat(action: Literal["sync", "login", "logout", "password", "request"], body: SeatIn, d: Device = Depends(device), db: Session = Depends(get_db)):
    if action == "sync":
        out = seats.sync(db, d, body.seconds)
    elif action == "logout":
        s = seats.active(db, d)
        if s:
            seats.sync(db, d, body.seconds)
            if not s.ended_at:
                seats.end(db, s, "signed_out")
        out = {"ok": True}
    else:
        if action == "password" and not body.username:
            # Changing it always needs the old one, also for whoever finds the computer signed in.
            s = seats.active(db, d)
            body.username = db.get(ComputerUser, s.user_id).username if s else ""
        u, why = _seat_user(db, d, body) if action != "password" or body.username else (None, "wrong")
        if not u:
            out = {"ok": False, "code": why}
            if action == "login":
                audit.log(db, f"computer:{body.username[:60]}", "seat.failed", d.name, {"why": why}, d.ip)
        elif action == "password":
            try:
                if body.new == body.password:
                    raise ValueError
                u.password_hash, u.must_change = seats.hash_password(body.new), False
                audit.log(db, f"computer:{u.username}", "seat.password", d.name, None, d.ip)
                out = {"ok": True}
            except ValueError:
                out = {"ok": False, "code": "weak_password"}
        elif action == "request":
            out = seats.ask(db, d, u, max(5, body.minutes), body.reason) if u.is_active else {"ok": False, "code": "disabled"}
        elif u.must_change and u.is_active:
            out = {"ok": False, "code": "must_change"}
        else:
            out = seats.sign_in(db, d, u)
            audit.log(db, f"computer:{u.username}", "seat.login" if out["ok"] else "seat.refused", d.name, None if out["ok"] else {"why": out["code"]}, d.ip)
    db.commit()
    return out


class TicketIn(BaseModel):
    reporter: str = Field("", max_length=120)
    title: str = Field(min_length=3, max_length=255)
    description: str = Field("", max_length=10000)
    priority: str = Field("normal", pattern="^(low|normal|high)$")
    image: str | None = Field(None, max_length=MAX_IMAGE * 2)


@router.post("/tickets")
def ticket(body: TicketIn, d: Device = Depends(device), db: Session = Depends(get_db)):
    return add_ticket(db, d, body)


def add_ticket(db: Session, d: Device, body: TicketIn) -> dict:
    shot = store_image(db, d, body.image, body.reporter, "Attached to a support request") if body.image else None
    hw = d.hardware or {}
    t = Ticket(device_id=d.id, reporter=body.reporter, title=body.title, description=body.description, priority=body.priority, screenshot_id=shot.id if shot else None,
               device_info={"hostname": d.hostname, "ip": d.ip, "os": f"{d.os} {d.os_version}", "cpu": hw.get("cpu"), "ram_total": hw.get("ram_total"),
                            "serial": hw.get("serial"), "agent_version": d.agent_version, "metrics": d.metrics})
    db.add(t)
    db.flush()
    raise_alert(db, "ticket", "critical" if body.priority == "high" else "warning", f"Support request #{t.id}: {body.title}"[:200], f"{body.reporter}: {body.description[:500]}", d, str(t.id))
    after_commit(db, lambda: hub.publish("tickets"))
    db.commit()
    return {"id": t.id}


@router.get("/packages/{id}")
def package(id: int, d: Device = Depends(device), db: Session = Depends(get_db)):
    p = db.get(Package, id)
    # A device may only fetch what was assigned to it.
    mine = p and any(c.payload.get("package_id") == id for c in db.scalars(select(Command).where(Command.device_id == d.id, Command.type == "package", Command.status == "running")))
    if not mine:
        raise HTTPException(404, "Not found")
    return FileResponse(config.path("packages", p.sha256), filename=p.filename)


@router.get("/texts")
def agent_texts(d: Device = Depends(device)):
    packs, version = texts.every("agent")
    return {"version": version, "languages": packs}


class UpdateCheckIn(BaseModel):
    version: str = Field(max_length=20)


@router.post("/update/check")
def check_update(body: UpdateCheckIn, request: Request, d: Device = Depends(device), db: Session = Depends(get_db)):
    """Someone at the machine asked. They can only get the version this server has, and never an older one."""
    want = updates.agent_version()
    newer = (updates.semver(want) or ()) > (updates.semver(body.version) or ())
    if newer:
        waiting = select(Command.id).where(Command.device_id == d.id, Command.type == "update_agent", Command.status.in_(["queued", "running"]))
        if not db.scalar(waiting.limit(1)):
            queue(db, d, "update_agent", {"version": want, "sha256": updates.agent_update()[1]}, d.name)
            audit.log(db, d.name, "job.update_agent", want, {"devices": 1}, client_ip(request))
        db.commit()
    return {"version": want, "update": newer}


@router.get("/update")
def agent_update(d: Device = Depends(device)):
    return Response(updates.agent_update()[0], media_type="application/zip")


def _ws_auth(ws: WebSocket) -> str | None:
    with SessionLocal() as db:
        try:
            return authenticate(db, ws).id
        except HTTPException:
            return None


def _remote_auth(ws: WebSocket, id: str) -> bool:
    with SessionLocal() as db:
        try:
            d, r = authenticate(db, ws), db.get(RemoteSession, id)
        except HTTPException:
            return False
        return bool(r and r.device_id == d.id and not r.ended_at)


@router.websocket("/remote/{id}")
async def remote_ws(ws: WebSocket, id: str):
    """The machine's end of a remote session. It can only join one that was started for it."""
    if not await run_in_threadpool(_remote_auth, ws, id):
        await ws.close(4401)
        return
    await ws.accept()
    await remote.agent_side(ws, id)


@router.websocket("/ws")
async def agent_ws(ws: WebSocket):
    id = await run_in_threadpool(_ws_auth, ws)
    if not id:
        await ws.close(4401)
        return
    await ws.accept()
    hub.agents[id] = ws
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        if hub.agents.get(id) is ws:
            del hub.agents[id]
