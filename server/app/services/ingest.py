"""Turns what agents report into rows and alerts."""
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import ActivityDay, ActivityLog, Device, FileTransfer, HardwareChange, IdlePeriod, InstalledSoftware, MetricSample, UsbDevice, UsbEvent
from . import anomaly, policy, settings
from .alerts import clear_alert, raise_alert
from .commands import set_isolated


def _gb(n) -> str:
    return f"{(n or 0) / 1024 ** 3:.1f} GB"


def _describe(kind: str, item: dict) -> str:
    return f"{item.get('model') or kind} {_gb(item.get('size'))} (SN {item.get('serial') or '-'})"[:255]


def diff_hardware(old: dict, new: dict) -> list[tuple[str, str, str, str]]:
    """[(component, change, old, new)]. A value the agent could not read this time (None or empty)
    is not a change: a permission problem must not look like a stolen part."""
    out = []
    for field, label in (("cpu", "CPU"), ("serial", "Serial number"), ("board", "Mainboard")):
        a, b = old.get(field), new.get(field)
        if a and b and a != b:
            out.append((label, "changed", str(a)[:255], str(b)[:255]))
    # Ignore small differences: firmware and integrated graphics reserve a varying slice of RAM.
    a, b = old.get("ram_total") or 0, new.get("ram_total") or 0
    if a and b and abs(a - b) > a * 0.05:
        out.append(("RAM", "removed" if b < a else "added", _gb(a), _gb(b)))
    for field, label in (("disks", "Disk"), ("ram_modules", "RAM module")):
        if not old.get(field) or not new.get(field):
            continue
        before = {m["serial"]: m for m in old[field] if m.get("serial")}
        after = {m["serial"]: m for m in new[field] if m.get("serial")}
        out += [(label, "removed", _describe(label, m), "") for s, m in before.items() if s not in after]
        out += [(label, "added", "", _describe(label, m)) for s, m in after.items() if s not in before]
    return out


def hardware(db: Session, d: Device, hw: dict) -> None:
    if d.hardware:
        # Keep the last known value where this report has none, so it stays the baseline.
        merged = {**d.hardware, **{k: v for k, v in hw.items() if v not in (None, "", [])}}
        for component, change, old, new in diff_hardware(d.hardware, hw):
            db.add(HardwareChange(device_id=d.id, component=component, change=change, old=old, new=new))
            raise_alert(db, "hardware_change", "warning" if change == "added" else "critical", f"{component} {change}",
                        " → ".join(x for x in (old, new) if x), d, f"{component}:{old}:{new}")
        d.hardware = merged
    else:
        d.hardware = hw


def software(db: Session, d: Device, items: list[dict]) -> None:
    if not items:
        return
    seen = {i["name"][:255]: i for i in items if i.get("name")}
    have = {s.name: s for s in db.scalars(select(InstalledSoftware).where(InstalledSoftware.device_id == d.id))}
    # MySQL compares names case-insensitively, so do the same here for every engine.
    lower = {n.lower(): s for n, s in have.items()}
    keep = set()
    for name, i in seen.items():
        if name.lower() in keep:
            continue
        keep.add(name.lower())
        row = lower.get(name.lower())
        if row:
            row.version = str(i.get("version") or "")[:120]
        else:
            db.add(InstalledSoftware(device_id=d.id, name=name, version=str(i.get("version") or "")[:120], publisher=str(i.get("publisher") or "")[:255]))
    gone = [s for n, s in lower.items() if n not in keep]
    for s in gone:
        clear_alert(db, "unauthorized_software", d, s.name)
        db.delete(s)
    check_software(db, d, list(seen))


def check_software(db: Session, d: Device, names: list[str]) -> None:
    bad = policy.unauthorized(db, d, names)
    for n in names:
        if n in bad:
            raise_alert(db, "unauthorized_software", "warning", f"Unauthorized software: {n}", f"Reason: {bad[n]}", d, n)
        else:
            clear_alert(db, "unauthorized_software", d, n)


def metrics(db: Session, d: Device, m: dict) -> None:
    d.metrics = m
    disks = m.get("disks") or []
    worst = max(disks, key=lambda x: x["percent"], default=None)
    db.add(MetricSample(device_id=d.id, cpu=m.get("cpu") or 0, mem=m.get("mem") or 0, disk=worst["percent"] if worst else 0,
                        temp=m.get("temp"), battery_health=m.get("battery_health"), sent=max(0, m.get("sent") or 0),
                        recv=max(0, m.get("recv") or 0), ext_sent=m.get("ext_sent")))
    h = settings.get(db, "health")

    def rule(type, bad, title, message="", key=""):
        if bad:
            raise_alert(db, type, "warning", title, message, d, key)
        elif bad is False:
            clear_alert(db, type, d, key)

    for x in disks:
        rule("disk_full", x["percent"] > h.disk_pct, f"Disk {x['mount']} is {x['percent']:.0f}% full", f"{_gb(x['free'])} left", x["mount"])
    if m.get("temp") is not None:
        # Two samples in a row, so a one-second spike does not page anyone.
        prev = db.scalars(select(MetricSample.temp).where(MetricSample.device_id == d.id).order_by(MetricSample.id.desc()).limit(2)).all()
        rule("cpu_hot", all(t is not None and t > h.cpu_temp for t in prev) and len(prev) == 2, f"CPU is running hot: {m['temp']:.0f}°C")
    if m.get("battery_health") is not None:
        rule("battery_worn", m["battery_health"] < h.battery_health, f"Battery is worn: {m['battery_health']:.0f}% of its design capacity left")
    db.flush()
    anomaly.check(db, d)


def _when(v, fallback: datetime) -> datetime:
    """Agents queue events while offline, so they carry their own time. Never accept one from the future."""
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "")).replace(tzinfo=None, microsecond=0)
        return min(t, fallback)
    except ValueError:
        return fallback


def events(db: Session, d: Device, batch: list[dict], at: datetime) -> None:
    for e in batch:
        kind, when = e.get("kind"), _when(e.get("at"), at)
        if kind == "usb":
            serial, name, action = str(e.get("serial") or "")[:190], str(e.get("name") or "USB")[:255], str(e.get("action"))[:20]
            db.add(UsbEvent(device_id=d.id, at=when, serial=serial, name=name, action=action))
            if action in ("blocked", "block_failed"):
                failed = action == "block_failed"
                raise_alert(db, "usb_blocked", "critical" if failed else "warning",
                            "Unregistered USB drive could NOT be blocked" if failed else "Unregistered USB drive blocked",
                            f"{name}, serial {serial or 'unknown'}", d, serial or name)
        elif kind == "file":
            db.add(FileTransfer(device_id=d.id, at=when, channel=str(e.get("channel"))[:20], target=str(e.get("target") or "")[:255],
                                filename=str(e.get("filename") or "")[:500], size=max(0, int(e.get("size") or 0))))
        elif kind == "activity":
            day, app, domain = str(e["day"])[:10], str(e["app"])[:120], str(e.get("domain") or "")[:120]
            secs = max(0, min(int(e["seconds"]), 86400))
            row = db.scalar(select(ActivityDay).where(ActivityDay.device_id == d.id, ActivityDay.day == day, ActivityDay.app == app, ActivityDay.domain == domain))
            if row:
                row.seconds += secs
            else:
                db.add(ActivityDay(device_id=d.id, day=day, app=app, domain=domain, seconds=secs))
                db.flush()
        elif kind == "window":
            # Checked here too: an agent that has not heard of a changed setting yet must not add rows.
            mon = settings.get(db, "monitoring")
            if mon.history:
                db.add(ActivityLog(device_id=d.id, at=when, seconds=max(0, min(int(e["seconds"]), 86400)), user=str(e.get("user") or "")[:120], app=str(e["app"])[:120],
                                   domain=str(e.get("domain") or "")[:120], title=str(e.get("title") or "")[:255] if mon.window_titles else "",
                                   url=str(e.get("url") or "")[:500] if mon.full_urls else ""))
        elif kind == "clipboard":
            what, app = str(e.get("what"))[:100], str(e.get("app") or "?")[:120]
            db.add(FileTransfer(device_id=d.id, at=when, channel="clipboard", target=app, filename=what, size=max(0, int(e.get("size") or 0))))
            raise_alert(db, "clipboard", "warning", f"Sensitive text copied: {what}", f"In {app}. The text itself is never sent or stored.", d, what)
        elif kind == "attack":
            _attack(db, d, e)
        elif kind == "idle":
            db.add(IdlePeriod(device_id=d.id, day=str(e["day"])[:10], start=when, seconds=max(0, min(int(e["seconds"]), 86400))))
        elif kind == "tamper":
            raise_alert(db, "agent_tamper", "critical", "Someone tampered with the agent", str(e.get("detail") or "")[:500], d, str(e.get("detail"))[:100])
        elif kind == "signin_unavailable":
            raise_alert(db, "signin_unavailable", "critical", "The sign-in screen cannot be shown on this machine", str(e.get("detail") or "")[:300], d)
        elif kind == "app_blocked":
            raise_alert(db, "app_blocked", "info", f"Blocked app closed: {str(e.get('app'))[:100]}", "", d, str(e.get("app"))[:100])


def _attack(db: Session, d: Device, e: dict) -> None:
    what = {"port_scan": "Port scan", "network_scan": "Network scan", "flood": "Flood of connections (possible DDoS)"}.get(str(e.get("attack")))
    if not what:
        raise ValueError("Unknown attack")
    isolate = settings.get(db, "dlp").isolate_on_attack and not d.auto_isolate_exempt
    new = raise_alert(db, "network_attack", "critical", f"{what} coming from this machine",
                      str(e.get("detail") or "")[:300] + (" The network was cut off automatically." if isolate else ""), d, str(e["attack"]))
    if new and isolate and not d.isolated:
        set_isolated(db, d, True, f"Automatic: {what.lower()}")


def approved_serial(db: Session, serial: str) -> bool:
    return bool(serial and db.scalar(select(UsbDevice.id).where(UsbDevice.serial == serial, UsbDevice.approved.is_(True))))


def recheck_all_software(db: Session) -> None:
    for d in db.scalars(select(Device).where(Device.revoked.is_(False))):
        check_software(db, d, list(db.scalars(select(InstalledSoftware.name).where(InstalledSoftware.device_id == d.id))))


def forget(db: Session, d: Device) -> None:
    db.execute(delete(Device).where(Device.id == d.id))
