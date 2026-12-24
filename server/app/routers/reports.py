"""Finished reports and the detailed activity history. Opening either is audited."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import as_dict, get_db
from ..models import ActivityLog, Device, Report, User
from ..security import admin, client_ip, need_history
from ..services import audit, reports, settings

router = APIRouter(tags=["reports"])


@router.get("/reports")
def list_reports(_: User = Depends(need_history), db: Session = Depends(get_db)):
    return [as_dict(r, "filename") for r in db.scalars(select(Report).order_by(Report.id.desc()).limit(500))]


class ReportIn(BaseModel):
    start: date
    end: date


@router.post("/reports")
def make(body: ReportIn, request: Request, user: User = Depends(need_history), db: Session = Depends(get_db)):
    if not timedelta(0) <= body.end - body.start <= timedelta(days=366):
        raise HTTPException(422, "Pick a period of at most one year")
    r = reports.create(db, "custom", body.start, body.end, user.username)
    audit.log(db, user.username, "report.create", f"{body.start} – {body.end}", None, client_ip(request))
    db.commit()
    return as_dict(r, "filename")


def get_report(id: int, db: Session = Depends(get_db)) -> Report:
    r = db.get(Report, id)
    if not r:
        raise HTTPException(404, "Not found")
    return r


@router.get("/reports/{id}/{ext}")
def download(ext: Literal["pdf", "xlsx"], request: Request, r: Report = Depends(get_report), user: User = Depends(need_history), db: Session = Depends(get_db)):
    try:
        data = reports.read(r, ext)
    except OSError:
        raise HTTPException(404, "The file is gone")
    audit.log(db, user.username, "report.download", f"#{r.id} {r.kind} {r.start}", {"format": ext}, client_ip(request))
    db.commit()
    return Response(data, media_type=reports.MIME[ext], headers={"Content-Disposition": f'attachment; filename="{reports.download_name(r, ext)}"', "Cache-Control": "no-store"})


@router.post("/reports/{id}/send")
def send(request: Request, r: Report = Depends(get_report), user: User = Depends(admin), db: Session = Depends(get_db)):
    audit.log(db, user.username, "report.send", f"#{r.id} {r.kind} {r.start}", None, client_ip(request))
    reports.send(db, r)
    db.commit()
    if r.delivery != "sent":
        raise HTTPException(502, r.delivery)
    return as_dict(r, "filename")


@router.delete("/reports/{id}")
def delete(request: Request, r: Report = Depends(get_report), user: User = Depends(admin), db: Session = Depends(get_db)):
    reports.remove_files(r)
    audit.log(db, user.username, "report.delete", f"#{r.id} {r.kind} {r.start}", None, client_ip(request))
    db.delete(r)
    db.commit()
    return {"ok": True}


# ---------- detailed history ----------
@router.get("/history-machines")
def history_machines(_: User = Depends(need_history), db: Session = Depends(get_db)):
    """A manager cannot open the technical machine list, so this one has names only."""
    return {"enabled": settings.get(db, "monitoring").history,
            "machines": [{"id": d.id, "name": d.name, "user": d.assigned_user} for d in db.scalars(select(Device).order_by(Device.hostname))]}


@router.get("/history")
def history(device_id: str, day: date, request: Request, user: User = Depends(need_history), db: Session = Depends(get_db)):
    d = db.get(Device, device_id)
    if not d:
        raise HTTPException(404, "Device not found")
    start = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(settings.get(db, "general").timezone)).astimezone(timezone.utc).replace(tzinfo=None)
    rows = db.scalars(select(ActivityLog).where(ActivityLog.device_id == d.id, ActivityLog.at >= start, ActivityLog.at < start + timedelta(days=1)).order_by(ActivityLog.at).limit(5000))
    audit.log(db, user.username, "history.view", d.name, {"day": day.isoformat()}, client_ip(request))
    out = [as_dict(r) for r in rows]
    db.commit()
    return out
