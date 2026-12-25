"""Discovery, router control, attacks, history, reports, roles and the newer bot commands."""
import base64
import hashlib
import io
import json
import ssl
import threading
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from openpyxl import load_workbook
from sqlalchemy import select

from app.db import now
from app.models import ActivityLog, AuditLog, Command, Device, FileTransfer, NetworkHost, Report, Screenshot, Setting
from app.services import bot, discovery, identify, notify, reports, router, scheduler, settings
from .test_server import JPEG, alerts, login_as

ROUTER_PW = "router-test-pw"
PHONE, LAPTOP = "3C:5A:B4:00:00:01", "AA:BB:CC:DD:EE:FF"


@pytest.fixture(autouse=True)
def quiet_network(monkeypatch):
    """No test may knock on the doors of the real network."""
    monkeypatch.setattr(identify, "ask", lambda ips: {})
    monkeypatch.setattr(identify, "services", lambda ips: {ip: [] for ip in ips})


# ---------- a stand-in for RouterOS ----------
@pytest.fixture(scope="module")
def routeros(tmp_path_factory):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "router")])
    crt = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
           .not_valid_before(datetime(2025, 1, 1)).not_valid_after(datetime(2040, 1, 1)).sign(key, hashes.SHA256()))
    pem = tmp_path_factory.mktemp("router") / "router.pem"
    pem.write_bytes(crt.public_bytes(serialization.Encoding.PEM) + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    state = SimpleNamespace(tables={}, log=[], n=0)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def answer(self, code, body=None):
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def handle_any(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
            if self.headers.get("Authorization") != "Basic " + base64.b64encode(f"api:{ROUTER_PW}".encode()).decode():
                return self.answer(401, {"error": 401, "message": "Unauthorized"})
            path = self.path.removeprefix("/rest")
            if path == "/system/resource":
                return self.answer(200, {"board-name": "hEX", "version": "7.16"})
            if self.command != "GET":
                state.log.append((self.command, path))
            table, _, id = path.partition("/*")
            rows = state.tables.setdefault(table, [])
            if self.command == "GET":
                return self.answer(200, rows)
            if self.command == "PUT":
                state.n += 1
                rows.append({".id": f"*{state.n:X}", **{k: str(v) for k, v in body.items()}})
                return self.answer(201, rows[-1])
            row = next((r for r in rows if r[".id"] == "*" + id), None)
            if not row:
                return self.answer(404, {"message": "no such item"})
            if self.command == "PATCH":
                row.update(body)
                return self.answer(200, row)
            rows.remove(row)
            self.answer(204)
        do_GET = do_PUT = do_PATCH = do_DELETE = handle_any

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state.url = f"https://127.0.0.1:{srv.server_port}"
    state.pin = hashlib.sha256(crt.public_bytes(serialization.Encoding.DER)).hexdigest()
    yield state
    srv.shutdown()


@pytest.fixture
def mikrotik(admin, routeros):
    routeros.tables.clear()
    routeros.log.clear()
    r = admin.put("/api/settings/router", json={"enabled": True, "url": routeros.url, "username": "api", "password": ROUTER_PW, "cert_sha256": routeros.pin})
    assert r.status_code == 200, r.text
    return routeros


def seen(db, *hosts, first=False):
    if first:
        discovery.record(db, {}, discovery.networks("192.168.1.0/24"))
    discovery.record(db, {m: {"ip": ip, "hostname": n} for m, ip, n in hosts}, discovery.networks("192.168.1.0/24"))
    db.commit()


# ---------- discovery ----------
def test_arp_formats():
    mac = "? (192.168.1.1) at 4c:5e:c:1:2:3 on en0 ifscope [ethernet]\n? (192.168.1.7) at (incomplete) on en0\n? (224.0.0.251) at 1:0:5e:0:0:fb on en0"
    win = "Interface: 192.168.1.5 --- 0x4\n  192.168.1.1           4c-5e-0c-01-02-03     dynamic\n  192.168.1.255         ff-ff-ff-ff-ff-ff     static"
    linux = "IP address HW type Flags HW address Mask Device\n192.168.1.1 0x1 0x2 4c:5e:0c:01:02:03 * eth0\n192.168.1.9 0x1 0x0 00:00:00:00:00:00 * eth0"
    for text in (mac, win, linux):
        assert discovery.parse_arp(text) == {"192.168.1.1": "4C:5E:0C:01:02:03"}
    assert "Routerboard" in discovery.vendor("4C:5E:0C:01:02:03")
    assert discovery.is_random("DA:A1:19:00:00:01") and not discovery.is_random("4C:5E:0C:01:02:03")


def test_only_new_unknown_devices_raise_an_alert(admin, enroll, db):
    enroll("PC-1")  # has MAC AA:BB:CC:DD:EE:FF
    seen(db, (PHONE, "192.168.1.20", "phone"))
    assert not alerts(db, "rogue_device")  # the first scan only learns what is there
    seen(db, (PHONE, "192.168.1.21", ""), (LAPTOP, "192.168.1.50", ""), ("10:DD:B1:00:00:02", "192.168.1.66", "stranger"))
    (a,) = alerts(db, "rogue_device")
    assert "stranger" in a.title
    rows = {h["mac"]: h for h in admin.get("/api/hosts").json()["hosts"]}
    assert rows[PHONE]["ip"] == "192.168.1.21" and rows[PHONE]["hostname"] == "phone"
    assert rows[LAPTOP]["trusted"] and rows[LAPTOP]["device"] == "PC-1"
    stranger = rows["10:DD:B1:00:00:02"]
    assert admin.put(f"/api/hosts/{stranger['id']}", json={"label": "Guest", "trusted": True}).status_code == 200
    assert not alerts(db, "rogue_device")
    seen(db)
    assert not any(h["online"] for h in admin.get("/api/hosts").json()["hosts"])


def test_scan(admin, db, monkeypatch):
    monkeypatch.setattr(discovery, "sweep", lambda nets: None)
    monkeypatch.setattr(discovery, "_hostname", lambda ip: "printer")
    admin.put("/api/settings/network", json={"subnets": "192.168.1.0/24"})
    monkeypatch.setattr(discovery, "arp_table", dict)
    monkeypatch.setattr(discovery, "probe", lambda nets: set())
    assert admin.post("/api/hosts/scan").status_code == 409  # nothing at all is a failure, not an empty network
    monkeypatch.setattr(discovery, "arp_table", lambda: {"192.168.1.9": PHONE, "10.9.9.9": LAPTOP})
    assert admin.post("/api/hosts/scan").json()["found"] == 1
    assert admin.get("/api/hosts").json()["hosts"][0]["hostname"] == "printer"


def test_scan_settings_are_limited_to_private_networks(admin):
    for bad in ("8.8.8.0/24", "10.0.0.0/8", "hello"):
        assert admin.put("/api/settings/network", json={"subnets": bad}).status_code == 422
    assert admin.put("/api/settings/network", json={"subnets": "192.168.1.0/24, 10.0.5.0/23"}).status_code == 200


# ---------- router ----------
def test_router_certificate_must_match(admin, db, routeros):
    base = {"enabled": True, "url": routeros.url, "username": "api", "password": ROUTER_PW}
    admin.put("/api/settings/router", json={**base, "cert_sha256": ""})
    r = admin.post("/api/settings/router/test")
    assert r.status_code == 502 and routeros.pin in r.json()["detail"]
    admin.put("/api/settings/router", json={**base, "cert_sha256": "0" * 64})
    assert "not the one" in admin.post("/api/settings/router/test").json()["detail"]
    admin.put("/api/settings/router", json={**base, "cert_sha256": routeros.pin})
    assert "hEX" in admin.post("/api/settings/router/test").json()["detail"]
    admin.put("/api/settings/router", json={**base, "password": "wrong", "cert_sha256": routeros.pin})
    assert "refused" in admin.post("/api/settings/router/test").json()["detail"]
    assert admin.put("/api/settings/router", json={"url": "http://192.168.88.1"}).status_code == 422
    assert ROUTER_PW not in admin.get("/api/settings").text


def test_block_limit_and_clean_up(admin, db, mikrotik):
    seen(db, (PHONE, "192.168.1.20", "phone"), first=True)
    mikrotik.tables["/ip/firewall/raw"] = [{".id": "*A0", "comment": "my own rule", "action": "accept"}]
    mikrotik.tables["/ip/firewall/connection"] = [{".id": "*C1", "src-address": "192.168.1.20:5000"}, {".id": "*C2", "src-address": "192.168.1.200:5000"}]
    id = admin.get("/api/hosts").json()["hosts"][0]["id"]
    assert admin.post(f"/api/hosts/{id}/block", json={"reason": "test"}).status_code == 200
    admin.put(f"/api/hosts/{id}", json={"trusted": True, "limit_down": 5000, "limit_up": 1000})
    assert router.run_sync(db)["error"] is None
    raw, queue = mikrotik.tables["/ip/firewall/raw"], mikrotik.tables["/queue/simple"]
    assert raw[1]["src-mac-address"] == PHONE and raw[1]["action"] == "drop"
    assert queue[0]["max-limit"] == "1000000/5000000" and queue[0]["target"] == "192.168.1.20/32"
    assert [c[".id"] for c in mikrotik.tables["/ip/firewall/connection"]] == ["*C2"]

    mikrotik.log.clear()
    router.run_sync(db)
    assert mikrotik.log == []  # nothing to change, nothing written

    seen(db, (PHONE, "192.168.1.33", ""))  # new address from DHCP
    raw.pop(1)  # someone removed the block by hand
    router.run_sync(db)
    assert queue[0]["target"] == "192.168.1.33/32" and len(raw) == 2

    assert admin.delete(f"/api/hosts/{id}").status_code == 409
    admin.post(f"/api/hosts/{id}/unblock")
    router.run_sync(db)
    assert [r["comment"] for r in raw] == ["my own rule"]

    assert admin.put("/api/settings/router", json={"enabled": False}).status_code == 200
    assert queue == [] and [r["comment"] for r in raw] == ["my own rule"]
    assert admin.post(f"/api/hosts/{id}/block", json={"reason": "test"}).status_code == 409


def test_server_and_router_cannot_be_blocked(admin, db, mikrotik, monkeypatch):
    monkeypatch.setattr(discovery, "lan_ip", lambda: "192.168.1.2")
    seen(db, (PHONE, "192.168.1.2", "server"), first=True)
    id = admin.get("/api/hosts").json()["hosts"][0]["id"]
    assert admin.post(f"/api/hosts/{id}/block", json={"reason": "oops"}).status_code == 409


def test_unknown_devices_can_be_blocked_automatically(admin, db, mikrotik):
    admin.put("/api/settings/network", json={"block_unknown": True})
    seen(db, (PHONE, "192.168.1.20", "phone"), first=True)
    router.run_sync(db)
    assert mikrotik.tables["/ip/firewall/raw"][0]["src-mac-address"] == PHONE
    assert alerts(db, "rogue_device")[0].severity == "critical"


def test_department_speed_limit(admin, enroll, db, mikrotik):
    dept = admin.post("/api/departments", json={"name": "Lab", "limit_down": 2000}).json()["id"]
    enroll("PC-1", department_id=dept)
    seen(db, (LAPTOP, "192.168.1.50", ""))
    router.run_sync(db)
    assert mikrotik.tables["/queue/simple"][0]["max-limit"] == "0/2000000"


def test_website_rules_reach_the_router_unless_a_department_may(admin, db, mikrotik):
    dept = admin.post("/api/departments", json={"name": "Marketing"}).json()["id"]
    for p in ("tiktok.com", "facebook.com"):
        admin.post("/api/access-rules", json={"kind": "domain", "pattern": p})
    allow = admin.post("/api/access-rules", json={"kind": "domain", "pattern": "facebook.com", "action": "allow", "department_id": dept}).json()["id"]
    names = lambda: sorted(r["name"] for r in mikrotik.tables["/ip/dns/static"])
    router.run_sync(db)
    assert names() == ["tiktok.com"]
    admin.delete(f"/api/access-rules/{allow}")
    router.run_sync(db)
    assert names() == ["facebook.com", "tiktok.com"]


def test_lunch_break_wins_whichever_rule_came_first(admin, enroll, db):
    pc = enroll("PC-1")
    admin.post("/api/access-rules", json={"kind": "domain", "pattern": "youtube.com"})
    admin.post("/api/access-rules", json={"kind": "domain", "pattern": "youtube.com", "action": "allow", "start_time": "12:00", "end_time": "13:00"})
    assert [r["action"] for r in pc.get("/agent/v1/policy").json()["rules"]] == ["allow", "block"]
    from app.models import AccessRule
    rules = list(db.scalars(select(AccessRule)))
    assert router.router_domains(rules, datetime(2026, 1, 5, 12, 30)) == set()
    assert router.router_domains(rules, datetime(2026, 1, 5, 14, 0)) == {"youtube.com"}


def test_an_unreachable_router_is_reported_once(admin, db, mikrotik):
    admin.put("/api/settings/router", json={"password": "wrong"})
    router.run_sync(db)
    router.run_sync(db)
    (a,) = alerts(db, "router_error")
    assert a.count == 1
    admin.put("/api/settings/router", json={"password": ROUTER_PW})
    router.run_sync(db)
    assert not alerts(db, "router_error")


# ---------- agents ----------
def test_attack_alert_and_optional_isolation(admin, enroll, db):
    pc = enroll("PC-1")
    send = lambda: pc.post("/agent/v1/events", json={"events": [{"kind": "attack", "attack": "port_scan", "detail": "300 ports on 10.0.0.1"}]})
    assert send().status_code == 200
    assert "Port scan" in alerts(db, "network_attack")[0].title and not db.get(Device, pc.id).isolated
    admin.put("/api/settings/dlp", json={"isolate_on_attack": True})
    admin.post("/api/alerts/status", json={"ids": [alerts(db, "network_attack")[0].id], "status": "resolved"})
    send()
    db.expire_all()
    assert db.get(Device, pc.id).isolated


WINDOW = {"kind": "window", "at": "2026-01-05T03:00:00", "seconds": 60, "app": "chrome.exe", "domain": "github.com", "title": "Secret title", "url": "https://github.com/a"}


def test_history_stores_only_what_is_switched_on(admin, enroll, db):
    pc = enroll("PC-1")
    send = lambda: pc.post("/agent/v1/events", json={"events": [WINDOW]})
    rows = lambda: [(r.title, r.url) for r in db.scalars(select(ActivityLog).order_by(ActivityLog.id))]
    p = pc.get("/agent/v1/policy").json()
    assert not (p["history"] or p["window_titles"] or p["full_urls"] or p["screenshot"] or p["clipboard"])
    send()
    assert rows() == []
    admin.put("/api/settings/monitoring", json={"history": True})
    send()
    admin.put("/api/settings/monitoring", json={"window_titles": True, "full_urls": True})
    send()
    db.expire_all()
    assert rows() == [("", ""), ("Secret title", "https://github.com/a")]
    got = admin.get(f"/api/history?device_id={pc.id}&day=2026-01-05").json()
    assert len(got) == 2 and got[0]["app"] == "chrome.exe"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "history.view")).target == "PC-1"


def test_clipboard_event_is_logged_without_the_text(enroll, db):
    pc = enroll("PC-1")
    pc.post("/agent/v1/events", json={"events": [{"kind": "clipboard", "what": "Card number", "app": "EXCEL.EXE", "size": 19}]})
    assert db.scalar(select(FileTransfer)).channel == "clipboard" and alerts(db, "clipboard")


def test_scheduled_screenshots_follow_the_setting(admin, enroll, db):
    dept = admin.post("/api/departments", json={"name": "Lab"}).json()["id"]
    pc, other = enroll("PC-1", department_id=dept), enroll("PC-2")
    shot = lambda c: c.post("/agent/v1/screenshots", json={"command_id": "scheduled", "image": JPEG}).status_code
    assert shot(pc) == 404
    assert admin.put("/api/settings/monitoring", json={"screenshot_minutes": 2}).status_code == 422
    admin.put("/api/settings/monitoring", json={"screenshot_minutes": 30, "screenshot_department_id": dept})
    assert pc.get("/agent/v1/policy").json()["screenshot"]["minutes"] == 30 and other.get("/agent/v1/policy").json()["screenshot"] is None
    assert shot(pc) == 200 and shot(pc) == 404 and shot(other) == 404
    assert db.scalar(select(Screenshot)).requested_by == "schedule"


def test_sleep_job(admin, enroll):
    pc = enroll("PC-1")
    admin.post("/api/jobs", json={"kind": "sleep", "device_ids": [pc.id]})
    assert pc.get("/agent/v1/commands").json()[0]["type"] == "sleep"


# ---------- roles ----------
def test_manager_sees_reports_only(admin, enroll):
    pc = enroll("PC-1")
    m, o = login_as(admin, "manager"), login_as(admin, "operator")
    for path in ("overview", "productivity?start=2026-01-01&end=2026-01-02", "departments", "reports", "history-machines", f"history?device_id={pc.id}&day=2026-01-05"):
        assert m.get(f"/api/{path}").status_code == 200, path
    for path in ("devices", f"devices/{pc.id}", "hosts", "alerts", "jobs", "software", "usb-events", "file-transfers", "network", "tickets", "audit", "settings", "users", "access-rules", "scripts"):
        assert m.get(f"/api/{path}").status_code == 403, path
    assert m.post(f"/api/devices/{pc.id}/isolate", json={"reason": "test"}).status_code == 403
    assert m.post("/api/hosts/scan").status_code == 403
    assert o.get(f"/api/history?device_id={pc.id}&day=2026-01-05").status_code == 403 and o.get("/api/reports").status_code == 403


# ---------- reports ----------
def fill(admin, pc):
    today = date.today().isoformat()
    pc.post("/agent/v1/events", json={"events": [
        {"kind": "activity", "day": today, "app": "excel", "domain": "", "seconds": 7200},
        {"kind": "activity", "day": today, "app": "chrome", "domain": "youtube.com", "seconds": 2400},
        {"kind": "file", "channel": "usb", "target": "Kingston", "filename": "=HYPERLINK(\"http://x\")", "size": 5 << 20},
        {"kind": "usb", "serial": "X", "name": "Kingston", "action": "blocked"}]})
    pc.post("/agent/v1/tickets", json={"reporter": "សុខា", "title": "ម៉ាស៊ីនបោះពុម្ពខូច"})
    return today


def test_productivity_score(admin, enroll):
    today = fill(admin, enroll("PC-1"))
    r = admin.get(f"/api/productivity?start={today}&end={today}").json()
    assert r["total"]["score"] == 75 and r["devices"][0]["score"] == 75


def test_report_files(admin, enroll, db):
    today = fill(admin, enroll("PC-គណនេយ្យ"))
    r = admin.post("/api/reports", json={"start": today, "end": today})
    assert r.status_code == 200, r.text
    id = r.json()["id"]
    pdf = admin.get(f"/api/reports/{id}/pdf").content
    assert pdf.startswith(b"%PDF") and len(pdf) > 10000
    wb = load_workbook(io.BytesIO(admin.get(f"/api/reports/{id}/xlsx").content))
    cells = [c for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
    assert "PC-គណនេយ្យ" in {c.value for c in cells} and "75%" in {c.value for c in cells}
    assert next(c for c in cells if str(c.value).startswith("=HYPER")).data_type == "s"
    from app.config import config
    name = db.scalar(select(Report)).filename
    assert not config.path("reports", name + ".pdf").read_bytes().startswith(b"%PDF")  # encrypted at rest
    assert admin.delete(f"/api/reports/{id}").status_code == 200 and not config.path("reports", name + ".pdf").exists()


def test_report_periods():
    assert reports.previous("daily", date(2026, 3, 1)) == (date(2026, 2, 28), date(2026, 2, 28))
    assert reports.previous("weekly", date(2026, 1, 7)) == (date(2025, 12, 29), date(2026, 1, 4))
    assert reports.previous("monthly", date(2026, 3, 31)) == (date(2026, 2, 1), date(2026, 2, 28))


def test_scheduled_report_is_made_and_sent_once(admin, db, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "_email", lambda c, text, files=(), to="": sent.append((to, [f[0] for f in files])))
    admin.put("/api/settings/email", json={"enabled": True, "host": "mail.test"})
    admin.put("/api/settings/reports", json={"daily": True, "time": "07:00", "recipients": "boss@example.com"})
    at = datetime(2026, 1, 7, 6, 59)
    assert reports.scheduled(db, at) == []
    assert len(reports.scheduled(db, at + timedelta(minutes=5))) == 1 and reports.scheduled(db, at + timedelta(hours=3)) == []
    assert sent == [("boss@example.com", ["crosslab-daily-2026-01-06.pdf", "crosslab-daily-2026-01-06.xlsx"])]
    assert db.scalar(select(Report)).delivery == "sent"


# ---------- bot, retention ----------
def test_new_bot_commands(admin, enroll, db, mikrotik):
    pc = enroll("PC-1")
    seen(db, (PHONE, "192.168.1.20", "phone"), first=True)
    assert "phone" in bot.handle(db, "/hosts", "t")
    assert "router" in bot.handle(db, "/block 192.168.1.20", "t")
    assert db.scalar(select(NetworkHost).where(NetworkHost.mac == PHONE)).blocked
    assert "unblocked" in bot.handle(db, f"/unblock {PHONE}", "t")
    for text in ("/lock PC-1", "/restart PC-1", "/message PC-1 ប្រជុំម៉ោង ៣"):
        bot.handle(db, text, "t")
    assert [c["type"] for c in pc.get("/agent/v1/commands").json()] == ["lock", "restart", "message"]
    assert "Usage" in bot.handle(db, "/message PC-1", "t")


def test_old_history_and_reports_are_deleted(admin, enroll, db):
    pc = enroll("PC-1")
    db.add(ActivityLog(device_id=pc.id, at=now() - timedelta(days=91), seconds=5, app="x"))
    db.add(ActivityLog(device_id=pc.id, at=now() - timedelta(days=1), seconds=5, app="y"))
    db.commit()
    scheduler.daily(db)
    db.commit()
    assert [r.app for r in db.scalars(select(ActivityLog))] == ["y"]


def test_console_in_the_dashboard(admin, enroll, db):
    pc = enroll("PC-1")
    assert "Machines: 1" in admin.post("/api/console", json={"text": "/status"}).json()["reply"]
    assert "locked" in admin.post("/api/console", json={"text": "/lock 192.168.1.50"}).json()["reply"]
    assert pc.get("/agent/v1/commands").json()[0]["type"] == "lock"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "bot.lock")).actor == "boss"
    assert login_as(admin, "viewer").post("/api/console", json={"text": "/lock PC-1"}).status_code == 403


# ---------- installers ----------
def test_setup_scripts_are_complete_and_verifiable(admin):
    from app.main import agent_app
    from app.services import updates
    c = TestClient(agent_app)
    made = admin.post("/api/enrollment-tokens", json={}).json()
    sh, ps, z = (c.get(f"/agent/v1/{n}") for n in ("setup.sh", "setup.ps1", "installer.zip"))
    for s in (sh, ps):
        assert s.status_code == 200 and "@@" not in s.text and made["token"] not in s.text
        assert hashlib.sha256(z.content).hexdigest() in s.text and made["ca_fingerprint"] in s.text
    assert hashlib.sha256(ps.content).hexdigest().upper() in made["commands"]["windows"]
    assert "sha256//" in made["commands"]["unix"] and made["commands"]["mobile"] == ""
    assert b"install.py" in z.content and b"test_agent" not in z.content


# ---------- phones ----------
@pytest.fixture
def join(admin):
    from app.main import mobile_app

    def make(**k):
        token = admin.post("/api/enrollment-tokens", json={}).json()["token"]
        c = TestClient(mobile_app, base_url="https://phone.test", headers={"X-CrossLab": "1"})
        r = c.post("/m/join", json={"token": token, "name": "Pixel", "user": "សុខា", "os": "Android", "os_version": "16", **k})
        assert r.status_code == 200, r.text
        return c
    return make


def test_phone_asks_for_help_and_gets_messages(admin, join, db):
    p = join()
    assert "Secure" in str(p.cookies.jar) or next(iter(p.cookies.jar)).secure
    d = db.scalar(select(Device))
    assert p.post("/m/tickets", json={"title": "Wi-Fi មិនដើរ", "reporter": "someone else", "image": JPEG}).status_code == 200
    assert admin.get("/api/tickets").json()[0]["reporter"] == "សុខា"
    admin.post("/api/jobs", json={"kind": "message", "text": "ប្រជុំ", "device_ids": [d.id]})
    beat = lambda **k: p.post("/m/sync", json={"battery": 55, **k}).json()
    (m,) = beat()["messages"]
    assert m["text"] == "ប្រជុំ" and len(beat()["messages"]) == 1  # stays until it was read
    out = beat(seen=[m["id"]])
    assert out["messages"] == [] and out["tickets"][0]["status"] == "open"
    db.expire_all()
    assert db.scalar(select(Command)).status == "success" and db.get(Device, d.id).metrics == {"battery_pct": 55}


def test_phone_cannot_be_an_agent_or_be_controlled(admin, enroll, join, db):
    from app.main import agent_app, mobile_app
    pc, p = enroll("PC-1"), join()
    d = db.scalar(select(Device).where(Device.kind == "mobile"))
    key = p.cookies["crosslab_device"].strip('"').split(".")[1]
    assert TestClient(agent_app).get("/agent/v1/policy", headers={"X-Device-Id": d.id, "Authorization": f"Bearer {key}"}).status_code == 401
    assert admin.post("/api/jobs", json={"kind": "lock", "device_ids": [d.id]}).status_code == 422
    assert admin.post("/api/jobs", json={"kind": "lock", "all_devices": True}).json()["count"] == 1
    assert admin.post(f"/api/devices/{d.id}/isolate", json={"reason": "test"}).status_code == 409
    assert "phone" in bot.handle(db, "/lock Pixel", "t")
    no_header = TestClient(mobile_app, base_url="https://phone.test", cookies=dict(p.cookies))
    assert no_header.post("/m/sync", json={}).status_code == 403
    assert TestClient(mobile_app).get("/m/../app.js").status_code in (200, 404) and TestClient(mobile_app).get("/routers").status_code == 404
    pc_key = {"crosslab_device": f"{pc.id}.{pc.headers['authorization'][7:]}"}
    assert TestClient(mobile_app, base_url="https://phone.test", cookies=pc_key, headers={"X-CrossLab": "1"}).post("/m/sync", json={}).status_code == 401
    admin.post(f"/api/devices/{d.id}/revoke")
    assert p.post("/m/sync", json={}).status_code == 401


# ---------- languages ----------
def test_every_language_is_complete():
    from app.services import texts
    values = lambda s: sorted(__import__("re").findall(r"\{\w+\}", s))
    for page in ("agent", "mobile", "report"):
        en = json.loads((texts.FOLDER / "en" / f"{page}.json").read_text(encoding="utf-8"))
        for lang in texts.LANGUAGES:
            own = json.loads((texts.FOLDER / lang / f"{page}.json").read_text(encoding="utf-8"))
            assert own.keys() == en.keys() and all(values(own[k]) == values(en[k]) for k in en), (lang, page)
    assert texts.page("en", "agent")("app_blocked", app="{n}") == "{n}: this app is not allowed at this time."


@pytest.mark.parametrize("lang", ["en", "km", "zh", "vi", "lo"])
def test_reports_in_every_language(admin, enroll, lang):
    today = fill(admin, enroll("PC-财务 ບັນຊີ"))
    assert admin.put("/api/settings/reports", json={"language": lang}).status_code == 200
    id = admin.post("/api/reports", json={"start": today, "end": today}).json()["id"]
    assert admin.get(f"/api/reports/{id}/pdf").content.startswith(b"%PDF")
    from app.services import texts
    wb = load_workbook(io.BytesIO(admin.get(f"/api/reports/{id}/xlsx").content))
    assert wb.sheetnames[0] == texts.load(lang, "report")["summary"][:31]


def test_staff_language(admin, enroll, join):
    pc, p = enroll("PC-1"), join()
    assert admin.put("/api/settings/general", json={"language": "xx"}).status_code == 422
    admin.put("/api/settings/general", json={"language": "lo"})
    assert "ເຄືອຂ່າຍ" in pc.get("/agent/v1/policy").json()["texts"]["isolated"]
    assert p.get("/langs/default.json").json()["lang"] == "lo" and p.get("/langs/vi.json").json()["send"] == "Gửi"
    assert p.get("/langs/xx.json").status_code == 404
    pc.post("/agent/v1/tickets", json={"reporter": "a", "title": "Printer"})
    t = admin.get("/api/tickets").json()[0]
    admin.put(f"/api/tickets/{t['id']}", json={"title": t["title"], "status": "closed"})
    assert pc.get("/agent/v1/commands").json()[0]["payload"]["text"] == f"ຄຳຮ້ອງ #{t['id']} ປິດແລ້ວ: Printer"


# ---------- program icons ----------
def test_program_icons(admin, enroll, db):
    from PIL import Image
    from app.models import AppIcon

    def png(color="red", size=(64, 64), fmt="PNG"):
        b = io.BytesIO()
        Image.new("RGB", size, color).save(b, fmt)
        return base64.b64encode(b.getvalue()).decode()
    a, b = enroll("A"), enroll("B")
    have = lambda c, *names: c.post("/agent/v1/inventory", json={"hardware": {}, "software": [{"name": n, "version": "1"} for n in names]}).json()["icons"]
    send = lambda c, name, data: c.post("/agent/v1/icons", json={"icons": [{"name": name, "png": data}]}).json()["stored"]
    assert have(a, "Chrome", "Word") == ["Chrome", "Word"]
    assert send(a, "Chrome", png()) == 1
    assert have(b, "CHROME", "Excel") == ["Excel"]  # one machine is enough
    assert send(b, "chrome", png("blue")) == 0 and send(b, "Word", png()) == 0  # already there; not installed on B
    for bad in ("####", base64.b64encode(b"<svg onload=alert(1)>").decode(), png(fmt="GIF"), png(size=(4000, 4000))):
        assert send(b, "Excel", bad) == 0
    row = next(r for r in admin.get("/api/software").json() if r["name"].lower() == "chrome")
    r = admin.get(f"/api/app-icons/{row['icon']}")
    assert r.headers["content-type"] == "image/png" and "immutable" in r.headers["cache-control"] and r.content.startswith(b"\x89PNG")
    assert next(s for s in admin.get(f"/api/devices/{a.id}").json()["software"] if s["name"] == "Chrome")["icon"] == row["icon"]
    assert admin.get("/api/app-icons/nothing").status_code == 404 and len(list(db.scalars(select(AppIcon)))) == 1
    from app.main import app
    assert TestClient(app).get(f"/api/app-icons/{row['icon']}").status_code == 401


def test_update_agents_from_the_console(admin, enroll, db, capsys):
    from app import cli
    from app.services import updates
    a, b = enroll("PC-1"), enroll("PC-2", ip="192.168.1.51")
    cli.update_agents(SimpleNamespace(name=["192.168.1.51"]))
    assert a.get("/agent/v1/commands").json() == []
    (c,) = b.get("/agent/v1/commands").json()
    assert c["type"] == "update_agent" and c["payload"] == {"version": updates.agent_version(), "sha256": hashlib.sha256(b.get("/agent/v1/update").content).hexdigest()}
    cli.update_agents(SimpleNamespace(name=[]))
    assert "updating already" in capsys.readouterr().out and len(a.get("/agent/v1/commands").json()) == 1
    with pytest.raises(SystemExit):
        cli.update_agents(SimpleNamespace(name=["nobody"]))


def test_person_at_the_machine_asks_for_an_update(admin, enroll, db):
    from app.services import updates
    pc = enroll("PC-1")
    check = lambda v: pc.post("/agent/v1/update/check", json={"version": v}).json()
    assert not check(updates.agent_version())["update"] and not check("99.0.0")["update"] and pc.get("/agent/v1/commands").json() == []
    assert check("1.0.0") == check("1.0.0") == {"version": updates.agent_version(), "update": True}
    assert [c["type"] for c in pc.get("/agent/v1/commands").json()] == ["update_agent"]


def test_agents_get_every_language(admin, enroll):
    pc = enroll("PC-1")
    r = pc.get("/agent/v1/texts").json()
    assert r["version"] == pc.get("/agent/v1/policy").json()["texts_version"]
    assert {k: v["language_name"] for k, v in r["languages"].items()} == {"en": "English", "km": "ខ្មែរ", "zh": "中文", "vi": "Tiếng Việt", "lo": "ລາວ"}


def test_desktop_apps(admin, tmp_path, monkeypatch):
    from app.routers import devices
    monkeypatch.setattr(devices, "APPS", tmp_path / "none")
    assert admin.get("/api/desktop-apps").json() == []
    monkeypatch.setattr(devices, "APPS", tmp_path)
    (tmp_path / "CrossLab-Agent-1.7.0-windows-x64.exe").write_bytes(b"MZ")
    (tmp_path / "CrossLab-Agent-1.7.0-linux-amd64.tar.gz").write_bytes(b"x")
    (tmp_path / "secret.txt").write_text("no")
    assert [(a["os"], a["arch"]) for a in admin.get("/api/desktop-apps").json()] == [("linux", "amd64"), ("windows", "x64")]
    assert admin.get("/api/desktop-apps/CrossLab-Agent-1.7.0-windows-x64.exe").content == b"MZ"
    assert admin.get("/api/desktop-apps/secret.txt").status_code == 404
    assert login_as(admin, "operator").get("/api/desktop-apps").status_code == 403


# ---------- agents that lost the server ----------
def _handshake(crt, key):
    """Would the agent accept this certificate from a server?"""
    import ssl
    from app.services import pki
    a, b = ssl.MemoryBIO(), ssl.MemoryBIO()
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(crt, key)
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cadata=pki.ca_pem())
    ctx.check_hostname = False
    c, s = ctx.wrap_bio(a, b, server_hostname="10.99.99.99"), server.wrap_bio(b, a, server_side=True)
    for _ in range(4):
        for side in (c, s):
            try:
                side.do_handshake()
            except ssl.SSLWantReadError:
                pass
    return c.version()


def test_only_the_server_certificate_counts_not_its_address(server, tmp_path):
    import ssl
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from app.services import pki
    assert _handshake(*pki.server_cert())
    key = ec.generate_private_key(ec.SECP256R1())
    req = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()
    (tmp_path / "c").write_text(pki.sign_device(req, "x" * 32)[0])
    (tmp_path / "k").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with pytest.raises(ssl.SSLCertVerificationError, match="purpose"):  # a managed machine cannot pose as the server
        _handshake(tmp_path / "c", tmp_path / "k")


def test_missing_machines_are_called_back(admin, enroll, db, monkeypatch):
    from datetime import timedelta
    from app.services import locate
    a, b = enroll("PC-A", "192.168.1.50"), enroll("PC-B", "10.7.0.9")
    for id in (a.id, b.id):
        db.get(Device, id).last_seen -= timedelta(hours=1)
    db.commit()
    sent = {}

    def send(ips, data):
        sent.update(ips=ips, data=data)
        a.beat()  # PC-A hears it
        return len(ips)
    monkeypatch.setattr(locate, "send", send)
    monkeypatch.setattr(locate, "WAIT", 1)
    assert admin.put("/api/settings/network", json={"subnets": "192.168.1.0/28", "server_addresses": "crosslab.example.com:9443, 10.8.0.1"}).status_code == 200
    r = admin.post("/api/devices/find").json()
    assert r["reconnected"] == ["PC-A"] and r["missing"] == ["PC-B"]
    assert "10.7.0.9" in sent["ips"] and "192.168.1.14" in sent["ips"]
    policy = a.get("/agent/v1/policy").json()
    assert {"https://crosslab.example.com:9443", "https://10.8.0.1:8443"} <= set(policy["servers"])
    monkeypatch.setattr(locate, "send", lambda ips, data: 0)
    assert admin.post("/api/devices/find").status_code == 409
    assert login_as(admin, "viewer").post("/api/devices/find").status_code == 403


def test_server_addresses_are_checked(admin):
    for bad in ("https://x", "a b", "x:99999", "-x", "x/y"):
        assert admin.put("/api/settings/network", json={"server_addresses": bad}).status_code == 422, bad


def test_deleted_machine_comes_back_only_with_an_admin(admin, enroll, db):
    from app.models import RejoinRequest
    from app.routers.agent import peer_certs
    me = {"hostname": "PC-1", "os": "Windows", "os_version": "10"}
    pc, conn = enroll("PC-1"), ("testclient", 50000)
    cert = db.get(Device, pc.id).cert_fingerprint
    ask = lambda c=pc: c.post("/agent/v1/rejoin", json=me).status_code
    try:
        peer_certs[conn] = cert
        assert ask() == 403  # it is not deleted
        assert admin.delete(f"/api/devices/{pc.id}").status_code == 200
        assert pc.beat().status_code == 401
        peer_certs.pop(conn)
        assert ask() == 403  # no certificate, no request
        peer_certs[conn] = cert
        assert ask() == ask() == 200 and pc.beat().status_code == 401  # asking alone opens nothing
        (r,) = admin.get("/api/rejoin-requests").json()
        assert r["hostname"] == "PC-1" and "key_hash" not in r and "cert_fingerprint" not in r
        assert admin.post(f"/api/rejoin-requests/{r['id']}/accept").status_code == 200
        assert pc.beat().status_code == 200 and admin.get("/api/rejoin-requests").json() == []
        assert [d["id"] for d in admin.get("/api/devices").json()] == [pc.id]
        # Refused: not asked again.
        admin.delete(f"/api/devices/{pc.id}")
        ask()
        (r,) = admin.get("/api/rejoin-requests").json()
        assert admin.delete(f"/api/rejoin-requests/{r['id']}").status_code == 200
        assert ask() == 403 and admin.get("/api/rejoin-requests").json() == []
        assert admin.post(f"/api/rejoin-requests/{r['id']}/accept").status_code == 404
        # Locked out and then deleted: stays locked out.
        two = enroll("PC-2")
        peer_certs[conn] = db.scalar(select(Device.cert_fingerprint).where(Device.id == two.id))
        admin.post(f"/api/devices/{two.id}/revoke")
        admin.delete(f"/api/devices/{two.id}")
        assert ask(two) == 403
        # With a new code its open request is gone.
        three = enroll("PC-1")
        db.expire_all()
        assert three.beat().status_code == 200 and all(x.refused for x in db.scalars(select(RejoinRequest)))
        assert login_as(admin, "operator").get("/api/rejoin-requests").status_code == 403
    finally:
        peer_certs.pop(conn, None)


def test_scan_without_mac_addresses(admin, enroll, db, monkeypatch):
    enroll("PC-1", "192.168.1.50")  # its agent reports MAC AA:BB:CC:DD:EE:FF
    monkeypatch.setattr(discovery, "sweep", lambda nets: None)
    monkeypatch.setattr(discovery, "_hostname", lambda ip: "")
    monkeypatch.setattr(discovery.sys, "platform", "darwin")
    monkeypatch.setattr(discovery, "arp_table", dict)
    monkeypatch.setattr(discovery, "probe", lambda nets: {"192.168.1.50"})
    admin.put("/api/settings/network", json={"subnets": "192.168.1.0/24"})
    assert not admin.post("/api/hosts/scan").json()["by_ip"]
    monkeypatch.setattr(discovery, "probe", lambda nets: {"192.168.1.50", "192.168.1.77"})
    r = admin.post("/api/hosts/scan").json()
    assert r["new"] == 1 and r["by_ip"]
    hosts = {h["ip"]: h for h in admin.get("/api/hosts").json()["hosts"]}
    assert hosts["192.168.1.50"]["device"] == "PC-1" and hosts["192.168.1.77"]["mac"] == "" and not hosts["192.168.1.77"]["random_mac"]
    assert not alerts(db, "rogue_device")  # addresses are handed out anew all the time
    other = hosts["192.168.1.77"]["id"]
    admin.put(f"/api/hosts/{other}", json={"label": "Printer", "trusted": False})
    assert "MAC" in admin.post(f"/api/hosts/{other}/block", json={"reason": "test"}).json()["detail"]
    # Once the MAC address is known, the same entry goes on under it.
    monkeypatch.setattr(discovery, "arp_table", lambda: {"192.168.1.77": PHONE})
    assert not admin.post("/api/hosts/scan").json()["by_ip"]
    (h,) = [h for h in admin.get("/api/hosts").json()["hosts"] if h["ip"] == "192.168.1.77"]
    assert h["mac"] == PHONE and h["name"] == "Printer"
    assert h["trusted"] is False and not alerts(db, "rogue_device")  # not a new device, only a new way to know it


def test_scan_with_the_help_of_an_agent(admin, enroll, db, monkeypatch):
    """A server that cannot see MAC addresses asks a machine in the same network."""
    old, pc = enroll("PC-OLD", "192.168.1.51"), enroll("PC-1", "192.168.1.50")
    pc.post("/agent/v1/heartbeat", json={"agent_version": "1.11.0", "ip": "192.168.1.50"})
    monkeypatch.setattr(discovery, "sweep", lambda nets: None)
    monkeypatch.setattr(discovery, "_hostname", lambda ip: "")
    monkeypatch.setattr(discovery.sys, "platform", "darwin")
    monkeypatch.setattr(discovery, "arp_table", dict)
    did = []

    def probe(nets):  # meanwhile the agent works
        (c,) = pc.get("/agent/v1/commands").json()
        did.append((c["type"], c["payload"], old.get("/agent/v1/commands").json()))
        pc.post(f"/agent/v1/commands/{c['id']}/result", json={"ok": True, "output": json.dumps([["192.168.1.9", "3c-5a-b4-00-00-01"], ["10.9.9.9", "3c-5a-b4-00-00-02"], ["x", "y"]])})
        return {"192.168.1.9", "192.168.1.10"}
    monkeypatch.setattr(discovery, "probe", probe)
    monkeypatch.setattr(identify, "ask", lambda ips: {"192.168.1.9": {"hostname": "OFFICE-PRN"}, "192.168.1.10": {"hostname": "NAS", "mac": "00:11:32:00:00:05", "netbios": True}})
    monkeypatch.setattr(identify, "services", lambda ips: {ip: [80, 9100] if ip.endswith(".9") else [445, 5000] for ip in ips})
    admin.put("/api/settings/network", json={"subnets": "192.168.1.0/24"})
    r = admin.post("/api/hosts/scan").json()
    assert not r["by_ip"] and did == [("neighbours", {"networks": ["192.168.1.0/24"]}, [])]
    hosts = {h["mac"]: h for h in admin.get("/api/hosts").json()["hosts"]}
    assert hosts.keys() == {PHONE, "00:11:32:00:00:05"}
    assert (hosts[PHONE]["name"], hosts[PHONE]["kind"], hosts[PHONE]["ports"]) == ("OFFICE-PRN", "printer", "80,9100") and hosts[PHONE]["os"] == "" and hosts["00:11:32:00:00:05"]["kind"] == "nas"
    from app.models import Command
    assert not db.query(Command).filter_by(type="neighbours").count()


def test_what_a_device_says_about_itself():
    import struct
    name = b"\x20CK" + b"A" * 30 + b"\0"
    entry = lambda n, kind, flags: n.ljust(15).encode() + bytes([kind, flags, 0])
    body = bytes([3]) + entry("WORKGROUP", 0, 0x84) + entry("PC-07", 0, 4) + entry("PC-07", 0x20, 4) + bytes.fromhex("4c5e0c010203") + bytes(40)
    assert identify.netbios_answer(struct.pack("!6H", 7, 0x8400, 0, 1, 0, 0) + name + struct.pack("!2HIH", 0x21, 1, 0, len(body)) + body) == {"hostname": "PC-07", "mac": "4c:5e:0c:01:02:03", "netbios": True}
    q = identify.mdns_question(7, "192.168.1.5")
    data = b"\x09Sok-Phone\x05local\0"
    assert identify.mdns_answer(q[:6] + b"\0\1" + q[8:] + b"\xc0\x0c" + struct.pack("!2HIH", 12, 1, 10, len(data)) + data) == {"hostname": "Sok-Phone"}
    with pytest.raises((ValueError, IndexError)):
        identify._name(b"\xc0\x00", 0)  # points at itself
    k = identify.kind
    assert [k([53, 80], "", ""), k([62078], "", ""), k([], "(random address)", "", random_mac=True), k([554, 80], "", ""), k([445], "", ""), k([], "", "")] == ["router", "phone", "phone", "camera", "computer", ""]
    s = identify.system
    assert [s("phone", [62078], "", ""), s("phone", [], "", "Android-2"), s("computer", [445], "Intel", "DESKTOP-1"), s("computer", [445], "", "TYS-MACBOOK-PRO"), s("computer", [5000], "", "x"), s("computer", [22, 80], "", ""),
            s("router", [8291], "", ""), s("camera", [80, 554], "", ""), s("phone", [], "", "")] == ["iOS", "Android", "Windows", "macOS", "macOS", "Linux", "RouterOS", "", ""]


# ---------- other makers' routers ----------
@pytest.fixture
def cloud(monkeypatch):
    """Answers like the makers' own documentation says. (method, path) -> answer"""
    import httpx
    state = SimpleNamespace(answers={}, log=[], headers={})

    def handle(req):
        state.headers = dict(req.headers)
        body = json.loads(req.content) if req.content else None
        key = (req.method, req.url.raw_path.decode())
        if req.method != "GET":
            state.log.append((key[1], body))
        a = state.answers.get(key, (404, {"message": "not here"}))
        return httpx.Response(a[0], json=a[1])
    real = httpx.Client
    monkeypatch.setattr(router, "_context", lambda c: True)
    monkeypatch.setattr(router.httpx, "Client", lambda **k: real(**{**k, "transport": httpx.MockTransport(handle)}))
    return state


OMADA = "/openapi/v1/abc/sites/s1"
MAKERS = {
    "omada": ({"url": "https://10.0.0.2:8043", "username": "id", "password": "secret", "site": "office"}, {
        ("GET", "/api/info"): (200, {"errorCode": 0, "result": {"omadacId": "abc", "controllerVer": "6.0"}}),
        ("POST", "/openapi/authorize/token?grant_type=client_credentials"): (200, {"errorCode": 0, "result": {"accessToken": "AT-1"}}),
        ("GET", "/openapi/v1/abc/sites?page=1&pageSize=1000"): (200, {"errorCode": 0, "result": {"data": [{"siteId": "s1", "name": "Office"}]}}),
        ("GET", OMADA + "/clients?page=1&pageSize=1000"): (200, {"errorCode": 0, "result": {"data": [{"mac": "3C-5A-B4-00-00-01", "ip": "192.168.1.20", "hostName": "phone", "active": True}]}}),
        ("POST", OMADA + "/clients/3C-5A-B4-00-00-01/block"): (200, {"errorCode": 0}), ("POST", OMADA + "/clients/3C-5A-B4-00-00-01/unblock"): (200, {"errorCode": 0})},
        (OMADA + "/clients/3C-5A-B4-00-00-01/block", None), (OMADA + "/clients/3C-5A-B4-00-00-01/unblock", None), ("authorization", "AccessToken=AT-1")),
    "unifi": ({"url": "https://10.0.0.3", "password": "KEY"}, {
        ("GET", "/proxy/network/api/s/default/stat/sysinfo"): (200, {"meta": {"rc": "ok"}, "data": [{"version": "9.4", "name": "Dream"}]}),
        ("GET", "/proxy/network/api/s/default/stat/sta"): (200, {"meta": {"rc": "ok"}, "data": [{"mac": "3c:5a:b4:00:00:01", "ip": "192.168.1.20", "hostname": "phone"}]}),
        ("POST", "/proxy/network/api/s/default/cmd/stamgr"): (200, {"meta": {"rc": "ok"}, "data": []})},
        ("/proxy/network/api/s/default/cmd/stamgr", {"cmd": "block-sta", "mac": "3c:5a:b4:00:00:01"}), ("/proxy/network/api/s/default/cmd/stamgr", {"cmd": "unblock-sta", "mac": "3c:5a:b4:00:00:01"}), ("x-api-key", "KEY")),
    "meraki": ({"password": "KEY", "site": "N_1"}, {
        ("GET", "/api/v1/networks/N_1"): (200, {"id": "N_1", "name": "Office"}),
        ("GET", "/api/v1/networks/N_1/clients?timespan=86400&perPage=1000"): (200, [{"id": "k1", "mac": "3c:5a:b4:00:00:01", "ip": "192.168.1.20", "description": "phone", "status": "Online"}, {"id": "k2", "mac": "3c:5a:b4:00:00:09", "ip": None, "status": "Offline"}]),
        ("POST", "/api/v1/networks/N_1/clients/provision"): (201, {})},
        ("/api/v1/networks/N_1/clients/provision", {"clients": [{"mac": "3c:5a:b4:00:00:01"}], "devicePolicy": "Blocked"}), ("/api/v1/networks/N_1/clients/provision", {"clients": [{"mac": "3c:5a:b4:00:00:01"}], "devicePolicy": "Normal"}), ("authorization", "Bearer KEY")),
}


@pytest.mark.parametrize("kind", MAKERS)
def test_other_routers_block_and_only_undo_their_own(admin, db, cloud, kind):
    form, answers, block, unblock, header = MAKERS[kind]
    cloud.answers.update(answers)
    r = admin.put("/api/settings/router", json={"enabled": True, "kind": kind, "username": "", "site": "", **form})
    assert r.status_code == 200, r.text
    r = admin.post("/api/settings/router/test")
    assert r.status_code == 200 and "1 devices" in r.json()["detail"], r.text
    assert cloud.headers[header[0]] == header[1]
    assert router.neighbours(db)[0]["ip"] == "192.168.1.20" and router.neighbours(db)[0]["hostname"] == "phone"
    seen(db, (PHONE, "192.168.1.20", "phone"), first=True)
    id = admin.get("/api/hosts").json()["hosts"][0]["id"]
    cloud.log.clear()
    assert admin.post(f"/api/hosts/{id}/block", json={"reason": "test"}).status_code == 200
    calls = lambda: [x for x in cloud.log if "authorize" not in x[0]]
    assert router.run_sync(db)["error"] is None and router.run_sync(db)["blocked"] == 1
    assert calls() == [block]  # once, not every minute
    assert admin.put(f"/api/hosts/{id}", json={"limit_down": 100}).status_code == 422
    cloud.log.clear()
    assert admin.put("/api/settings/router", json={"kind": "snmp", "url": "10.0.0.1"}).status_code == 200  # another router: this one is cleaned up first
    assert calls() == [unblock]


def test_other_routers_when_something_is_wrong(admin, db, cloud):
    put = lambda **k: admin.put("/api/settings/router", json={"enabled": True, **k})
    test = lambda: admin.post("/api/settings/router/test").json()["detail"]
    cloud.answers[("GET", "/api/v1/organizations")] = (200, [{"id": "7", "name": "Us"}])
    cloud.answers[("GET", "/api/v1/organizations/7/networks")] = (200, [{"id": "N_5", "name": "Lab"}])
    put(kind="meraki", password="KEY")
    assert "N_5 (Lab)" in test()
    cloud.answers.update(MAKERS["omada"][1])
    put(kind="omada", **{**MAKERS["omada"][0], "site": "Nowhere"})
    assert "Office" in test()
    cloud.answers[("GET", "/api/info")] = (200, {"errorCode": -1, "msg": "General error."})
    assert "General error" in test()
    put(kind="unifi", url="https://10.0.0.3", site="")
    cloud.answers[("GET", "/proxy/network/api/s/default/stat/sysinfo")] = (200, ["surprise"])
    assert "not a UniFi" in test()
    assert put(site="../../x").status_code == 422


def test_cisco_ios_xe_is_only_read(admin, db, cloud):
    arp = "Cisco-IOS-XE-arp-oper:arp-data"
    cloud.answers[("GET", "/restconf/data/Cisco-IOS-XE-native:native/hostname")] = (200, {"Cisco-IOS-XE-native:hostname": "R1"})
    cloud.answers[("GET", "/restconf/data/" + arp)] = (200, {arp: {"arp-vrf": [{"vrf": "Default", "arp-oper": [{"address": "192.168.1.20", "hardware": "3c:5a:b4:00:00:01"}]}]}})
    admin.put("/api/settings/router", json={"enabled": True, "kind": "iosxe", "url": "https://10.0.0.1", "username": "u", "password": "p"})
    assert "R1" in admin.post("/api/settings/router/test").json()["detail"]
    seen(db, (PHONE, "192.168.1.20", "phone"), first=True)
    h = admin.get("/api/hosts").json()
    assert h["router_can"] == ["read"]
    assert "cannot block" in admin.post(f"/api/hosts/{h['hosts'][0]['id']}/block", json={"reason": "test"}).json()["detail"]
    assert router.run_sync(db)["error"] is None


def test_snmp(admin, db):
    import socket
    from app.services import snmp
    rows = {snmp.DESCRIPTION + (0,): b"Test router\r\nline 2", snmp.NEIGHBOURS + (2, 192, 168, 1, 20): bytes.fromhex("3c5ab4000001"), snmp.NEIGHBOURS + (2, 192, 168, 1, 200): bytes.fromhex("4c5e0c010203"), (1, 3, 6, 1, 2, 1, 4, 22, 1, 3, 1): b"\1"}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))

    def serve():
        while True:
            try:
                data, who = s.recvfrom(4096)
            except OSError:
                return
            (_, v), (_, community), (_, pdu) = snmp._items(snmp._read(data)[1])
            if community != b"lab-read":
                continue
            (_, id), _, (_, many), (_, names) = snmp._items(pdu)
            asked = snmp._read_oid(snmp._items(snmp._items(names)[0][1])[0][1])
            after = sorted(o for o in rows if o > asked)[:min(2, many[0])]
            body = b"".join(snmp._tlv(0x30, snmp._oid(o) + snmp._tlv(4, rows[o])) for o in after) or snmp._tlv(0x30, snmp._oid(asked) + snmp._tlv(0x82, b""))
            s.sendto(snmp._tlv(0x30, snmp._int(1) + snmp._tlv(4, community) + snmp._tlv(0xA2, snmp._tlv(2, id) + snmp._int(0) + snmp._int(0) + snmp._tlv(0x30, body))), who)
    threading.Thread(target=serve, daemon=True).start()
    assert admin.put("/api/settings/router", json={"enabled": True, "kind": "snmp", "url": f"127.0.0.1:{s.getsockname()[1]}", "password": "lab-read"}).json()["url"].startswith("snmp://127")
    assert admin.post("/api/settings/router/test").json()["detail"] == "Test router · 2 devices"
    assert [(n["ip"], n["mac"]) for n in router.neighbours(db)] == [("192.168.1.20", "3c:5a:b4:00:00:01"), ("192.168.1.200", "4c:5e:0c:01:02:03")]
    s.close()
