"""Remote terminal and remote screen. The dashboard and the agent each open a WebSocket to this server, which
passes messages between them, so no machine ever opens a port. Both sides sign in as they always do."""
import asyncio
import logging
import time
from datetime import timedelta

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..config import config
from ..db import SessionLocal, now
from ..models import Device, RemoteSession
from ..security import _fernet, write_private
from . import audit

log = logging.getLogger("crosslab.remote")
WAIT_AGENT, IDLE, LONGEST = 100, 15 * 60, 4 * 3600
MAX_TRANSCRIPT = 1024 * 1024


class Bridge:
    def __init__(self, id: str, kind: str):
        self.id, self.kind = id, kind
        self.admin: WebSocket | None = None
        self.agent: WebSocket | None = None
        self.agent_here, self.over = asyncio.Event(), asyncio.Event()
        self.used = time.monotonic()
        self.transcript = bytearray()
        self.reason = ""

    def end(self, reason: str) -> None:
        if not self.over.is_set():
            self.reason = reason
            self.over.set()

    async def pump(self, source: WebSocket, from_agent: bool) -> None:
        """Until one side leaves. What the terminal printed is kept: it contains what was typed, except passwords."""
        left = "The machine closed the session" if from_agent else "Closed on the dashboard"
        try:
            while True:
                m = await source.receive()
                if m["type"] == "websocket.disconnect":
                    break
                data, text = m.get("bytes"), m.get("text")
                if not from_agent:
                    # The browser confirms every picture; only a person keeps a session open.
                    if text and '"drawn"' not in text[:20]:
                        self.used = time.monotonic()
                elif data and self.kind == "terminal":
                    self.transcript += data
                    del self.transcript[:-MAX_TRANSCRIPT]
                target = self.admin if from_agent else self.agent
                if target:
                    try:
                        await (target.send_bytes(data) if data is not None else target.send_text(text or ""))
                    except (WebSocketDisconnect, RuntimeError):
                        left = "Closed on the dashboard" if from_agent else "The machine closed the session"
                        break
        except (WebSocketDisconnect, RuntimeError):
            pass
        self.end(left)


bridges: dict[str, Bridge] = {}


def _finish(id: str, reason: str, transcript: bytes) -> None:
    with SessionLocal() as db:
        r = db.get(RemoteSession, id)
        if not r or r.ended_at:
            return
        r.ended_at, r.end_reason = now(), reason[:255]
        if transcript:
            write_private(config.path("remote", f"{id}.bin"), _fernet.encrypt(transcript))
            r.has_transcript = True
        d = db.get(Device, r.device_id)
        audit.log(db, r.started_by, f"remote.{r.kind}.end", d.name if d else "", {"session": id, "reason": reason, "seconds": int((r.ended_at - r.created_at).total_seconds())})
        db.commit()


async def _say(ws: WebSocket | None, message: dict) -> None:
    try:
        if ws:
            await ws.send_json(message)
    except Exception:  # it has left already
        pass


async def _close(ws: WebSocket | None) -> None:
    try:
        if ws:
            await ws.close()
    except Exception:
        pass


async def admin_side(ws: WebSocket, id: str, kind: str, still_allowed) -> None:
    """Runs the whole session. still_allowed() is asked again every 15 seconds, so that signing out,
    a removed role or a disabled account ends it."""
    b = bridges[id] = Bridge(id, kind)
    b.admin = ws
    pump = asyncio.create_task(b.pump(ws, False))
    began = time.monotonic()
    try:
        await _say(ws, {"t": "waiting"})
        checked = began
        while not b.over.is_set():
            try:
                await asyncio.wait_for(b.over.wait(), 1)
            except asyncio.TimeoutError:
                pass
            t = time.monotonic()
            if not b.agent_here.is_set() and t - began > WAIT_AGENT:
                b.end("The machine did not answer")
            elif t - b.used > IDLE:
                b.end("Nothing was typed or clicked for 15 minutes")
            elif t - began > LONGEST:
                b.end("A session may last 4 hours")
            elif t - checked > 15:
                checked = t
                if not await run_in_threadpool(still_allowed):
                    b.end("The access was withdrawn")
    finally:
        b.end("Closed on the dashboard")
        bridges.pop(id, None)
        pump.cancel()
        await _say(ws, {"t": "end", "reason": b.reason})
        await _close(ws)
        await _close(b.agent)
        await run_in_threadpool(_finish, id, b.reason, bytes(b.transcript))


async def agent_side(ws: WebSocket, id: str) -> None:
    # The machine is often faster than the browser, which still has to load the page.
    for _ in range(WAIT_AGENT * 5):
        if id in bridges:
            break
        await asyncio.sleep(0.2)
    b = bridges.get(id)
    if not b or b.agent:
        return await _close(ws)
    b.agent = ws
    b.agent_here.set()
    await _say(b.admin, {"t": "connected"})
    pump = asyncio.create_task(b.pump(ws, True))
    await b.over.wait()
    pump.cancel()


def clean_up(db: Session, keep_days: int) -> None:
    """Sessions left open by a server that stopped, and old ones."""
    for r in db.scalars(select(RemoteSession).where(RemoteSession.ended_at.is_(None), RemoteSession.created_at < now() - timedelta(hours=5))):
        r.ended_at, r.end_reason = now(), "The server stopped"
    for r in db.scalars(select(RemoteSession).where(RemoteSession.created_at < now() - timedelta(days=keep_days))):
        config.path("remote", f"{r.id}.bin").unlink(missing_ok=True)
        db.delete(r)
