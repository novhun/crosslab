"""One command set for Telegram, Slack and Discord. Only listed user ids may use it; everything is audited."""
import logging
import time

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import Alert, ComputerUser, Device, NetworkHost, Ticket, TimeRequest
from . import audit, discovery, seats, settings
from .commands import find_devices, is_online, queue, set_isolated, wake_device

log = logging.getLogger("crosslab.bot")
HELP = """CrossLab commands
/status  summary
/devices  list of machines
/device <ip|name>  one machine
/alerts  open alerts
/hosts  everything on the network now
/scan  look for new devices
/block <ip|mac|name>  cut it off the network
/unblock <ip|mac|name>  reconnect it
/lock <ip|name>  lock the screen
/restart <ip|name>  restart (5 minute warning)
/message <ip|name> <text>  show a message
/shutdown <ip|name>  shut down (5 minute warning)
/wake <ip|name>  Wake-on-LAN
/requests  who asks for more time
/approve <number> [minutes]  give it
/deny <number>  refuse it"""


def _line(d: Device) -> str:
    return f"{'🟢' if is_online(d) else '⚪'} {d.name} {d.ip}{' ⛔ isolated' if d.isolated else ''}"


def handle(db: Session, text: str, actor: str) -> str:
    word, _, arg = text.strip().partition(" ")
    cmd, arg = word.lstrip("/").split("@")[0].lower(), arg.strip()
    active = select(Device).where(Device.revoked.is_(False)).order_by(Device.hostname)
    if cmd == "status":
        ds = list(db.scalars(active))
        alerts = db.scalar(select(func.count(Alert.id)).where(Alert.status == "open"))
        tickets = db.scalar(select(func.count(Ticket.id)).where(Ticket.status != "closed"))
        return (f"Machines: {len(ds)}, online {sum(map(is_online, ds))}, isolated {sum(d.isolated for d in ds)}\n"
                f"Open alerts: {alerts}\nOpen tickets: {tickets}")
    if cmd == "devices":
        return "\n".join(map(_line, db.scalars(active.limit(50)))) or "No machines yet."
    if cmd == "alerts":
        rows = db.scalars(select(Alert).where(Alert.status == "open").order_by(Alert.id.desc()).limit(10))
        return "\n".join(f"{a.severity.upper()}: {a.title}" for a in rows) or "No open alerts."
    if cmd == "scan":
        audit.log(db, actor, "bot.scan")
        db.commit()
        try:
            r = discovery.scan(db)
        except RuntimeError as e:
            return str(e)
        return f"{r['found']} devices on {', '.join(r['networks'])}, {r['new']} new. Send /hosts for the list."
    if cmd == "hosts":
        rows = list(db.scalars(select(NetworkHost).where(NetworkHost.online.is_(True)).order_by(NetworkHost.trusted, NetworkHost.ip).limit(60)))
        return "\n".join(f"{'⛔' if h.blocked else '✅' if h.trusted else '❓'} {h.ip} {h.label or h.hostname or h.vendor}" for h in rows) or "Nothing found yet. Send /scan first."
    if cmd == "requests":
        rows = db.scalars(select(TimeRequest).where(TimeRequest.status == "pending").order_by(TimeRequest.id))
        return "\n".join(f"{r.id}: {db.get(ComputerUser, r.user_id).username}, {r.minutes} min. {r.reason}" for r in rows) or "Nobody is waiting."
    if cmd in ("approve", "deny"):
        number, _, minutes = arg.partition(" ")
        r = db.get(TimeRequest, int(number)) if number.isdigit() else None
        if not r or minutes.strip() and not (minutes.strip().isdigit() and 1 <= int(minutes) <= 720):
            return f"Usage: /{cmd} <number>{' [minutes, 1 to 720]' if cmd == 'approve' else ''}. Send /requests for the list."
        try:
            seats.decide(db, r, actor, 0 if cmd == "deny" else int(minutes or r.minutes))
        except ValueError as e:
            return str(e)
        audit.log(db, actor, f"bot.{cmd}", f"#{r.id}", {"command": text[:200]})
        db.commit()
        return f"✅ {r.granted} minutes given." if r.granted else "Refused."
    if cmd not in ("device", "block", "unblock", "shutdown", "restart", "lock", "message", "wake"):
        return HELP
    if not arg:
        return f"Usage: /{cmd} <ip or name>"
    note = ""
    if cmd == "message":
        arg, _, note = arg.partition(" ")
        if not note.strip():
            return "Usage: /message <ip or name> <text>"
    found = find_devices(db, arg)
    if not found and cmd in ("block", "unblock") and len(hosts := discovery.find(db, arg)) == 1:
        # No agent there: the router does it.
        h = hosts[0]
        try:
            discovery.set_blocked(db, h, cmd == "block", f"Bot command by {actor}")
        except ValueError as e:
            return str(e)
        audit.log(db, actor, f"bot.{cmd}", f"{h.name} {h.mac}", {"command": text[:200]})
        db.commit()
        return f"⛔ {h.name} is being blocked on the router." if cmd == "block" else f"✅ {h.name} is being unblocked on the router."
    if len(found) != 1:
        return f"No machine matches {arg}." if not found else f"{len(found)} machines match {arg}; use the IP address."
    d = found[0]
    if d.kind != "agent" and cmd not in ("device", "message"):
        return f"{d.name} is a phone without the agent. Only /message works; /block needs its MAC address and the router."
    if cmd == "device":
        m = d.metrics or {}
        disk = max((x["percent"] for x in m.get("disks") or []), default=0)
        return f"{_line(d)}\n{d.os} {d.os_version}\nCPU {m.get('cpu', 0):.0f}%  RAM {m.get('mem', 0):.0f}%  Disk {disk:.0f}%"
    if cmd == "block":
        set_isolated(db, d, True, f"Bot command by {actor}")
        reply = f"⛔ {d.name} is being cut off the network."
    elif cmd == "unblock":
        set_isolated(db, d, False, "")
        reply = f"✅ {d.name} is being reconnected."
    elif cmd == "shutdown":
        queue(db, d, "shutdown", {"delay": 300}, actor)
        reply = f"{d.name} shuts down in 5 minutes."
    elif cmd == "restart":
        queue(db, d, "restart", {"delay": 300}, actor)
        reply = f"{d.name} restarts in 5 minutes."
    elif cmd == "lock":
        queue(db, d, "lock", {}, actor)
        reply = f"🔒 {d.name} is being locked."
    elif cmd == "message":
        queue(db, d, "message", {"text": note.strip()[:500]}, actor)
        reply = f"Message sent to {d.name}."
    else:
        try:
            wake_device(db, d, actor)
            reply = f"Wake-on-LAN packet sent to {d.name}."
        except ValueError as e:
            return str(e)
    if not is_online(d) and cmd != "wake":
        reply += " It is offline now, so this applies when it reconnects." if cmd in ("block", "unblock") else " It is offline now."
    audit.log(db, actor, f"bot.{cmd}", d.name, {"command": text[:200]})
    db.commit()
    return reply


def run_command(channel: str, user_id: str, user_name: str, text: str) -> str:
    with SessionLocal() as db:
        if user_id not in settings.ids(settings.get(db, channel).allowed_user_ids):
            audit.log(db, f"{channel}:{user_id}", "bot.denied", "", {"name": user_name[:80], "command": text[:200]})
            db.commit()
            return f"You are not allowed to use this bot. Your user id is {user_id}."
        return handle(db, text, f"{channel}:{user_name or user_id}")


def telegram_loop(stop) -> None:
    """Long polling, so the server needs no public address."""
    offset, seen_token = None, None
    while not stop.is_set():
        with SessionLocal() as db:
            c = settings.get(db, "telegram")
        if not (c.enabled and c.token):
            stop.wait(5)
            continue
        if c.token != seen_token:
            offset, seen_token = None, c.token
        api = f"https://api.telegram.org/bot{c.token}"
        try:
            r = httpx.get(f"{api}/getUpdates", params={"timeout": 20, **({"offset": offset} if offset else {})}, timeout=30).json()
            if not r.get("ok"):
                log.warning("Telegram: %s", r.get("description"))
                stop.wait(30)
                continue
            for u in r["result"]:
                offset = u["update_id"] + 1
                m = u.get("message") or {}
                # Commands typed while the server was down are stale; do not cut a machine off an hour late.
                if not (m.get("text") or "").startswith("/") or time.time() - m.get("date", 0) > 300:
                    continue
                sender = m.get("from") or {}
                reply = run_command("telegram", str(sender.get("id")), sender.get("username") or sender.get("first_name") or "", m["text"])
                httpx.post(f"{api}/sendMessage", json={"chat_id": m["chat"]["id"], "text": reply}, timeout=15)
        except Exception as e:  # never log the exception text: it contains the token
            log.warning("Telegram polling failed: %s", type(e).__name__)
            stop.wait(10)
