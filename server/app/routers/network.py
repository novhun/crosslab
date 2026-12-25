"""Everything on the network, with or without an agent: discovery, blocking and speed limits."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import after_commit, as_dict, get_db
from ..models import Device, NetworkHost, Setting, User
from ..security import client_ip, operator, viewer
from ..services import audit, discovery, identify, router as mikrotik, settings
from ..services.alerts import clear_global
from ..services.hub import hub
from .devices import ReasonIn

router = APIRouter(tags=["network"])


def get_host(id: int, db: Session = Depends(get_db)) -> NetworkHost:
    h = db.get(NetworkHost, id)
    if not h:
        raise HTTPException(404, "Not found")
    return h


@router.get("/hosts")
def hosts(_: User = Depends(viewer), db: Session = Depends(get_db)):
    agents = {d.mac.upper(): d for d in db.scalars(select(Device).where(Device.revoked.is_(False))) if d.mac}
    protected = discovery.protected_ips(db)
    out = []
    for h in db.scalars(select(NetworkHost).order_by(NetworkHost.online.desc(), NetworkHost.ip)):
        d = agents.get(h.mac)
        dept = d.department if d else None
        out.append({**as_dict(h), "mac": h.mac if discovery.has_mac(h.mac) else "", "name": h.name, "device_id": d.id if d else None, "device": d.name if d else None, "os": d.os if d else identify.system(h.kind, [int(p) for p in h.ports.split(",") if p], h.vendor, h.hostname), "department": dept.name if dept else None,
                    "random_mac": discovery.is_random(h.mac), "protected": h.ip in protected,
                    "effective_down": h.limit_down or (dept.limit_down if dept else 0), "effective_up": h.limit_up or (dept.limit_up if dept else 0)})
    value = lambda key: row.value if (row := db.get(Setting, key)) else None
    s = settings.get(db, "network")
    return {"hosts": out, "last_scan": value("last_scan"), "scan_enabled": s.scan_enabled, "router_can": mikrotik.can(db), "router_enabled": settings.get(db, "router").enabled, "router": value("router_status")}


@router.post("/hosts/scan")
def scan(request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    audit.log(db, user.username, "network.scan", ip=client_ip(request))
    db.commit()
    try:
        return discovery.scan(db, full=True)
    except RuntimeError as e:
        raise HTTPException(409, str(e))


class HostIn(BaseModel):
    label: str = Field("", max_length=120)
    trusted: bool = False
    limit_down: int = Field(0, ge=0, le=10_000_000)
    limit_up: int = Field(0, ge=0, le=10_000_000)


@router.put("/hosts/{id}")
def edit_host(body: HostIn, request: Request, h: NetworkHost = Depends(get_host), user: User = Depends(operator), db: Session = Depends(get_db)):
    if (body.limit_down or body.limit_up) and "limit" not in mikrotik.can(db):
        raise HTTPException(422, "Only a MikroTik router, connected in Settings, can limit the speed")
    diff = {k: [getattr(h, k), v] for k, v in body.model_dump().items() if getattr(h, k) != v}
    for k, v in body.model_dump().items():
        setattr(h, k, v)
    if h.trusted:
        clear_global(db, "rogue_device", h.mac)
    audit.log(db, user.username, "host.update", f"{h.name} {h.mac}", diff, client_ip(request))
    after_commit(db, mikrotik.sync_soon)
    after_commit(db, lambda: hub.publish("hosts"))
    db.commit()
    return as_dict(h)


@router.post("/hosts/trust-all")
def trust_all(request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    """After the first scan: everything here now is ours."""
    n = 0
    for h in db.scalars(select(NetworkHost).where(NetworkHost.trusted.is_(False), NetworkHost.blocked.is_(False))):
        h.trusted = True
        clear_global(db, "rogue_device", h.mac)
        n += 1
    audit.log(db, user.username, "host.trust-all", "", {"count": n}, client_ip(request))
    after_commit(db, lambda: hub.publish("hosts"))
    db.commit()
    return {"trusted": n}


@router.post("/hosts/{id}/block")
def block(body: ReasonIn, request: Request, h: NetworkHost = Depends(get_host), user: User = Depends(operator), db: Session = Depends(get_db)):
    try:
        discovery.set_blocked(db, h, True, f"{user.username}: {body.reason}")
    except ValueError as e:
        raise HTTPException(409, str(e))
    audit.log(db, user.username, "host.block", f"{h.name} {h.mac}", {"reason": body.reason}, client_ip(request))
    db.commit()
    return as_dict(h)


@router.post("/hosts/{id}/unblock")
def unblock(request: Request, h: NetworkHost = Depends(get_host), user: User = Depends(operator), db: Session = Depends(get_db)):
    discovery.set_blocked(db, h, False)
    audit.log(db, user.username, "host.unblock", f"{h.name} {h.mac}", None, client_ip(request))
    db.commit()
    return as_dict(h)


@router.delete("/hosts/{id}")
def forget(request: Request, h: NetworkHost = Depends(get_host), user: User = Depends(operator), db: Session = Depends(get_db)):
    if h.blocked:
        raise HTTPException(409, "Unblock it first, or it would get its internet access back unnoticed")
    audit.log(db, user.username, "host.forget", f"{h.name} {h.mac}", None, client_ip(request))
    clear_global(db, "rogue_device", h.mac)
    db.delete(h)
    after_commit(db, mikrotik.sync_soon)
    after_commit(db, lambda: hub.publish("hosts"))
    db.commit()
    return {"ok": True}
