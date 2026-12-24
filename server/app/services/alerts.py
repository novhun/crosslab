from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import after_commit, now
from ..models import Alert, Device
from .hub import hub
from .notify import broadcast


def raise_alert(db: Session, type: str, severity: str, title: str, message: str = "", device: Device | None = None, key: str = "") -> bool:
    """One open alert per (type, device, key): a repeat only counts up. Returns True for a new alert."""
    dedupe = f"{type}:{device.id if device else ''}:{key}"[:190]
    a = db.scalar(select(Alert).where(Alert.dedupe == dedupe, Alert.status != "resolved").limit(1))
    if a:
        a.count += 1
        a.at = now()
        return False
    if device:
        title = f"[{device.name}] {title}"
    db.add(Alert(type=type, severity=severity, title=title[:255], message=message, device_id=device.id if device else None, dedupe=dedupe))
    db.flush()
    after_commit(db, lambda: broadcast(title, message, severity))
    after_commit(db, lambda: hub.publish("alerts"))
    return True


def clear_alert(db: Session, type: str, device: Device, key: str = "") -> None:
    a = db.scalar(select(Alert).where(Alert.dedupe == f"{type}:{device.id}:{key}"[:190], Alert.status != "resolved").limit(1))
    if a:
        a.status, a.handled_by = "resolved", "system"
        after_commit(db, lambda: hub.publish("alerts"))


def clear_global(db: Session, type: str, key: str = "") -> None:
    """The same for an alert that belongs to no machine."""
    a = db.scalar(select(Alert).where(Alert.dedupe == f"{type}::{key}"[:190], Alert.status != "resolved").limit(1))
    if a:
        a.status, a.handled_by = "resolved", "system"
        after_commit(db, lambda: hub.publish("alerts"))
