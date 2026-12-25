"""What each device must enforce, and how software and activity are classified."""
from datetime import datetime
from fnmatch import fnmatch

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import AccessRule, CategoryRule, Device, SoftwarePolicy, UsbDevice
from ..config import lan_ip
from . import apps, identify, locate, seats, settings, texts


def matches(kind: str, pattern: str, value: str) -> bool:
    p, v = pattern.lower().strip(), value.lower().strip()
    if not p or not v:
        return False
    if kind == "domain":
        p = p.removeprefix("*.")
        return v == p or v.endswith("." + p)
    if any(c in p for c in "*?["):
        return fnmatch(v, p)
    if kind == "app":
        return v.removesuffix(".exe") == p.removesuffix(".exe")
    return p in v  # software names: "Steam" also finds "Steam Client"


def _for_department(rules, dept):
    """A department's own rules come before the company-wide ones."""
    return [r for r in rules if r.department_id == dept and dept is not None] + [r for r in rules if r.department_id is None]


def rule_active(r: AccessRule, at: datetime) -> bool:
    """The same decision the agent makes in rules.py, for the router."""
    days, start, end = r.days.split(","), r.start_time, r.end_time
    clock, today, yesterday = at.strftime("%H:%M"), str(at.weekday()), str((at.weekday() - 1) % 7)
    if not start and not end:
        return today in days
    start, end = start or "00:00", end or "24:00"
    if start < end:
        return today in days and start <= clock < end
    return (today in days and clock >= start) or (yesterday in days and clock < end)


def ordered(rules: list[AccessRule]) -> list[AccessRule]:
    """Rules with hours first: "allow at lunch" must win over "blocked all day", whichever was added first."""
    return sorted(rules, key=lambda r: not (r.start_time or r.end_time))


def _scoped(db: Session, model, dept):
    return _for_department(list(db.scalars(select(model).where(or_(model.department_id.is_(None), model.department_id == dept)).order_by(model.id))), dept)


def device_policy(db: Session, d: Device) -> dict:
    dlp, prod, mon = settings.get(db, "dlp"), settings.get(db, "productivity"), settings.get(db, "monitoring")
    general = settings.get(db, "general")
    access = [r for r in _scoped(db, AccessRule, d.department_id) if r.enabled]
    return {
        "isolated": d.isolated,
        "usb_whitelist": dlp.usb_whitelist,
        "usb_serials": sorted(db.scalars(select(UsbDevice.serial).where(UsbDevice.approved.is_(True)))),
        "log_file_transfers": dlp.log_file_transfers,
        "tracking": prod.tracking,
        "idle_minutes": prod.idle_minutes,
        "history": mon.history,
        "window_titles": mon.history and mon.window_titles,
        "full_urls": mon.history and mon.full_urls,
        "screenshot": {"minutes": mon.screenshot_minutes, "start": mon.screenshot_start, "end": mon.screenshot_end} if periodic_screenshots(mon, d) else None,
        "clipboard": sorted(settings.ids(dlp.clipboard_words)) if dlp.clipboard_watch else None,
        "org_name": general.org_name,
        # The server scans the network itself: on that machine it must not look like an attack.
        "scanner_ports": list(identify.PORTS) if d.ip == lan_ip() else [],
        "servers": locate.addresses(db),
        "signin": {"required": seats.required(db, d), "offline": settings.get(db, "signin").offline},
        "notice": settings.get(db, "oversight").staff_notice,
        "only_apps": apps.limit(db, d),
        "language": general.language,
        "texts": texts.load(general.language, "agent"),
        "texts_version": texts.every("agent")[1],
        "rules": [{"kind": r.kind, "pattern": r.pattern, "action": r.action, "days": r.days, "start": r.start_time, "end": r.end_time}
                  for r in ordered([r for r in access if r.department_id]) + ordered([r for r in access if not r.department_id])],
    }


def periodic_screenshots(mon, d: Device) -> bool:
    return bool(mon.screenshot_minutes and mon.screenshot_department_id in (None, d.department_id))


class Classifier:
    """productive / unproductive / neutral for an (app, website) pair."""

    def __init__(self, db: Session):
        self.rules = list(db.scalars(select(CategoryRule).order_by(CategoryRule.id)))
        self.cache: dict = {}

    def __call__(self, app: str, domain: str, dept: int | None) -> str:
        key = (app, domain, dept)
        if key not in self.cache:
            rules = _for_department(self.rules, dept)
            # In a browser the website decides, not the browser.
            value, kind = (domain, "domain") if domain else (app, "app")
            self.cache[key] = next((r.category for r in rules if r.kind == kind and matches(kind, r.pattern, value)), "neutral")
        return self.cache[key]


def unauthorized(db: Session, d: Device, names: list[str]) -> dict[str, str]:
    """{software name: reason}"""
    rules = _scoped(db, SoftwarePolicy, d.department_id)
    allowlist = settings.get(db, "software").mode == "allowlist"
    out = {}
    for n in names:
        rule = next((r for r in rules if matches("software", r.pattern, n)), None)
        if rule and rule.action == "blocked":
            out[n] = rule.label or "blocked"
        elif not rule and allowlist:
            out[n] = "not on the allowlist"
    return out
