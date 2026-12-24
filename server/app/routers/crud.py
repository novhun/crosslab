"""Plain list/create/update/delete tables, all audited."""
import re
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import after_commit, as_dict, get_db
from ..models import AccessRule, CategoryRule, Department, PowerSchedule, Script, SoftwareLicense, SoftwarePolicy, UsbDevice, User
from ..security import admin, client_ip, report_viewer, viewer
from ..services import audit, ingest, router
from ..services.hub import hub
from ..services.settings import hhmm


def _days(v):
    if not re.fullmatch(r"[0-6](,[0-6])*", v):
        raise ValueError("Pick at least one day")
    return v


def _date(v):
    return date.fromisoformat(v).isoformat() if v else None


Time = Annotated[str | None, AfterValidator(hhmm)]
Days = Annotated[str, AfterValidator(_days)]
Name = Annotated[str, Field(min_length=1, max_length=120)]
Pattern = Annotated[str, Field(min_length=2, max_length=190)]


class DepartmentIn(BaseModel):
    name: Name
    description: str = Field("", max_length=255)
    limit_down: int = Field(0, ge=0, le=10_000_000)
    limit_up: int = Field(0, ge=0, le=10_000_000)


class LicenseIn(BaseModel):
    name: Name
    pattern: Pattern
    vendor: str = Field("", max_length=120)
    seats: int = Field(1, ge=0)
    expires_on: Annotated[str | None, AfterValidator(_date)] = None
    notes: str = ""


class SoftwarePolicyIn(BaseModel):
    pattern: Pattern
    action: Literal["blocked", "allowed"] = "blocked"
    label: str = Field("", max_length=80)
    department_id: int | None = None


class UsbIn(BaseModel):
    serial: Name
    label: str = Field("", max_length=120)
    owner: str = Field("", max_length=120)
    approved: bool = True


class ScriptIn(BaseModel):
    name: Name
    description: str = Field("", max_length=255)
    shell: Literal["auto", "powershell", "bash", "python"] = "auto"
    content: str = Field(min_length=1, max_length=60000)


class PowerIn(BaseModel):
    name: Name
    department_id: int | None = None
    days: Days = "0,1,2,3,4,5"
    shutdown_time: Time = None
    wake_time: Time = None
    idle_minutes: int = Field(15, ge=0, le=600)
    enabled: bool = True


class CategoryIn(BaseModel):
    kind: Literal["app", "domain"]
    pattern: Pattern
    category: Literal["productive", "unproductive", "neutral"]
    department_id: int | None = None


class AccessIn(BaseModel):
    name: str = Field("", max_length=120)
    department_id: int | None = None
    kind: Literal["app", "domain"]
    pattern: Pattern
    action: Literal["block", "allow"] = "block"
    days: Days = "0,1,2,3,4,5,6"
    start_time: Time = None
    end_time: Time = None
    enabled: bool = True


def _policy_changed(db: Session):
    after_commit(db, hub.wake_all)
    after_commit(db, router.sync_soon)


def _software_changed(db: Session):
    db.flush()
    ingest.recheck_all_software(db)


def table(path: str, model, schema, changed=None, reader=viewer) -> APIRouter:
    r = APIRouter(prefix=f"/{path}", tags=[path])

    def label(row) -> str:
        return str(getattr(row, "name", "") or getattr(row, "serial", "") or getattr(row, "pattern", ""))

    def save(db, user, request, action, row, detail):
        try:
            db.flush()
            if changed:
                changed(db)
            audit.log(db, user.username, f"{path}.{action}", label(row), detail, client_ip(request))
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "That name already exists, or the department does not")

    @r.get("")
    def list_(_: User = Depends(reader), db: Session = Depends(get_db)):
        return [as_dict(x) for x in db.scalars(select(model).order_by(model.id.desc()))]

    @r.post("")
    def create(body: schema, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
        row = model(**body.model_dump())
        db.add(row)
        save(db, user, request, "create", row, body.model_dump())
        return as_dict(row)

    @r.put("/{id}")
    def update(id: int, body: schema, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
        row = db.get(model, id)
        if not row:
            raise HTTPException(404, "Not found")
        diff = {k: [getattr(row, k), v] for k, v in body.model_dump().items() if getattr(row, k) != v}
        for k, v in body.model_dump().items():
            setattr(row, k, v)
        save(db, user, request, "update", row, diff)
        return as_dict(row)

    @r.delete("/{id}")
    def remove(id: int, request: Request, user: User = Depends(admin), db: Session = Depends(get_db)):
        row = db.get(model, id)
        if not row:
            raise HTTPException(404, "Not found")
        detail = as_dict(row)
        db.delete(row)
        save(db, user, request, "delete", row, detail)
        return {"ok": True}

    return r


routers = [
    table("departments", Department, DepartmentIn, _policy_changed, report_viewer),
    table("licenses", SoftwareLicense, LicenseIn),
    table("software-policies", SoftwarePolicy, SoftwarePolicyIn, _software_changed),
    table("usb-devices", UsbDevice, UsbIn, _policy_changed),
    table("scripts", Script, ScriptIn),
    table("power-schedules", PowerSchedule, PowerIn),
    table("category-rules", CategoryRule, CategoryIn),
    table("access-rules", AccessRule, AccessIn, _policy_changed),
]
