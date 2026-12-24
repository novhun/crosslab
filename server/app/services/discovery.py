"""Finds everything on the local network without an agent: a sweep makes this computer ask for every
address, then its own ARP table (and the router's, when connected) says who answered."""
import ipaddress
import logging
import re
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import lan_ip
from ..db import after_commit, now
from ..models import Device, NetworkHost, Setting
from . import router, settings
from .alerts import raise_alert
from .hub import hub

log = logging.getLogger("crosslab.discovery")
_scanning = threading.Lock()
_names = ThreadPoolExecutor(32, thread_name_prefix="names")


def norm_mac(mac: str) -> str | None:
    """AA:BB:CC:DD:EE:FF, or None. macOS leaves out leading zeros: 0:1b:2:…"""
    parts = re.split(r"[:-]", mac.strip())
    if len(parts) != 6 or not all(re.fullmatch(r"[0-9a-fA-F]{1,2}", p) for p in parts):
        return None
    out = ":".join(p.zfill(2) for p in parts).upper()
    # Broadcast, multicast and empty entries are not machines.
    return None if int(out[:2], 16) & 1 or out == "00:00:00:00:00:00" else out


def is_random(mac: str) -> bool:
    """Phones invent a MAC address per Wi-Fi network; those have the "locally administered" bit."""
    return bool(int(mac[:2], 16) & 2)


@lru_cache(4096)
def vendor(mac: str) -> str:
    if is_random(mac):
        return "(random address)"
    from netaddr import EUI, NotRegisteredError
    try:
        return EUI(mac).oui.registration().org[:190]
    except NotRegisteredError:
        return ""


def parse_arp(text: str) -> dict[str, str]:
    """{ip: mac} from `arp -an` (macOS, Linux), `arp -a` (Windows) or /proc/net/arp."""
    out = {}
    for line in text.splitlines():
        ip = re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", line)
        mac = re.search(r"(?<![\w:-])[0-9a-fA-F]{1,2}(?:[:-][0-9a-fA-F]{1,2}){5}(?![\w:-])", line)
        if ip and mac and (m := norm_mac(mac[0])):
            out[ip[0]] = m
    return out


def arp_table() -> dict[str, str]:
    proc = Path("/proc/net/arp")
    if proc.exists():
        return parse_arp(proc.read_text())
    try:
        return parse_arp(subprocess.run(["arp", "-a" if sys.platform == "win32" else "-an"], capture_output=True, text=True, errors="replace", timeout=30).stdout)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("arp: %s", e)
        return {}


def networks(csv: str) -> list[ipaddress.IPv4Network]:
    if settings.ids(csv):
        return [ipaddress.ip_network(n, strict=False) for n in sorted(settings.ids(csv))]
    own = ipaddress.ip_network(f"{lan_ip()}/24", strict=False)
    return [own] if own.is_private and not own.is_loopback else []


def sweep(nets) -> None:
    """One empty datagram per address, to the discard port. The computer must look up the MAC address first,
    and that is all this is for: no port is probed, and no administrator rights are needed."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for i, ip in enumerate(ip for n in nets for ip in n.hosts()):
            try:
                s.sendto(b"", (str(ip), 9))
            except OSError:
                pass  # no route, or the address is known to be down
            if i % 32 == 31:
                time.sleep(0.05)
    time.sleep(3)


def _hostname(ip: str) -> str:
    try:
        return socket.gethostbyaddr(ip)[0].split(".")[0][:255]
    except OSError:
        return ""


def hostnames(ips: list[str]) -> dict[str, str]:
    jobs = {ip: _names.submit(_hostname, ip) for ip in ips}
    end, out = time.time() + 6, {}
    for ip, j in jobs.items():
        try:
            out[ip] = j.result(max(0, end - time.time()))
        except TimeoutError:
            j.cancel()
    return out


def record(db: Session, found: dict[str, dict], nets) -> dict:
    """found: {mac: {"ip", "hostname"}}. New machines raise an alert, except in the very first scan."""
    s = settings.get(db, "network")
    baseline = db.get(Setting, "last_scan")
    agents = {d.mac.upper(): d for d in db.scalars(select(Device).where(Device.revoked.is_(False))) if d.mac}
    known = {h.mac: h for h in db.scalars(select(NetworkHost))}
    new = []
    for mac, f in found.items():
        h = known.get(mac)
        if not h:
            h = NetworkHost(mac=mac, vendor=vendor(mac), trusted=mac in agents)
            db.add(h)
            new.append(h)
        h.ip, h.online, h.last_seen = f["ip"], True, now()
        h.hostname = f.get("hostname") or (agents[mac].hostname if mac in agents else "") or h.hostname or ""
        if mac in agents and not h.trusted:
            h.trusted = True
    for mac, h in known.items():
        # Only what this scan could have seen: another subnet that was not scanned says nothing.
        if mac not in found and h.online and any(ipaddress.ip_address(h.ip) in n for n in nets):
            h.online = False
    db.flush()
    strangers = [h for h in new if not h.trusted] if baseline else []
    protected = protected_ips(db)
    for h in strangers:
        if s.block_unknown and h.ip not in protected:
            h.blocked, h.block_reason = True, "Automatic: unknown device"
        if s.rogue_alerts:
            raise_alert(db, "rogue_device", "critical" if h.blocked else "warning", f"Unknown device on the network: {h.name}",
                        f"IP {h.ip}, MAC {h.mac}, {h.vendor or 'unknown maker'}." + (" It was blocked on the router." if h.blocked else ""), key=h.mac)
    if any(h.blocked for h in strangers):
        after_commit(db, router.sync_soon)
    result = {"at": now().isoformat() + "Z", "found": len(found), "new": len(new), "networks": [str(n) for n in nets]}
    if baseline:
        baseline.value = result
    else:
        db.add(Setting(key="last_scan", value=result))
    after_commit(db, lambda: hub.publish("hosts"))
    return result


def protected_ips(db: Session) -> set[str]:
    """Blocking these would cut off the whole system: this server and the router."""
    from urllib.parse import urlsplit
    return {lan_ip(), "127.0.0.1", urlsplit(settings.get(db, "router").url).hostname or ""} - {""}


def scan(db: Session) -> dict:
    """Takes about five seconds per /24. Only one runs at a time."""
    if not _scanning.acquire(blocking=False):
        raise RuntimeError("A scan is already running")
    try:
        nets = networks(settings.get(db, "network").subnets)
        db.rollback()  # do not hold a transaction open while the network answers
        if not nets:
            raise RuntimeError("This server has no private network address. Enter the network to scan in Settings.")
        sweep(nets)
        table = arp_table()
        found = {mac: {"ip": ip} for ip, mac in table.items() if any(ipaddress.ip_address(ip) in n for n in nets)}
        try:
            for row in router.neighbours(db):
                mac = norm_mac(row["mac"])
                if mac and row["ip"]:
                    found[mac] = {**found.get(mac, {}), **{k: v for k, v in row.items() if v and k != "mac"}}
                    net = ipaddress.ip_network(f"{row['ip']}/24", strict=False)
                    if not any(ipaddress.ip_address(row["ip"]) in n for n in nets):
                        nets.append(net)
        except router.RouterError as e:
            log.warning("router: %s", e)
        if not table and not found:
            # There is always at least a router, so this is a failure and not an empty network.
            raise RuntimeError("This computer showed no network neighbours at all." + (
                " On macOS, allow Python under System Settings > Privacy & Security > Local Network, then restart the server." if sys.platform == "darwin" else ""))
        for ip, name in hostnames([f["ip"] for f in found.values() if not f.get("hostname")]).items():
            for f in found.values():
                if f["ip"] == ip and not f.get("hostname"):
                    f["hostname"] = name
        result = record(db, found, nets)
        db.commit()
        return result
    finally:
        _scanning.release()


def due(db: Session) -> bool:
    s = settings.get(db, "network")
    if not s.scan_enabled:
        return False
    last = db.get(Setting, "last_scan")
    return not last or last.value["at"].rstrip("Z") < (now() - timedelta(minutes=s.scan_minutes) + timedelta(seconds=10)).isoformat()


def find(db: Session, text: str) -> list[NetworkHost]:
    text = text.strip()
    mac = norm_mac(text)
    if not text:
        return []
    return list(db.scalars(select(NetworkHost).where((NetworkHost.mac == mac) if mac else (NetworkHost.ip == text) | (NetworkHost.label == text) | (NetworkHost.hostname == text))))


def set_blocked(db: Session, h: NetworkHost, on: bool, reason: str = "") -> None:
    """Raises ValueError when it would do nothing or cut off the system itself."""
    if on:
        if not settings.get(db, "router").enabled:
            raise ValueError("Connect the router in Settings first; without it only machines with an agent can be blocked.")
        if h.ip in protected_ips(db):
            raise ValueError("This is the CrossLab server or the router itself.")
    h.blocked, h.block_reason = on, reason[:255] if on else ""
    after_commit(db, router.sync_soon)
    after_commit(db, lambda: hub.publish("hosts"))
