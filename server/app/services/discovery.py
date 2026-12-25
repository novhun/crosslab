"""Finds everything on the local network without an agent: a sweep makes this computer ask for every
address, then its own ARP table (and the router's, when connected) says who answered."""
import ipaddress
import json
import logging
import re
import select as polling
import socket
import struct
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
from ..models import Command, Device, NetworkHost, Setting
from . import identify, locate, router, settings, updates
from .alerts import raise_alert
from .commands import queue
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


def has_mac(key: str) -> bool:
    """Where the MAC address cannot be read, a machine is known by its IP address instead."""
    return ":" in key


def is_random(mac: str) -> bool:
    """Phones invent a MAC address per Wi-Fi network; those have the "locally administered" bit."""
    return has_mac(mac) and bool(int(mac[:2], 16) & 2)


@lru_cache(4096)
def vendor(mac: str) -> str:
    if not has_mac(mac):
        return ""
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
    and that is all this is for: it probes no port, and no administrator rights are needed."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for i, ip in enumerate(ip for n in nets for ip in n.hosts()):
            try:
                s.sendto(b"", (str(ip), 9))
            except OSError:
                pass  # no route, or the address is known to be down
            if i % 32 == 31:
                time.sleep(0.05)
    time.sleep(3)


def _checksum(b: bytes) -> int:
    n = sum(struct.unpack(f"!{len(b) // 2}H", b))
    n = (n >> 16) + (n & 0xFFFF)
    return ~(n + (n >> 16)) & 0xFFFF


def ping(ips: list[str]) -> set[str]:
    """Without administrator rights, which macOS allows."""
    got = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP) as s:
        s.setblocking(False)
        for turn in range(2):
            head = lambda c: struct.pack("!BBHHH", 8, 0, c, 77, turn) + b"crosslab"
            for i, ip in enumerate(ips):
                try:
                    s.sendto(head(_checksum(head(0))), (ip, 0))
                except OSError:
                    pass
                if i % 32 == 31:
                    time.sleep(0.02)
            end = time.time() + 2
            while (left := end - time.time()) > 0:
                if polling.select([s], [], [], left)[0]:
                    got.add(s.recvfrom(1500)[1][0])
    return got & set(ips)


def _knock(ip: str) -> str:
    try:
        with socket.create_connection((ip, 445), timeout=1.2):
            return "there"
    except ConnectionRefusedError:
        return "there"
    except TimeoutError:
        return "silent"
    except OSError:
        return "absent"


def probe(nets) -> set[str]:
    """macOS 27 hides the neighbour table from programs like this one, even when they may use the local network. So ask each
    address directly. A machine whose firewall answers nothing still differs from an empty address: for that one the
    system soon reports that there is nobody."""
    ips = [str(ip) for n in nets for ip in n.hosts()]
    there = ping(ips)
    silent = [ip for ip in ips if ip not in there]
    with ThreadPoolExecutor(250, thread_name_prefix="probe") as pool:
        for _ in range(6):
            if not silent:
                break
            answers = dict(zip(silent, pool.map(_knock, silent)))
            there |= {ip for ip, a in answers.items() if a == "there"}
            silent = [ip for ip, a in answers.items() if a == "silent"]
            time.sleep(0.6)
    # Behind a router "nobody there" is never reported, so silence only means something in our own network.
    own = ipaddress.ip_network(f"{lan_ip()}/24", strict=False)
    silent = [ip for ip in silent if ipaddress.ip_address(ip) in own]
    return there | (set(silent) if len(silent) < 100 else set())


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


def record(db: Session, found: dict[str, dict], nets, by_ip=False) -> dict:
    """found: {mac: {"ip", "hostname"}}. New machines raise an alert, except in the very first scan."""
    s = settings.get(db, "network")
    baseline = db.get(Setting, "last_scan")
    agents = {d.mac.upper(): d for d in db.scalars(select(Device).where(Device.revoked.is_(False))) if d.mac}
    known = {h.mac: h for h in db.scalars(select(NetworkHost))}
    new, old_ones = [], set()
    for mac, f in found.items():
        h = known.get(mac)
        if not h:
            old = known.get(f["ip"]) if has_mac(mac) else None  # listed by its address until now
            h = NetworkHost(mac=mac, label=old.label if old else "", vendor=vendor(mac), trusted=mac in agents)
            db.add(h)
            new.append(h)
            if old:
                old_ones.add(mac)
                h.trusted, h.first_seen = h.trusted or old.trusted, old.first_seen
                db.delete(known.pop(f["ip"]))
        h.ip, h.online, h.last_seen = f["ip"], True, now()
        h.hostname = f.get("hostname") or (agents[mac].hostname if mac in agents else "") or h.hostname or ""
        if "ports" in f:
            h.ports, h.checked_at = ",".join(map(str, f["ports"])), now()
            h.kind = "computer" if mac in agents else identify.kind(f["ports"], h.vendor, h.hostname, f.get("netbios", False), is_random(mac))
        if mac in agents and not h.trusted:
            h.trusted = True
    for mac, h in known.items():
        # Only what this scan could have seen: another subnet that was not scanned says nothing.
        if mac not in found and h.online and any(ipaddress.ip_address(h.ip) in n for n in nets):
            h.online = False
    db.flush()
    strangers = [h for h in new if not h.trusted and has_mac(h.mac) and h.mac not in old_ones] if baseline else []
    protected = protected_ips(db)
    for h in strangers:
        if s.block_unknown and h.ip not in protected:
            h.blocked, h.block_reason = True, "Automatic: unknown device"
        if s.rogue_alerts:
            raise_alert(db, "rogue_device", "critical" if h.blocked else "warning", f"Unknown device on the network: {h.name}",
                        f"IP {h.ip}, MAC {h.mac}, {h.vendor or 'unknown maker'}." + (" It was blocked on the router." if h.blocked else ""), key=h.mac)
    if any(h.blocked for h in strangers):
        after_commit(db, router.sync_soon)
    result = {"at": now().isoformat() + "Z", "found": len(found), "new": len(new), "networks": [str(n) for n in nets], "by_ip": by_ip}
    if baseline:
        baseline.value = result
    else:
        db.add(Setting(key="last_scan", value=result))
    after_commit(db, lambda: hub.publish("hosts"))
    return result


def protected_ips(db: Session) -> set[str]:
    """Blocking these would cut off the whole system: this server and the router."""
    from urllib.parse import urlsplit
    return {lan_ip(), "127.0.0.1", urlsplit(settings.get(db, "router").url).hostname or "", *db.scalars(select(NetworkHost.ip).where(NetworkHost.kind == "router"))} - {""}


def ask_agents(db: Session, nets) -> list[str]:
    """One online machine per network, to report its neighbours. Those on macOS see none, like this server there."""
    out = []
    ready = [d for d in db.scalars(select(Device).where(Device.revoked.is_(False), Device.kind == "agent", Device.os != "macOS").order_by(Device.last_seen.desc()))
             if locate.is_online(d) and re.fullmatch(r"[\d.]+", d.ip or "") and (updates.semver(d.agent_version) or ()) >= (1, 11, 0)]
    for n in nets:
        d = next((d for d in ready if ipaddress.ip_address(d.ip) in n), None)
        if d:
            out.append(queue(db, d, "neighbours", {"networks": [str(n)]}, "network scan").id)
    db.commit()
    return out


def agents_answers(db: Session, ids: list[str], nets, seconds: float) -> dict[str, str]:
    """{ip: mac}. What does not come in time is left out; the next scan asks again."""
    out, end = {}, time.time() + seconds
    while ids:
        db.rollback()
        db.expire_all()
        rows = [db.get(Command, id) for id in ids]
        if all(not c or c.finished_at for c in rows) or time.time() > end:
            for c in rows:
                if c and c.status == "success":
                    try:
                        for ip, mac in json.loads(c.output):
                            if (m := norm_mac(str(mac))) and any(ipaddress.ip_address(ip) in n for n in nets):
                                out[ip] = m
                    except (ValueError, TypeError):
                        log.warning("neighbours of %s: not understood", c.device_id)
                if c:
                    db.delete(c)  # a means to an end, not something to keep in the history
            db.commit()
            break
        time.sleep(0.5)
    return out


def scan(db: Session, full=False) -> dict:
    """Ten to thirty seconds per /24. Only one runs at a time. full: look at every device's services again, not only at new ones."""
    if not _scanning.acquire(blocking=False):
        raise RuntimeError("A scan is already running")
    try:
        nets = networks(settings.get(db, "network").subnets)
        missing = {d.id: d.name for d in locate.away(db)}
        db.rollback()  # do not hold a transaction open while the network answers
        if not nets:
            raise RuntimeError("This server has no private network address. Enter the network to scan in Settings.")
        locate.call(db, nets)  # agents that lost this server come back during the sweep
        sweep(nets)
        table = arp_table()
        hidden = not table and sys.platform == "darwin"
        asked = ask_agents(db, nets if hidden else [n for n in nets if ipaddress.ip_address(lan_ip()) not in n])
        there = probe(nets) if hidden else set()
        table = {**agents_answers(db, asked, nets, 12), **table}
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
        rest = there - {f["ip"] for f in found.values()}
        told = identify.ask(sorted(rest | {f["ip"] for f in found.values()}))
        if rest:
            # The device's own word, its agent's, or what this address had within the last day.
            macs = {h.ip: h.mac for h in db.scalars(select(NetworkHost).where(NetworkHost.last_seen > now() - timedelta(days=1)).order_by(NetworkHost.last_seen)) if has_mac(h.mac)}
            macs |= {d.ip: d.mac.upper() for d in db.scalars(select(Device).where(Device.revoked.is_(False))) if d.mac and locate.is_online(d)}
            macs |= {ip: m for ip, t in told.items() if (m := norm_mac(t.get("mac", "")))}
            for ip in rest:
                mac = macs.get(ip, ip)
                found[ip if mac in found else mac] = {"ip": ip}
        by_ip = sum(not has_mac(k) for k in found) * 2 >= len(found)
        if not found:
            # There is always at least a router, so this is a failure and not an empty network.
            raise RuntimeError("This computer showed no network neighbours at all." + (
                " On macOS, check that Python is allowed under System Settings > Privacy & Security > Local Network." if sys.platform == "darwin" else ""))
        for f in found.values():
            t = told.get(f["ip"], {})
            f["hostname"], f["netbios"] = f.get("hostname") or t.get("hostname", ""), "netbios" in t
        fresh = set() if full else {h.mac for h in db.scalars(select(NetworkHost).where(NetworkHost.checked_at > now() - timedelta(days=1)))}
        db.rollback()
        look = {f["ip"]: f for mac, f in found.items() if mac not in fresh}
        for ip, ports in identify.services(sorted(look)).items():
            look[ip]["ports"] = ports
        for ip, name in hostnames([f["ip"] for f in found.values() if not f.get("hostname")]).items():
            for f in found.values():
                if f["ip"] == ip and not f.get("hostname"):
                    f["hostname"] = name
        result = record(db, found, nets, by_ip)
        db.commit()
        return {**result, "reconnected": locate.came_back(db, missing) if missing else []}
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
        if not has_mac(h.mac):
            raise ValueError("The MAC address of this device is not known, and the router blocks by MAC address.")
        if "block" not in router.can(db):
            raise ValueError("This router cannot block devices for CrossLab; only machines with an agent can be blocked." if router.can(db) else
                             "Connect the router in Settings first; without it only machines with an agent can be blocked.")
        if h.ip in protected_ips(db):
            raise ValueError("This is the CrossLab server or the router itself.")
    h.blocked, h.block_reason = on, reason[:255] if on else ""
    after_commit(db, router.sync_soon)
    after_commit(db, lambda: hub.publish("hosts"))
