"""Audit trail. Rows are written in the same transaction as the action they describe, then sealed
into an HMAC chain, so editing, deleting or reordering a sealed row is detectable."""
import json
import threading

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import AuditLog
from ..security import sign

_lock = threading.Lock()


def log(db: Session, actor: str, action: str, target: str = "", detail: dict | None = None, ip: str = "") -> None:
    db.add(AuditLog(actor=actor, action=action, target=target[:255], detail=detail, ip=ip))


def _seal(prev: str, r: AuditLog) -> str:
    return sign(json.dumps([prev, r.seal_no, r.id, r.at.isoformat(), r.actor, r.action, r.target, r.detail, r.ip],
                           sort_keys=True, ensure_ascii=False))


def seal_pending() -> None:
    with _lock, SessionLocal() as db:
        last = db.scalar(select(AuditLog).where(AuditLog.seal_no.is_not(None)).order_by(AuditLog.seal_no.desc()).limit(1))
        n, prev = (last.seal_no, last.seal) if last else (0, "")
        for r in db.scalars(select(AuditLog).where(AuditLog.seal_no.is_(None)).order_by(AuditLog.id)):
            n += 1
            r.seal_no = n
            r.seal = prev = _seal(prev, r)
        db.commit()


def verify(db: Session) -> dict:
    seal_pending()
    prev, n = "", 0
    for r in db.scalars(select(AuditLog).where(AuditLog.seal_no.is_not(None)).order_by(AuditLog.seal_no).execution_options(yield_per=500)):
        n += 1
        if r.seal_no != n or r.seal != _seal(prev, r):
            return {"ok": False, "checked": n, "broken_at": r.id}
        prev = r.seal
    return {"ok": True, "checked": n, "broken_at": None, "total": db.scalar(select(func.count(AuditLog.id)))}
