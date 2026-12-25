from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..config import config
from ..db import SessionLocal, as_dict, get_db
from ..models import Device, RemoteSession, User, uid
from ..security import COOKIE, ROLES, _fernet, client_ip, need_audit, operator, session_user
from ..services import audit, remote, settings
from ..services.alerts import raise_alert
from ..services.commands import is_online, queue
from .devices import agent_only

router = APIRouter(tags=["remote"])
# A terminal is the same power as running any script, which only an admin may do.
NEEDS = {"terminal": "admin", "screen": "operator"}


class RemoteIn(BaseModel):
    kind: Literal["terminal", "screen"]
    reason: str = Field(min_length=3, max_length=200)


@router.post("/devices/{id}/remote")
def start(body: RemoteIn, request: Request, d: Device = Depends(agent_only), user: User = Depends(operator), db: Session = Depends(get_db)):
    s = settings.get(db, "remote")
    if ROLES[user.role] < ROLES[NEEDS[body.kind]]:
        raise HTTPException(403, "A remote terminal needs the admin role")
    if not getattr(s, body.kind):
        raise HTTPException(409, f"The remote {body.kind} is switched off in Settings")
    if s.require_2fa and not user.totp_enabled:
        raise HTTPException(403, "Turn on two-step sign-in under My account first; remote access requires it")
    if d.revoked or not is_online(d):
        raise HTTPException(409, "The machine is offline")
    if body.kind == "terminal" and not d.enforcing:
        raise HTTPException(409, "This machine only observes (installed with --no-enforce), so it does not allow a terminal")
    if db.scalar(select(RemoteSession.id).where(RemoteSession.device_id == d.id, RemoteSession.kind == body.kind, RemoteSession.id.in_(list(remote.bridges)))):
        raise HTTPException(409, "Someone is already connected to this machine")
    ov = settings.get(db, "oversight")
    # Consent means the person must accept before it begins, whatever the remote setting says.
    ask = s.ask_user or ov.staff_notice == "consent"
    r = RemoteSession(id=uid(), device_id=d.id, kind=body.kind, started_by=user.username, reason=body.reason)
    db.add(r)
    queue(db, d, "remote", {"session": r.id, "kind": body.kind, "ask": ask, "notice": ov.staff_notice, "by": user.username, "reason": body.reason}, user.username)
    # Let the admins know when it is not one of them watching or controlling a machine.
    if ov.alert_admin and ROLES[user.role] < ROLES["admin"]:
        what = "live screen" if body.kind == "screen" else "terminal"
        raise_alert(db, "oversight", "info", f"{user.username} opened a remote {what}", body.reason, d, r.id)
    audit.log(db, user.username, f"remote.{body.kind}.start", d.name, {"session": r.id, "reason": body.reason}, client_ip(request))
    db.commit()
    return {"id": r.id, "kind": r.kind, "device": d.name, "device_id": d.id}


@router.get("/remote-sessions")
def sessions(_: User = Depends(need_audit), db: Session = Depends(get_db)):
    names = {d.id: d.name for d in db.scalars(select(Device))}
    return [{**as_dict(r), "device": names.get(r.device_id), "live": r.id in remote.bridges} for r in db.scalars(select(RemoteSession).order_by(RemoteSession.created_at.desc()).limit(300))]


@router.get("/remote-sessions/{id}/transcript")
def transcript(id: str, request: Request, user: User = Depends(need_audit), db: Session = Depends(get_db)):
    r = db.get(RemoteSession, id)
    path = config.path("remote", f"{r.id}.bin") if r else None
    if not path or not path.exists():
        raise HTTPException(404, "No transcript")
    audit.log(db, user.username, "remote.transcript.view", id, None, client_ip(request))
    db.commit()
    return Response(_fernet.decrypt(path.read_bytes()), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="terminal-{r.created_at:%Y%m%d-%H%M}.txt"'})


def _allowed(token: str | None, id: str, first: bool) -> str | None:
    """The kind of session, when this person may use it now."""
    with SessionLocal() as db:
        user, r = session_user(db, token), db.get(RemoteSession, id)
        d = db.get(Device, r.device_id) if r else None
        ok = user and d and not d.revoked and not r.ended_at and r.started_by == user.username and ROLES[user.role] >= ROLES[NEEDS[r.kind]] and getattr(settings.get(db, "remote"), r.kind)
        return r.kind if ok and not (first and id in remote.bridges) else None


@router.websocket("/remote/{id}")
async def remote_ws(ws: WebSocket, id: str):
    token = ws.cookies.get(COOKIE)
    # Browsers let any page open a WebSocket here and add the cookie for another port of the same host.
    own = urlsplit(ws.headers.get("origin", "")).netloc == ws.headers.get("host")
    kind = await run_in_threadpool(_allowed, token, id, True) if own else None
    if not kind:
        return await ws.close(4403)
    await ws.accept()
    await remote.admin_side(ws, id, kind, lambda: _allowed(token, id, False))
