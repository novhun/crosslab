"""Dashboard numbers, alerts, DLP logs, jobs, productivity, tickets, audit, settings, updates."""
import csv
import hashlib
import io
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import config, version
from ..db import after_commit, as_dict, engine, get_db, now
from ..models import (Alert, AppIcon, AuditLog, Command, Device, FileTransfer, IdlePeriod, InstalledSoftware, Job, MetricSample, NetworkHost,
                      Package, Script, SoftwareLicense, Ticket, TimeRequest, UsbDevice, UsbEvent, User)
from ..security import admin, client_ip, need_audit, operator, report_viewer, viewer
from ..services import anomaly, audit, bot, icons, ingest, notify, policy, productivity as work, router as mikrotik, seats, settings, texts, updates
from ..services.commands import is_online, queue, wake_device
from ..services.hub import hub
from ..services.migrate import status as db_status

router = APIRouter()
MAX_PACKAGE = 2 * 1024 ** 3


def names(db: Session) -> dict[str, str]:
    return {d.id: d.name for d in db.scalars(select(Device))}


def with_device(db: Session, rows) -> list[dict]:
    n = names(db)
    return [{**as_dict(r), "device": n.get(r.device_id)} for r in rows]



# ---------- overview ----------
@router.get("/overview")
def overview(_: User = Depends(report_viewer), db: Session = Depends(get_db)):
    ds = list(db.scalars(select(Device).where(Device.revoked.is_(False))))
    sev = dict(db.execute(select(Alert.severity, func.count(Alert.id)).where(Alert.status == "open").group_by(Alert.severity)).all())
    os_count: dict[str, int] = defaultdict(int)
    for d in ds:
        os_count[d.os or "?"] += 1
    since = now() - timedelta(hours=24)
    traffic: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for at, s, r in db.execute(select(MetricSample.at, MetricSample.sent, MetricSample.recv).where(MetricSample.at > since)):
        t = traffic[at.strftime("%Y-%m-%dT%H:00:00Z")]
        t[0] += s
        t[1] += r
    return {
        "devices": len(ds), "online": sum(map(is_online, ds)), "isolated": sum(d.isolated for d in ds), "alerts": sev, "os": os_count,
        "tickets": db.scalar(select(func.count(Ticket.id)).where(Ticket.status != "closed")),
        "time_requests": db.scalar(select(func.count(TimeRequest.id)).where(TimeRequest.status == "pending")),
        "usb_blocked_24h": db.scalar(select(func.count(UsbEvent.id)).where(UsbEvent.action == "blocked", UsbEvent.at > since)),
        "unknown_hosts": db.scalar(select(func.count(NetworkHost.id)).where(NetworkHost.trusted.is_(False), NetworkHost.online.is_(True), NetworkHost.blocked.is_(False))),
        "traffic": [{"at": k, "sent": v[0], "recv": v[1]} for k, v in sorted(traffic.items())],
        "recent_alerts": with_device(db, db.scalars(select(Alert).where(Alert.status == "open").order_by(Alert.at.desc()).limit(8))),
        "update": updates.last_status(db),
    }


@router.get("/alerts")
def alerts(status: str = "open", _: User = Depends(viewer), db: Session = Depends(get_db)):
    q = select(Alert).order_by(Alert.at.desc()).limit(500)
    return with_device(db, db.scalars(q if status == "all" else q.where(Alert.status == status)))


class AlertIn(BaseModel):
    ids: list[int]
    status: Literal["acknowledged", "resolved"]


@router.post("/alerts/status")
def alert_status(body: AlertIn, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    for a in db.scalars(select(Alert).where(Alert.id.in_(body.ids))):
        a.status, a.handled_by = ("ack" if body.status == "acknowledged" else body.status), user.username
    audit.log(db, user.username, f"alert.{body.status}", ",".join(map(str, body.ids)), None, client_ip(request))
    after_commit(db, lambda: hub.publish("alerts"))
    db.commit()
    return {"ok": True}


# ---------- software ----------
@router.get("/software")
def software(_: User = Depends(viewer), db: Session = Depends(get_db)):
    ds = {d.id: d for d in db.scalars(select(Device).where(Device.revoked.is_(False)))}
    rows: dict[str, dict] = {}
    by_device: dict[str, list[str]] = defaultdict(list)
    for s in db.scalars(select(InstalledSoftware)):
        if s.device_id not in ds:
            continue
        by_device[s.device_id].append(s.name)
        r = rows.setdefault(s.name, {"name": s.name, "publisher": s.publisher, "versions": set(), "devices": [], "unauthorized": None, "unauthorized_on": []})
        r["versions"].add(s.version)
        r["devices"].append(ds[s.device_id].name)
    for id, ns in by_device.items():
        for n, why in policy.unauthorized(db, ds[id], ns).items():
            rows[n]["unauthorized"] = why
            rows[n]["unauthorized_on"].append(ds[id].name)
    pictures = icons.digests(db)
    return [{**r, "icon": pictures.get(r["name"].lower()), "versions": sorted(r["versions"]), "count": len(r["devices"])} for r in sorted(rows.values(), key=lambda r: (not r["unauthorized"], r["name"].lower()))]


@router.get("/app-icons/{digest}")
def app_icon(digest: str, _: User = Depends(viewer), db: Session = Depends(get_db)):
    png = db.scalar(select(AppIcon.png).where(AppIcon.digest == digest).limit(1))
    if not png:
        raise HTTPException(404, "Not found")
    # The address is made from the content, so it never changes.
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/license-usage")
def license_usage(_: User = Depends(viewer), db: Session = Depends(get_db)):
    installs = db.execute(select(InstalledSoftware.name, InstalledSoftware.device_id)).all()
    return {lic.id: len({d for n, d in installs if policy.matches("software", lic.pattern, n)}) for lic in db.scalars(select(SoftwareLicense))}


# ---------- DLP ----------
@router.get("/usb-events")
def usb_events(_: User = Depends(viewer), db: Session = Depends(get_db)):
    known = dict(db.execute(select(UsbDevice.serial, UsbDevice.approved)).all())
    return [{**r, "approved": known.get(r["serial"])} for r in with_device(db, db.scalars(select(UsbEvent).order_by(UsbEvent.id.desc()).limit(500)))]


@router.get("/file-transfers")
def file_transfers(_: User = Depends(viewer), db: Session = Depends(get_db)):
    return with_device(db, db.scalars(select(FileTransfer).order_by(FileTransfer.id.desc()).limit(1000)))


@router.get("/network")
def network(_: User = Depends(viewer), db: Session = Depends(get_db)):
    return [{"id": d.id, "name": d.name, "ip": d.ip, "online": is_online(d), "isolated": d.isolated, "isolate_reason": d.isolate_reason,
             "exempt": d.auto_isolate_exempt, "scapy": (d.metrics or {}).get("ext_sent") is not None, **anomaly.report(db, d)}
            for d in db.scalars(select(Device).where(Device.revoked.is_(False)).order_by(Device.hostname))]


class ConsoleIn(BaseModel):
    text: str = Field(min_length=1, max_length=700)


@router.post("/console")
def console(body: ConsoleIn, user: User = Depends(operator), db: Session = Depends(get_db)):
    """The bot's commands, typed in the dashboard. bot.handle writes the audit log."""
    return {"reply": bot.handle(db, body.text, user.username)}


# ---------- jobs ----------
class JobIn(BaseModel):
    kind: Literal["script", "package", "app", "os_update", "message", "shutdown", "restart", "sleep", "lock", "wake", "update_agent"]
    device_ids: list[str] = []
    department_id: int | None = None
    all_devices: bool = False
    script_id: int | None = None
    content: str = Field("", max_length=60000)
    shell: Literal["auto", "powershell", "bash", "python"] = "auto"
    timeout: int = Field(300, ge=5, le=7200)
    package_id: int | None = None
    app_action: Literal["install", "upgrade", "uninstall"] = "install"
    app_id: str = Field("", max_length=120)
    text: str = Field("", max_length=500)
    delay: int = Field(60, ge=0, le=3600)


def _payload(db: Session, b: JobIn, user: User) -> tuple[str, dict]:
    """(job title, command payload)"""
    if b.kind == "script":
        if b.script_id:
            s = db.get(Script, b.script_id)
            if not s:
                raise HTTPException(422, "Unknown script")
            return s.name, {"shell": s.shell, "content": s.content, "timeout": b.timeout}
        if user.role != "admin":
            raise HTTPException(403, "Only an admin may run a script that is not in the library")
        if not b.content.strip():
            raise HTTPException(422, "The script is empty")
        return b.content.strip().splitlines()[0][:120], {"shell": b.shell, "content": b.content, "timeout": b.timeout}
    if b.kind == "package":
        p = db.get(Package, b.package_id or 0)
        if not p:
            raise HTTPException(422, "Unknown package")
        return p.name, {"package_id": p.id, "filename": p.filename, "sha256": p.sha256, "args": p.install_args, "platform": p.platform, "timeout": 3600}
    if b.kind == "app":
        # Reaches a package manager's command line: a plain identifier only, never an option.
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+@/-]{0,118}", b.app_id):
            raise HTTPException(422, "Use the package id, for example Mozilla.Firefox")
        return f"{b.app_action} {b.app_id}", {"action": b.app_action, "id": b.app_id, "timeout": 3600}
    if b.kind == "message":
        if not b.text.strip():
            raise HTTPException(422, "The message is empty")
        return b.text[:120], {"text": b.text}
    if b.kind in ("shutdown", "restart"):
        return b.kind, {"delay": b.delay}
    if b.kind == "update_agent":
        return f"agent {updates.agent_version()}", {"version": updates.agent_version(), "sha256": updates.agent_update()[1]}
    return b.kind, {"timeout": 7200} if b.kind == "os_update" else {}


@router.post("/jobs")
def run_job(body: JobIn, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    q = select(Device).where(Device.revoked.is_(False))
    if body.device_ids:
        q = q.where(Device.id.in_(body.device_ids))
    elif body.department_id:
        q = q.where(Device.department_id == body.department_id)
    elif not body.all_devices:
        raise HTTPException(422, "Pick at least one machine")
    if body.kind != "message":
        q = q.where(Device.kind == "agent")
    targets = list(db.scalars(q))
    if not targets:
        raise HTTPException(422, "No machine matches")
    title, payload = _payload(db, body, user)
    detail = {"devices": [d.name for d in targets][:200], **{k: v for k, v in payload.items() if k != "sha256"}}
    audit.log(db, user.username, f"job.{body.kind}", title, detail, client_ip(request))
    if body.kind == "wake":
        failed = []
        for d in targets:
            try:
                wake_device(db, d, user.username)
            except ValueError:
                failed.append(d.name)
        db.commit()
        return {"woken": len(targets) - len(failed), "failed": failed}
    job = Job(name=title[:190], kind=body.kind, created_by=user.username)
    db.add(job)
    db.flush()
    for d in targets:
        queue(db, d, body.kind, payload, user.username, job)
    db.commit()
    return {"id": job.id, "count": len(targets)}


@router.get("/jobs")
def jobs(_: User = Depends(viewer), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(Job).order_by(Job.id.desc()).limit(200)))
    counts: dict[int, dict] = defaultdict(dict)
    for j, s, n in db.execute(select(Command.job_id, Command.status, func.count(Command.id)).where(Command.job_id.in_([r.id for r in rows])).group_by(Command.job_id, Command.status)):
        counts[j][s] = n
    return [{**as_dict(r), "counts": counts[r.id]} for r in rows]


@router.get("/jobs/{id}")
def job(id: int, _: User = Depends(viewer), db: Session = Depends(get_db)):
    j = db.get(Job, id)
    if not j:
        raise HTTPException(404, "Not found")
    return {**as_dict(j), "commands": with_device(db, db.scalars(select(Command).where(Command.job_id == id)))}


@router.post("/jobs/{id}/cancel")
def cancel(id: int, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    n = 0
    for c in db.scalars(select(Command).where(Command.job_id == id, Command.status == "queued")):
        c.status, c.finished_at = "canceled", now()
        n += 1
    audit.log(db, user.username, "job.cancel", str(id), {"canceled": n}, client_ip(request))
    after_commit(db, lambda: hub.publish("commands"))
    db.commit()
    return {"canceled": n}


@router.get("/packages")
def packages(_: User = Depends(viewer), db: Session = Depends(get_db)):
    return [as_dict(p) for p in db.scalars(select(Package).order_by(Package.id.desc()))]


@router.post("/packages")
def upload_package(request: Request, name: str = Form(max_length=120), platform: Literal["windows", "macos", "linux"] = Form(), install_args: str = Form("", max_length=500),
                   file: UploadFile = File(), user: User = Depends(admin), db: Session = Depends(get_db)):
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", (file.filename or "package").replace("\\", "/").split("/")[-1]).lstrip(".")[:200]
    if not filename.lower().endswith({"windows": (".msi", ".exe"), "macos": (".pkg",), "linux": (".deb", ".rpm")}[platform]):
        raise HTTPException(422, "Windows takes .msi or .exe, macOS .pkg, Linux .deb or .rpm")
    h, size = hashlib.sha256(), 0
    tmp = config.path("packages", f"upload-{now().timestamp()}-{user.id}")
    try:
        with open(tmp, "wb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_PACKAGE:
                    raise HTTPException(413, "The file is larger than 2 GB")
                h.update(chunk)
                out.write(chunk)
        tmp.replace(config.path("packages", h.hexdigest()))
    finally:
        tmp.unlink(missing_ok=True)
    p = Package(name=name, filename=filename, platform=platform, install_args=install_args, sha256=h.hexdigest(), size=size, uploaded_by=user.username)
    db.add(p)
    audit.log(db, user.username, "package.upload", name, {"file": filename, "sha256": p.sha256}, client_ip(request))
    db.commit()
    return as_dict(p)


@router.delete("/packages/{id}")
def delete_package(id: int, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    p = db.get(Package, id)
    if not p:
        raise HTTPException(404, "Not found")
    db.delete(p)
    db.flush()
    if not db.scalar(select(Package.id).where(Package.sha256 == p.sha256).limit(1)):
        config.path("packages", p.sha256).unlink(missing_ok=True)
    audit.log(db, user.username, "package.delete", p.name, None, client_ip(request))
    db.commit()
    return {"ok": True}


# ---------- productivity ----------
@router.get("/productivity")
def productivity(start: date, end: date, department_id: int | None = None, device_id: str | None = None, _: User = Depends(report_viewer), db: Session = Depends(get_db)):
    if not timedelta(0) <= end - start <= timedelta(days=366):
        raise HTTPException(422, "Pick a period of at most one year")
    return work.summary(db, start, end, department_id, device_id)


@router.get("/idle-periods")
def idle_periods(day: date, _: User = Depends(report_viewer), db: Session = Depends(get_db)):
    return with_device(db, db.scalars(select(IdlePeriod).where(IdlePeriod.day == day.isoformat()).order_by(IdlePeriod.start)))


# ---------- tickets ----------
class TicketIn(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str = Field("", max_length=10000)
    priority: Literal["low", "normal", "high"] = "normal"
    status: Literal["open", "in_progress", "closed"] = "open"
    assigned_to: str = Field("", max_length=80)
    device_id: str | None = None


@router.get("/tickets")
def tickets(_: User = Depends(viewer), db: Session = Depends(get_db)):
    return with_device(db, db.scalars(select(Ticket).order_by(Ticket.id.desc()).limit(500)))


@router.post("/tickets")
def add_ticket(body: TicketIn, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    if body.device_id and not db.get(Device, body.device_id):
        raise HTTPException(422, "Unknown device")
    t = Ticket(**body.model_dump(), reporter=user.username)
    db.add(t)
    audit.log(db, user.username, "ticket.create", body.title, None, client_ip(request))
    db.commit()
    return as_dict(t)


@router.put("/tickets/{id}")
def edit_ticket(id: int, body: TicketIn, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    t = db.get(Ticket, id)
    if not t:
        raise HTTPException(404, "Not found")
    changes = body.model_dump(exclude={"device_id"})
    diff = {k: [getattr(t, k), v] for k, v in changes.items() if getattr(t, k) != v}
    for k, v in changes.items():
        setattr(t, k, v)
    t.updated_at = now()
    if "status" in diff and t.device_id:
        d = db.get(Device, t.device_id)
        say = texts.page(settings.get(db, "general").language, "agent")
        queue(db, d, "message", {"text": say(f"ticket_{t.status}", id=t.id, title=t.title)[:500]}, user.username)
    audit.log(db, user.username, "ticket.update", f"#{t.id}", diff, client_ip(request))
    after_commit(db, lambda: hub.publish("tickets"))
    db.commit()
    return as_dict(t)


# ---------- audit ----------
def _audit_query(actor: str, action: str):
    q = select(AuditLog).order_by(AuditLog.id.desc())
    if actor:
        q = q.where(AuditLog.actor == actor)
    if action:
        q = q.where(AuditLog.action.startswith(action, autoescape=True))
    return q


@router.get("/audit")
def audit_list(actor: str = "", action: str = "", page: int = 1, _: User = Depends(need_audit), db: Session = Depends(get_db)):
    q = _audit_query(actor, action)
    return {"total": db.scalar(select(func.count()).select_from(q.order_by(None).subquery())),
            "rows": [as_dict(r, "seal") for r in db.scalars(q.offset((max(page, 1) - 1) * 50).limit(50))]}


@router.get("/audit/verify")
def audit_verify(_: User = Depends(need_audit), db: Session = Depends(get_db)):
    return audit.verify(db)


@router.get("/audit/export")
def audit_export(request: Request, actor: str = "", action: str = "", user: User = Depends(need_audit), db: Session = Depends(get_db)):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "at_utc", "actor", "action", "target", "detail", "ip"])
    for r in db.scalars(_audit_query(actor, action)):
        # A leading = + - @ would run as a formula when the file is opened in Excel.
        w.writerow([("'" + str(c)) if str(c)[:1] in "=+-@" and str(c) else c for c in (r.id, r.at, r.actor, r.action, r.target, r.detail, r.ip)])
    audit.log(db, user.username, "audit.export", ip=client_ip(request))
    db.commit()
    return Response("\ufeff" + out.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="audit.csv"'})


# ---------- settings, updates, database ----------
@router.get("/settings")
def get_settings(_: User = Depends(admin), db: Session = Depends(get_db)):
    return {s: settings.masked(db, s) for s in settings.SECTIONS}


@router.put("/settings/{section}")
def put_settings(section: str, body: dict, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    if section not in settings.SECTIONS:
        raise HTTPException(404, "Not found")
    before = settings.masked(db, section)
    # Also before another kind of router takes its place: afterwards nobody would remove what is on this one.
    if section == "router" and before["enabled"] and (body.get("enabled") is False or body.get("kind", before["kind"]) != before["kind"]):
        try:
            mikrotik.clear(db)
        except mikrotik.RouterError as e:
            raise HTTPException(502, f"CrossLab's rules are still on the router and could not be removed, so it stays connected. {e}")
    try:
        settings.put(db, section, body)
    except ValidationError as e:
        raise HTTPException(422, "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
    db.flush()
    after = settings.masked(db, section)
    if section == "signin" and after["enabled"] and not seats.anybody(db):
        db.rollback()
        raise HTTPException(409, "Add a computer user first; without one nobody could open the computers")
    if section == "software":
        ingest.recheck_all_software(db)
    after_commit(db, hub.wake_all)
    after_commit(db, mikrotik.sync_soon)
    audit.log(db, user.username, "settings.update", section, {k: [before[k], v] for k, v in after.items() if before[k] != v}, client_ip(request))
    db.commit()
    return after


@router.post("/settings/{channel}/test")
def test_channel(channel: str, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    if channel not in notify.SENDERS and channel != "router":
        raise HTTPException(404, "Not found")
    audit.log(db, user.username, "settings.test", channel, None, client_ip(request))
    db.commit()
    try:
        if channel == "router":
            return {"ok": True, "detail": mikrotik.test(db)}
        notify.send_one(channel, "✅ CrossLab test message")
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    return {"ok": True}


@router.get("/system")
def system(_: User = Depends(admin), db: Session = Depends(get_db)):
    return {"version": version(), "agent_version": updates.agent_version(), "agent_url": config.agent_url, "mtls": config.require_mtls, "mobile_url": config.mobile_link if config.mobile_port else None,
            "database": {"engine": engine.dialect.name, **db_status(engine)}, "update": updates.last_status(db),
            "agents_outdated": sum(1 for v in db.scalars(select(Device.agent_version).where(Device.revoked.is_(False), Device.kind == "agent")) if v != updates.agent_version())}


@router.post("/system/check-update")
def check_update(request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
    audit.log(db, user.username, "update.check", ip=client_ip(request))
    return updates.check(db)
