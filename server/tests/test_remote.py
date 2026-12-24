"""Remote sessions with both servers really running, and the agent's own code at the other end."""
import asyncio
import json
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from sqlalchemy import select
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from app.main import agent_app, app
from app.models import AuditLog, Device, RemoteSession
from .test_server import login_as

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live():
    """Both apps on one event loop, as app.cli runs them."""
    a, b = port(), port()
    servers = [uvicorn.Server(uvicorn.Config(x, host="127.0.0.1", port=p, log_level="warning", lifespan="off")) for x, p in ((app, a), (agent_app, b))]

    async def main():
        await asyncio.gather(*(s.serve() for s in servers))
    t = threading.Thread(target=lambda: asyncio.run(main()), daemon=True)
    t.start()
    while not all(s.started for s in servers):
        time.sleep(0.05)
    yield SimpleNamespace(admin=a, agent=b)
    for s in servers:
        s.should_exit = True
    t.join(5)


@pytest.fixture
def pc(enroll):
    c = enroll("PC-1")
    c.post("/agent/v1/heartbeat", json={"enforcing": True})
    return c


def dashboard(live, client, id, origin=None):
    host = f"127.0.0.1:{live.admin}"
    return connect(f"ws://{host}/api/remote/{id}", additional_headers={"Cookie": "; ".join(f"{c.name}={c.value}" for c in client.cookies.jar), "Origin": origin or f"http://{host}"}, max_size=None)


def machine(live, pc, **local):
    """The real agent code, without the rest of the agent."""
    said = []
    headers = {k: pc.headers[k] for k in ("x-device-id", "authorization")}
    return SimpleNamespace(enforce=True, said=said, tell_user=lambda key, **v: said.append(key), local=SimpleNamespace(**{"has_session": True, "screen": None, "outbox": [], **local}),
                           client=SimpleNamespace(websocket=lambda path: connect(f"ws://127.0.0.1:{live.agent}/agent/v1{path}", additional_headers=headers)))


def start(admin, pc, kind="terminal"):
    r = admin.post(f"/api/devices/{pc.id}/remote", json={"kind": kind, "reason": "printer"})
    assert r.status_code == 200, r.text
    (c,) = pc.get("/agent/v1/commands").json()
    assert c["type"] == "remote" and c["payload"]["session"] == r.json()["id"]
    return r.json()["id"], c["payload"]


def until(ws, want, seconds=10):
    got, end = b"", time.time() + seconds
    while time.time() < end:
        m = ws.recv(timeout=seconds)
        if isinstance(m, bytes):
            got += m
            if isinstance(want, bytes) and want in got:
                return got
        elif not isinstance(want, bytes) and json.loads(m)["t"] == want:
            return json.loads(m)
    raise AssertionError(f"{want} never came; got {got[-300:]}")


def ended(db, id):
    for _ in range(50):
        db.expire_all()
        r = db.get(RemoteSession, id)
        if r.ended_at:
            return r
        time.sleep(0.1)
    raise AssertionError("the session was not closed")


@pytest.mark.skipif(sys.platform == "win32", reason="needs a Unix shell")
def test_terminal_from_dashboard_to_shell_and_back(live, admin, pc, db):
    from crosslab_agent import remote
    id, payload = start(admin, pc)
    m = machine(live, pc)
    with dashboard(live, admin, id) as ws:
        assert until(ws, "waiting")
        t = threading.Thread(target=remote.run, args=(m, payload), daemon=True)
        t.start()
        until(ws, "connected")
        ws.send(json.dumps({"t": "size", "r": 33, "c": 101}))
        ws.send(json.dumps({"t": "in", "d": "stty size; echo ខ្មែរ-$((40+2))\r"}))
        out = until(ws, "ខ្មែរ-42".encode())
        assert b"33 101" in out
        # One person at a time.
        assert admin.post(f"/api/devices/{pc.id}/remote", json={"kind": "terminal", "reason": "again"}).status_code == 409
        ws.send(json.dumps({"t": "in", "d": "exit\r"}))
        assert until(ws, "end")
    t.join(10)
    assert not t.is_alive() and m.said == ["remote_terminal"]
    r = ended(db, id)
    assert r.has_transcript and "ខ្មែរ-42" in admin.get(f"/api/remote-sessions/{id}/transcript").text
    from app.config import config
    assert "ខ្មែរ-42".encode() not in config.path("remote", f"{id}.bin").read_bytes()
    actions = [a.action for a in db.scalars(select(AuditLog))]
    assert "remote.terminal.start" in actions and "remote.terminal.end" in actions and "remote.transcript.view" in actions
    with pytest.raises(InvalidStatus):  # a session cannot be opened again
        dashboard(live, admin, id)


def test_leaving_the_dashboard_ends_the_shell(live, admin, pc, db):
    from crosslab_agent import remote
    id, payload = start(admin, pc)
    t = threading.Thread(target=remote.run, args=(machine(live, pc), payload), daemon=True)
    with dashboard(live, admin, id) as ws:
        until(ws, "waiting")
        t.start()
        until(ws, "connected")
        ws.send(json.dumps({"t": "in", "d": "sleep 60\r"}))
        until(ws, b"sleep")
    t.join(10)
    assert not t.is_alive() and "dashboard" in ended(db, id).end_reason


def test_screen_with_pictures_and_control(live, admin, pc, db):
    from crosslab_agent import remote
    id, payload = start(admin, pc, "screen")
    m = machine(live, pc)
    with dashboard(live, admin, id) as ws:
        until(ws, "waiting")
        threading.Thread(target=remote.run, args=(m, payload), daemon=True).start()
        until(ws, "connected")
        while not m.local.outbox:
            time.sleep(0.02)
        assert m.local.outbox[0]["ask"] is True and m.local.outbox[0]["by"] == "boss"
        got = []  # both rounds: what came in while the first was still waiting belongs to it
        tray = lambda d: got.append(m.local.screen.step(d)) or got[-1]
        first = threading.Thread(target=tray, args=({"state": "accepted", "monitors": 2, "image": "/9j/AAAA"},))
        first.start()
        s = until(ws, "state")
        assert s["state"] == "accepted" and s["control"] and s["monitors"] == 2
        assert ws.recv(timeout=5).startswith(b"\xff\xd8\xff")
        for e in ({"t": "drawn"}, {"t": "mouse", "a": "move", "x": 0.1, "y": 0.1}, {"t": "mouse", "a": "move", "x": 0.5, "y": 0.5}, {"t": "key", "k": "a", "down": True}, {"t": "monitor", "n": 1}):
            ws.send(json.dumps(e))
        first.join(5)
        time.sleep(0.5)
        r = tray({"image": None})
        events = [e for g in got for e in g["input"]]
        assert r["go"] and r["monitor"] == 1 and events[-1]["t"] == "key" and events[-2]["x"] == 0.5
    time.sleep(0.5)
    assert m.local.screen is None
    assert not ended(db, id).has_transcript


def test_the_machine_may_be_faster_than_the_browser(live, admin, pc, db):
    from crosslab_agent import remote
    id, payload = start(admin, pc)
    threading.Thread(target=remote.run, args=(machine(live, pc), payload), daemon=True).start()
    time.sleep(1.5)
    with dashboard(live, admin, id) as ws:
        until(ws, "connected")
        ws.send(json.dumps({"t": "in", "d": "echo it-$((3*3))\r"}))
        until(ws, b"it-9")
    ended(db, id)


def test_refusal_reaches_the_dashboard(live, admin, pc, db):
    from crosslab_agent import remote
    id, payload = start(admin, pc, "screen")
    m = machine(live, pc)
    with dashboard(live, admin, id) as ws:
        until(ws, "waiting")
        threading.Thread(target=remote.run, args=(m, payload), daemon=True).start()
        until(ws, "connected")
        while not m.local.screen:
            time.sleep(0.02)
        assert m.local.screen.step({"state": "denied"})["go"] is False
        assert until(ws, "state")["state"] == "denied" and until(ws, "end")
    ended(db, id)


def test_who_may_start_and_join(live, admin, enroll, pc, db):
    o, v = login_as(admin, "operator"), login_as(admin, "viewer")
    go = lambda c, kind, d=pc: c.post(f"/api/devices/{d.id}/remote", json={"kind": kind, "reason": "test"}).status_code
    assert go(v, "screen") == 403 and go(o, "terminal") == 403
    assert go(enroll("PC-2"), "terminal", pc) in (401, 403, 404) and go(admin, "terminal", enroll("PC-3")) == 409  # observe only
    id = o.post(f"/api/devices/{pc.id}/remote", json={"kind": "screen", "reason": "test"}).json()["id"]
    for client, origin in ((admin, None), (v, None), (o, "http://127.0.0.1:9999"), (o, "https://evil.example")):
        with pytest.raises(InvalidStatus):
            dashboard(live, client, id, origin)
    other = enroll("PC-4")
    with pytest.raises(InvalidStatus):
        connect(f"ws://127.0.0.1:{live.agent}/agent/v1/remote/{id}", additional_headers={k: other.headers[k] for k in ("x-device-id", "authorization")})
    assert o.get("/api/remote-sessions").status_code == 403
    admin.put("/api/settings/remote", json={"screen": False})
    assert go(o, "screen") == 409
    admin.put("/api/settings/remote", json={"screen": True, "require_2fa": True})
    assert go(o, "screen") == 403
    db.get(Device, pc.id).last_seen = None
    db.commit()
    admin.put("/api/settings/remote", json={"require_2fa": False})
    assert go(admin, "terminal") == 409  # offline
