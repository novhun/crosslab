"""Brings agents back that lost this server: after it got another address, or after a computer moved to another network.
The server calls out its addresses, signed by its CA; agents without a connection check them and come back as the same machine."""
import base64
import json
import logging
import socket
import sys
import time

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import config, lan_ip
from ..models import Device, RejoinRequest
from . import pki, settings
from .commands import is_online

log = logging.getLogger("crosslab.locate")
CALL_PORT = 47616  # UDP; crosslab_agent/network.py has the same number
WAIT = 15


def addresses(db: Session) -> list[str]:
    """Every address agents can try, the usual one first."""
    ip = lan_ip()
    hosts = [f"{h}:{config.agent_port}" for h in (config.public_host, ip if not ip.startswith("127.") else "", socket.gethostname()) if h]
    more = [a if ":" in a else f"{a}:{config.agent_port}" for a in sorted(settings.ids(settings.get(db, "network").server_addresses))]
    return [f"https://{h}" for h in dict.fromkeys([*hosts, *more])]


def message(servers: list[str]) -> bytes:
    body = json.dumps({"servers": servers[:16]}).encode()
    # The prefix keeps this apart from certificates, which the same key signs.
    signature = pki.ca()[0].sign(b"crosslab-call:" + body, ec.ECDSA(hashes.SHA256()))
    return b"\n".join([b"CROSSLAB1", base64.b64encode(body), base64.b64encode(signature)])


def send(ips: list[str], data: bytes) -> int:
    """How many could be sent. Nobody answers on this port; agents come back through their usual connection."""
    sent = 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for i, ip in enumerate(ips):
            try:
                s.sendto(data, (ip, CALL_PORT))
                sent += 1
            except OSError:
                pass  # no route, or the address is known to be down
            if i % 32 == 31:
                time.sleep(0.05)
    return sent


def away(db: Session) -> list[Device]:
    return [d for d in db.scalars(select(Device).where(Device.revoked.is_(False), Device.kind == "agent").order_by(Device.hostname)) if not is_online(d)]


def call(db: Session, nets=()) -> int:
    """To every address of these networks, and to where each missing machine was last."""
    ips = [str(ip) for n in nets for ip in n.hosts()] + [d.ip for d in away(db) if d.ip and ":" not in d.ip]
    data = message(addresses(db))
    db.rollback()  # do not hold a transaction open while the network works
    return send(list(dict.fromkeys(ips)), data) if ips else 0


def came_back(db: Session, names: dict[str, str]) -> list[str]:
    db.rollback()
    db.expire_all()
    return sorted(names[d.id] for d in db.scalars(select(Device).where(Device.id.in_(names))) if is_online(d))


def find(db: Session) -> dict:
    """For the button in the dashboard: calls and waits a moment for those who are missing."""
    from .discovery import networks
    missing = {d.id: d.name for d in away(db)}
    nets = networks(settings.get(db, "network").subnets)
    if not call(db, nets):
        raise RuntimeError("Nothing could be sent to the network." + (
            " On macOS, allow Python under System Settings > Privacy & Security > Local Network, then restart the server." if sys.platform == "darwin" else " Check the network connection of this server."))
    # Machines that were deleted here answer too, with a request; nobody knows how many there are.
    back, end, least = [], time.time() + WAIT, time.time() + min(WAIT, 6)
    while time.time() < (end if len(back) < len(missing) else least):
        time.sleep(1)
        back = came_back(db, missing)
    return {"reconnected": back, "missing": sorted(set(missing.values()) - set(back)), "networks": [str(n) for n in nets],
            "asking": len(list(db.scalars(select(RejoinRequest.id).where(RejoinRequest.refused.is_(False)))))}
