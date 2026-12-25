"""Controls the internet access of machines without an agent, on the router: MikroTik (RouterOS 7
REST API) here, other makers in vendors.py.

The database says what should be true and sync() makes the router match, so a restarted router, a changed
IP address or a rule that starts at noon all end up right by themselves. Only entries whose comment starts
with "crosslab" are ever changed or removed."""
import hashlib
import hmac
import logging
import socket
import ssl
import threading
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal, now
from ..models import AccessRule, Device, NetworkHost, Setting
from . import settings

log = logging.getLogger("crosslab.router")
TAG = "crosslab"
RAW, QUEUE, DNS, CONNECTIONS = "/ip/firewall/raw", "/queue/simple", "/ip/dns/static", "/ip/firewall/connection"
# What CrossLab can do with each. "read": who is on the network, with MAC addresses.
CAN = {"mikrotik": ("read", "block", "limit", "dns"), "omada": ("read", "block"), "unifi": ("read", "block"), "meraki": ("read", "block"), "iosxe": ("read",), "snmp": ("read",)}
_lock = threading.Lock()
_wake = threading.Event()


class RouterError(RuntimeError):
    pass


def _presented(host: str, port: int) -> bytes:
    """The certificate the router shows, unverified: only to compare it with the pinned fingerprint."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection((host, port), 10) as raw, ctx.wrap_socket(raw, server_hostname=host) as s:
        return s.getpeercert(binary_form=True)


def _context(c) -> ssl.SSLContext:
    if not c.cert_sha256:
        return ssl.create_default_context()
    u = urlsplit(c.url)
    der = _presented(u.hostname, u.port or 443)
    if not hmac.compare_digest(hashlib.sha256(der).hexdigest(), c.cert_sha256):
        raise RouterError("The router's certificate is not the one in Settings. Someone may be intercepting the connection; the password was not sent.")
    # From here on exactly this certificate is trusted, so the connection that carries the password is checked too.
    ctx = ssl.create_default_context(cadata=ssl.DER_cert_to_PEM_cert(der))
    ctx.check_hostname = False
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


class Client:
    def __init__(self, c, base="/rest", auth=(), headers=None):
        try:
            self.http = httpx.Client(base_url=c.url + base, auth=(c.username, c.password) if auth == () else auth, headers=headers, verify=_context(c), timeout=15, trust_env=False)
        except OSError as e:
            raise RouterError(f"The router did not answer: {e}")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.close()

    def call(self, method: str, path: str, body: dict | None = None):
        try:
            r = self.http.request(method, path, json=body)
        except httpx.ConnectError as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                raise RouterError("The router's certificate is not trusted. Press Test to see its fingerprint, check it on the router, then save it here.")
            raise RouterError(f"The router did not answer: {e}")
        except httpx.HTTPError as e:
            raise RouterError(f"The router did not answer: {type(e).__name__}")
        if r.status_code == 401:
            raise RouterError("The router refused the username, password or key")
        if r.status_code >= 400:
            try:
                d = r.json()
                text = d.get("detail") or d.get("message") or d.get("errors") or ""
            except (ValueError, AttributeError):
                text = ""
            raise RouterError(f"The router answered {r.status_code}: {text}"[:250])
        try:
            return r.json() if r.content else None
        except ValueError:  # a sign-in page, for example
            raise RouterError("Something answers at this address, but not the interface CrossLab needs. Check the address and the kind of router.")

    def info(self) -> str:
        d = self.call("GET", "/system/resource")
        return f"{d.get('board-name', 'MikroTik')}, RouterOS {d.get('version', '?')}"


def can(db: Session) -> tuple[str, ...]:
    c = settings.get(db, "router")
    return CAN[c.kind] if c.enabled and c.url else ()


def open_router(c):
    from .vendors import KINDS
    try:
        return KINDS.get(c.kind, Client)(c)
    except (KeyError, TypeError, AttributeError) as e:
        raise RouterError(f"The answer was not understood ({type(e).__name__}). Check the address and the kind of router.")


def connect(db: Session):
    c = settings.get(db, "router")
    return open_router(c) if c.enabled and c.url else None


def test(db: Session) -> str:
    c = settings.get(db, "router")
    if not c.url:
        raise RouterError("Enter the router's address first")
    try:
        with open_router(c) as r:
            info, n = r.info(), len(_neighbours(r))
            return f"{info} · {n} devices"
    except RouterError as e:
        if "not trusted" not in str(e):
            raise
    u = urlsplit(c.url)
    try:
        fp = hashlib.sha256(_presented(u.hostname, u.port or 443)).hexdigest()
    except OSError as e:
        raise RouterError(f"The router did not answer: {e}")
    raise RouterError(f"The router's certificate is self-signed. Compare this SHA-256 with System > Certificates on the router, then save it above: {fp}")


def neighbours(db: Session) -> list[dict]:
    """[{mac, ip, hostname}] from the router's ARP table and DHCP leases."""
    r = connect(db)
    if not r:
        return []
    with r:
        return _neighbours(r)


def _neighbours(r) -> list[dict]:
    if not isinstance(r, Client) or type(r) is not Client:
        try:
            return [{**n, "hostname": n["hostname"][:255]} for n in r.neighbours()]
        except (KeyError, TypeError, AttributeError) as e:
            raise RouterError(f"The answer was not understood ({type(e).__name__})")
    else:
        out = {}
        for a in r.call("GET", "/ip/arp"):
            if a.get("mac-address") and a.get("complete", "true") == "true" and a.get("status") not in ("failed", "incomplete"):
                out[a["mac-address"]] = {"mac": a["mac-address"], "ip": a.get("address", ""), "hostname": ""}
        for lease in r.call("GET", "/ip/dhcp-server/lease"):
            mac = lease.get("active-mac-address") or lease.get("mac-address")
            if mac in out and lease.get("host-name"):
                out[mac]["hostname"] = lease["host-name"][:255]
        return list(out.values())


def router_domains(rules: list[AccessRule], at: datetime) -> set[str]:
    """Websites blocked for everyone right now. The router's DNS answers all departments alike, so a website that
    any department may use at this moment is left to the agents."""
    from .policy import matches, ordered, rule_active
    active = [r for r in rules if r.enabled and r.kind == "domain" and rule_active(r, at)]
    out = set()
    for r in ordered([r for r in active if r.department_id is None]):
        name = r.pattern.lower().strip().removeprefix("*.")
        if r.action != "block" or "*" in name or "." not in name:
            continue
        first = next(x for x in ordered([x for x in active if x.department_id is None]) if matches("domain", x.pattern, name))
        if first.action == "block" and not any(x.action == "allow" and x.department_id and (matches("domain", x.pattern, name) or matches("domain", name, x.pattern.removeprefix("*."))) for x in active):
            out.add(name)
    return out


def desired(db: Session) -> dict[str, dict[str, dict]]:
    """{path: {comment: fields}}"""
    want: dict[str, dict[str, dict]] = {RAW: {}, QUEUE: {}, DNS: {}}
    agents = {d.mac.upper(): d for d in db.scalars(select(Device).where(Device.revoked.is_(False))) if d.mac}
    for h in db.scalars(select(NetworkHost)):
        if h.blocked:
            want[RAW][f"{TAG}:block:{h.mac}"] = {"chain": "prerouting", "action": "drop", "src-mac-address": h.mac}
        d = agents.get(h.mac)
        dept = d.department if d else None
        down, up = h.limit_down or (dept.limit_down if dept else 0), h.limit_up or (dept.limit_up if dept else 0)
        if (down or up) and h.ip:
            # Seen from the machine: upload first, then download. 0 is unlimited.
            want[QUEUE][f"{TAG}:limit:{h.mac}"] = {"name": f"{TAG}-{h.mac.replace(':', '')}", "target": f"{h.ip}/32", "max-limit": f"{up * 1000}/{down * 1000}"}
    if settings.get(db, "router").dns_filter:
        tz = ZoneInfo(settings.get(db, "general").timezone)
        for name in router_domains(list(db.scalars(select(AccessRule))), datetime.now(tz)):
            want[DNS][f"{TAG}:dns:{name}"] = {"name": name, "type": "NXDOMAIN", "match-subdomain": "yes"}
    return want


def _same(have: dict, want: dict) -> bool:
    # RouterOS reports yes/no as true/false.
    norm = lambda v: {"yes": "true", "no": "false"}.get(str(v), str(v)).lower()
    return all(norm(have.get(k, "")) == norm(v) for k, v in want.items())


def sync(db: Session) -> dict | None:
    """Makes the router match the database. None: no router is connected."""
    with _lock:
        if settings.get(db, "router").kind != "mikrotik":
            return _sync_blocks(db)
        want = desired(db)
        ips = {h.mac: h.ip for h in db.scalars(select(NetworkHost).where(NetworkHost.blocked.is_(True)))}
        out = {"at": now().isoformat() + "Z", "error": None, "blocked": len(want[RAW]), "limited": len(want[QUEUE]), "websites": len(want[DNS])}
        try:
            r = connect(db)
            db.rollback()
            if not r:
                return None
            with r:
                for path, items in want.items():
                    seen = set()
                    for row in r.call("GET", path):
                        comment = row.get("comment", "")
                        if not comment.startswith(TAG + ":"):
                            continue
                        if comment not in items or comment in seen:
                            r.call("DELETE", f"{path}/{row['.id']}")
                            continue
                        seen.add(comment)
                        if not _same(row, items[comment]):
                            r.call("PATCH", f"{path}/{row['.id']}", items[comment])
                    for comment in items.keys() - seen:
                        r.call("PUT", path, {**items[comment], "comment": comment})
                        if path == RAW:
                            _drop_connections(r, ips.get(comment.split(":block:")[1], ""))
        except RouterError as e:
            out["error"] = str(e)
        return out


def _sync_blocks(db: Session, wanted: set[str] | None = None) -> dict | None:
    """The other makers' lists of blocked devices have no room for a comment, so CrossLab remembers which ones are its own.
    Everything is sent again once an hour, in case someone changed it there."""
    c = settings.get(db, "router")
    if not c.enabled or not c.url:
        return None
    out = {"at": now().isoformat() + "Z", "error": None, "blocked": 0, "limited": 0, "websites": 0}
    if "block" not in CAN[c.kind]:
        return out
    want = {h.mac for h in db.scalars(select(NetworkHost).where(NetworkHost.blocked.is_(True))) if ":" in h.mac} if wanted is None else wanted
    row, key = db.get(Setting, "router_blocks"), f"{c.kind} {c.url} {c.site}"
    known = row.value if row and row.value.get("router") == key else {"macs": [], "at": ""}
    have, again = set(known["macs"]), known["at"] < (now() - timedelta(hours=1)).isoformat()
    todo = [(m, False) for m in sorted(have - want)] + [(m, True) for m in sorted(want if again else want - have)]
    out["blocked"] = len(want)
    if not todo:
        return out
    db.rollback()  # no open transaction while the router answers
    try:
        with open_router(c) as r:
            for mac, on in todo:
                r.block(mac, on)
                (have.add if on else have.discard)(mac)
        at = now().isoformat()
    except RouterError as e:
        out["error"], at = str(e), known["at"]
    value = {"router": key, "macs": sorted(have), "at": at}
    row = db.get(Setting, "router_blocks")
    if row:
        row.value = value
    else:
        db.add(Setting(key="router_blocks", value=value))
    return out


def _drop_connections(r: Client, ip: str) -> None:
    """Open connections may be on the router's fast path, which skips the firewall; end them."""
    if not ip:
        return
    for c in r.call("GET", CONNECTIONS):
        if c.get("src-address", "").rsplit(":", 1)[0] == ip:
            try:
                r.call("DELETE", f"{CONNECTIONS}/{c['.id']}")
            except RouterError:
                pass  # it ended by itself in the meantime


def clear(db: Session) -> None:
    """Before the router is disconnected in Settings: take back everything CrossLab put there."""
    if settings.get(db, "router").kind != "mikrotik":
        with _lock:
            out = _sync_blocks(db, set())
        if out and out["error"]:
            raise RouterError(out["error"])
        return
    r = connect(db)
    if not r:
        return
    with _lock, r:
        for path in (RAW, QUEUE, DNS):
            for row in r.call("GET", path):
                if row.get("comment", "").startswith(TAG + ":"):
                    r.call("DELETE", f"{path}/{row['.id']}")


def run_sync(db: Session) -> dict | None:
    """sync() plus remembering the outcome and one alert while the router cannot be reached."""
    from .alerts import clear_global, raise_alert
    from .hub import hub
    out = sync(db)
    if out is None:
        return None
    row = db.get(Setting, "router_status")
    before = row.value.get("error") if row else None
    if row:
        row.value = out
    else:
        db.add(Setting(key="router_status", value=out))
    if out["error"] and out["error"] != before:
        raise_alert(db, "router_error", "warning", "The router could not be updated", out["error"])
    elif not out["error"]:
        clear_global(db, "router_error")
    db.commit()
    hub.publish("hosts")
    return out


def sync_soon() -> None:
    _wake.set()


def loop(stop: threading.Event) -> None:
    """Right after a change, and every minute for rules with hours."""
    while not stop.is_set():
        _wake.wait(60)
        _wake.clear()
        if stop.is_set():
            return
        try:
            with SessionLocal() as db:
                run_sync(db)
        except Exception:
            log.exception("router sync failed")
