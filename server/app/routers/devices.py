from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import config
from ..db import after_commit, as_dict, get_db, now
from ..models import (Command, Department, Device, EnrollmentToken, FileTransfer, HardwareChange, InstalledSoftware, MetricSample, RemoteSession, Screenshot,
                      UsbEvent, User)
from ..security import _fernet, admin, client_ip, new_token, operator, sha, viewer
from ..services import anomaly, audit, icons, ingest, pki, policy, updates
from ..services.commands import is_online, queue, set_isolated
from ..services.hub import hub

router = APIRouter(tags=["devices"])


def device_out(d: Device, full=False) -> dict:
    out = as_dict(d, "key_hash", "cert_fingerprint", *(() if full else ("hardware",)))
    return {**out, "name": d.name, "online": is_online(d), "department": d.department.name if d.department else None}


def get_device(id: str, db: Session = Depends(get_db)) -> Device:
    d = db.get(Device, id)
    if not d:
        raise HTTPException(404, "Device not found")
    return d


@router.get("/devices")
def devices(_: User = Depends(viewer), db: Session = Depends(get_db)):
    return [device_out(d) for d in db.scalars(select(Device).order_by(Device.hostname))]


@router.get("/devices/{id}")
def device(d: Device = Depends(get_device), _: User = Depends(viewer), db: Session = Depends(get_db)):
    names = list(db.scalars(select(InstalledSoftware.name).where(InstalledSoftware.device_id == d.id)))
    bad = policy.unauthorized(db, d, names)
    pictures = icons.digests(db)
    software = [{**as_dict(s), "icon": pictures.get(s.name.lower()), "unauthorized": bad.get(s.name)} for s in db.scalars(select(InstalledSoftware).where(InstalledSoftware.device_id == d.id).order_by(InstalledSoftware.name))]

    def latest(model, n=100):
        return [as_dict(x) for x in db.scalars(select(model).where(model.device_id == d.id).order_by(model.id.desc()).limit(n))]

    return {**device_out(d, True), "software": software, "hardware_changes": latest(HardwareChange), "usb_events": latest(UsbEvent),
            "file_transfers": latest(FileTransfer), "screenshots": latest(Screenshot),
            "commands": [as_dict(c) for c in db.scalars(select(Command).where(Command.device_id == d.id).order_by(Command.created_at.desc()).limit(50))],
            "network": anomaly.report(db, d), "disk_days_left": anomaly.days_to_full(db, d)}


@router.get("/devices/{id}/metrics")
def device_metrics(hours: int = 24, d: Device = Depends(get_device), _: User = Depends(viewer), db: Session = Depends(get_db)):
    hours = max(1, min(hours, 720))
    rows = list(db.scalars(select(MetricSample).where(MetricSample.device_id == d.id, MetricSample.at > now() - timedelta(hours=hours)).order_by(MetricSample.at)))
    step = max(1, len(rows) // 300)
    out = []
    for i in range(0, len(rows), step):
        chunk = rows[i:i + step]
        temps = [m.temp for m in chunk if m.temp is not None]
        out.append({"at": chunk[-1].at.isoformat() + "Z", "cpu": round(sum(m.cpu for m in chunk) / len(chunk), 1), "mem": round(sum(m.mem for m in chunk) / len(chunk), 1),
                    "disk": chunk[-1].disk, "temp": max(temps) if temps else None, "sent": sum(m.sent for m in chunk), "recv": sum(m.recv for m in chunk)})
    return out


def agent_only(d: Device = Depends(get_device)) -> Device:
    if d.kind != "agent":
        raise HTTPException(409, "This is a phone without the agent. It can only receive messages; block it on the router under Network.")
    return d


class DeviceIn(BaseModel):
    label: str = Field("", max_length=120)
    location: str = Field("", max_length=120)
    assigned_user: str = Field("", max_length=120)
    notes: str = Field("", max_length=1000)
    department_id: int | None = None
    auto_isolate_exempt: bool = False


@router.put("/devices/{id}")
def edit_device(body: DeviceIn, request: Request, d: Device = Depends(get_device), user: User = Depends(admin), db: Session = Depends(get_db)):
    if body.department_id and not db.get(Department, body.department_id):
        raise HTTPException(422, "Unknown department")
    diff = {k: [getattr(d, k), v] for k, v in body.model_dump().items() if getattr(d, k) != v}
    for k, v in body.model_dump().items():
        setattr(d, k, v)
    db.flush()
    ingest.check_software(db, d, list(db.scalars(select(InstalledSoftware.name).where(InstalledSoftware.device_id == d.id))))
    after_commit(db, lambda: hub.wake(d.id))
    audit.log(db, user.username, "device.update", d.name, diff, client_ip(request))
    db.commit()
    db.refresh(d)
    return device_out(d)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/devices/{id}/isolate")
def isolate(body: ReasonIn, request: Request, d: Device = Depends(agent_only), user: User = Depends(operator), db: Session = Depends(get_db)):
    set_isolated(db, d, True, f"{user.username}: {body.reason}")
    audit.log(db, user.username, "device.isolate", d.name, {"reason": body.reason}, client_ip(request))
    db.commit()
    return device_out(d)


@router.post("/devices/{id}/release")
def release(request: Request, d: Device = Depends(get_device), user: User = Depends(operator), db: Session = Depends(get_db)):
    set_isolated(db, d, False, "")
    audit.log(db, user.username, "device.release", d.name, None, client_ip(request))
    db.commit()
    return device_out(d)


@router.post("/devices/{id}/screenshot")
def screenshot(body: ReasonIn, request: Request, d: Device = Depends(agent_only), user: User = Depends(operator), db: Session = Depends(get_db)):
    """A reason is mandatory and the person at the machine is told."""
    c = queue(db, d, "screenshot", {"reason": body.reason, "by": user.username}, user.username)
    audit.log(db, user.username, "screenshot.request", d.name, {"reason": body.reason}, client_ip(request))
    db.commit()
    return as_dict(c)


@router.get("/screenshots/{id}")
def view_screenshot(id: int, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    s = db.get(Screenshot, id)
    path = config.path("screenshots", s.filename) if s else None
    if not path or not path.exists():
        raise HTTPException(404, "Screenshot not found")
    d = db.get(Device, s.device_id)
    audit.log(db, user.username, "screenshot.view", d.name if d else "", {"screenshot": id, "taken_at": s.at.isoformat()}, client_ip(request))
    db.commit()
    return Response(_fernet.decrypt(path.read_bytes()), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/devices/{id}/revoke")
def revoke(request: Request, d: Device = Depends(get_device), user: User = Depends(admin), db: Session = Depends(get_db)):
    d.revoked = True
    after_commit(db, lambda: hub.kick(d.id))
    audit.log(db, user.username, "device.revoke", d.name, None, client_ip(request))
    db.commit()
    return device_out(d)


@router.delete("/devices/{id}")
def delete_device(request: Request, d: Device = Depends(get_device), user: User = Depends(admin), db: Session = Depends(get_db)):
    name = d.name
    for f in db.scalars(select(Screenshot.filename).where(Screenshot.device_id == d.id)):
        config.path("screenshots", f).unlink(missing_ok=True)
    for s in db.scalars(select(RemoteSession.id).where(RemoteSession.device_id == d.id)):
        config.path("remote", f"{s}.bin").unlink(missing_ok=True)
    after_commit(db, lambda: hub.kick(d.id))
    ingest.forget(db, d)
    audit.log(db, user.username, "device.delete", name, None, client_ip(request))
    db.commit()
    return {"ok": True}


# ---------- enrollment ----------
class TokenIn(BaseModel):
    label: str = Field("", max_length=120)
    department_id: int | None = None
    max_uses: int = Field(1, ge=1, le=500)
    hours: int = Field(24, ge=1, le=720)


@router.get("/enrollment-tokens")
def tokens(_: User = Depends(admin), db: Session = Depends(get_db)):
    return [as_dict(t, "token_hash") for t in db.scalars(select(EnrollmentToken).order_by(EnrollmentToken.id.desc()))]


@router.post("/enrollment-tokens")
def add_token(body: TokenIn, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    if body.department_id and not db.get(Department, body.department_id):
        raise HTTPException(422, "Unknown department")
    token = new_token()
    db.add(EnrollmentToken(token_hash=sha(token), label=body.label, department_id=body.department_id, max_uses=body.max_uses,
                           expires_at=now() + timedelta(hours=body.hours), created_by=user.username))
    audit.log(db, user.username, "enrollment.create", body.label, {"max_uses": body.max_uses, "hours": body.hours}, client_ip(request))
    db.commit()
    return {"token": token, "server": config.agent_url, "ca_fingerprint": pki.ca_fingerprint(),
            "args": f"--server {config.agent_url} --token {token} --ca {pki.ca_fingerprint()}", "commands": updates.setup_commands(token)}


@router.delete("/enrollment-tokens/{id}")
def revoke_token(id: int, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    t = db.get(EnrollmentToken, id)
    if not t:
        raise HTTPException(404, "Not found")
    t.revoked = True
    audit.log(db, user.username, "enrollment.revoke", t.label, None, client_ip(request))
    db.commit()
    return {"ok": True}


@router.get("/agent-installer")
def installer(_: User = Depends(admin)):
    return Response(updates.agent_installer(), media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="crosslab-agent.zip"'})
