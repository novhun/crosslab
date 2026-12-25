"""Queue work for agents. A command is a database row first, so it survives restarts and offline devices."""
import ipaddress
import re
import socket
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import after_commit, now
from ..models import Command, Device, Job
from .hub import hub

ONLINE_SECONDS = 90
# Commands that would be a nasty surprise if a machine picked them up hours later.
SHORT_LIVED = {"shutdown": 10, "restart": 10, "lock": 10, "sleep": 10, "message": 60, "screenshot": 5, "remote": 2, "wol_relay": 2, "neighbours": 1}


def is_online(d: Device) -> bool:
    return bool(d.last_seen and now() - d.last_seen < timedelta(seconds=ONLINE_SECONDS))


def queue(db: Session, device: Device, type: str, payload: dict, by: str, job: Job | None = None) -> Command:
    if device.kind != "agent" and type != "message":
        raise ValueError(f"{device.name} is a phone without the agent; it can only receive messages")
    minutes = SHORT_LIVED.get(type, 7 * 24 * 60)
    c = Command(device_id=device.id, type=type, payload=payload, created_by=by, job_id=job.id if job else None,
                expires_at=now() + timedelta(minutes=minutes))
    db.add(c)
    db.flush()
    after_commit(db, lambda: hub.wake(device.id))
    after_commit(db, lambda: hub.publish("commands"))
    return c


def set_isolated(db: Session, device: Device, on: bool, reason: str) -> None:
    device.isolated, device.isolate_reason = on, reason[:255] if on else ""
    after_commit(db, lambda: hub.wake(device.id))
    after_commit(db, lambda: hub.publish("devices"))


def find_devices(db: Session, text: str) -> list[Device]:
    text = text.strip()
    if not text:
        return []
    return list(db.scalars(select(Device).where(Device.revoked.is_(False), or_(Device.ip == text, Device.hostname == text, Device.label == text))))


def magic_packet(mac: str) -> bytes:
    digits = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(digits) != 12:
        raise ValueError(f"Bad MAC address: {mac!r}")
    return b"\xff" * 6 + bytes.fromhex(digits) * 16


def broadcast_addr(ip: str) -> str:
    try:
        return str(ipaddress.ip_network(f"{ip}/24", strict=False).broadcast_address)
    except ValueError:
        return "255.255.255.255"


def wake_device(db: Session, device: Device, by: str) -> None:
    """Wake-on-LAN from the server and, because broadcasts do not cross routers, also from one
    online agent on the sleeping machine's own subnet."""
    packet = magic_packet(device.mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for addr in {"255.255.255.255", broadcast_addr(device.ip)}:
            try:
                s.sendto(packet, (addr, 9))
            except OSError:
                pass
    prefix = device.ip.rpartition(".")[0]
    if prefix:
        for peer in db.scalars(select(Device).where(Device.ip.like(prefix + ".%"), Device.id != device.id, Device.revoked.is_(False))):
            if is_online(peer):
                queue(db, peer, "wol_relay", {"mac": device.mac, "broadcast": broadcast_addr(device.ip)}, by)
                break
