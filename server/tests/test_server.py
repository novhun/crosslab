import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
import pyotp
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import now
from app.main import agent_app, app
from app.models import Alert, AuditLog, Command, Device, MetricSample, PowerSchedule, Setting
from app.services import anomaly, audit, bot, migrate, scheduler, settings, updates
from app.services.commands import magic_packet
from app.services.ingest import diff_hardware
from app.services.policy import Classifier, matches
from .conftest import H, PW, csr

GB = 1024 ** 3
JPEG = base64.b64encode(b"\xff\xd8\xff" + b"0" * 100).decode()


def alerts(db, type):
    db.expire_all()
    return list(db.scalars(select(Alert).where(Alert.type == type, Alert.status == "open")))


# ---------- access ----------
def test_setup_needs_code_and_runs_once(server):
    assert server.get("/api/session").json()["setup_required"]
    assert server.post("/api/setup", json={"code": "wrong", "username": "eve", "password": PW}).status_code == 403


def test_everything_needs_a_session(server):
    for path in ("devices", "alerts", "settings", "audit", "users", "jobs", "overview", "departments"):
        assert server.get(f"/api/{path}").status_code == 401, path


def test_csrf_header_required(admin):
    assert TestClient(app, cookies=dict(admin.cookies)).post("/api/departments", json={"name": "x"}).status_code == 403


def test_lockout_after_five_failures(admin, db):
    c = TestClient(app, headers=H)
    for _ in range(5):
        assert c.post("/api/login", json={"username": "boss", "password": "nope"}).status_code == 401
    assert c.post("/api/login", json={"username": "boss", "password": PW}).status_code == 401
    assert alerts(db, "login_lockout")


def test_totp(admin):
    secret = admin.post("/api/me/totp/start").json()["secret"]
    assert admin.post("/api/me/totp/enable", json={"otp": pyotp.TOTP(secret).now()}).status_code == 200
    c = TestClient(app, headers=H)
    assert c.post("/api/login", json={"username": "boss", "password": PW}).json() == {"otp_required": True}
    assert c.get("/api/devices").status_code == 401
    assert c.post("/api/login", json={"username": "boss", "password": PW, "otp": "000000"}).status_code == 401
    assert c.post("/api/login", json={"username": "boss", "password": PW, "otp": pyotp.TOTP(secret).now()}).json() == {"ok": True}
    assert c.get("/api/devices").status_code == 200


def login_as(admin, role):
    admin.post("/api/users", json={"username": role + "1", "role": role, "password": PW})
    c = TestClient(app, headers=H)
    assert c.post("/api/login", json={"username": role + "1", "password": PW}).json() == {"ok": True}
    return c


def test_roles(admin, enroll):
    pc = enroll("PC-1")
    v, o, a = (login_as(admin, r) for r in ("viewer", "operator", "auditor"))
    assert v.get("/api/devices").status_code == 200
    assert v.post(f"/api/devices/{pc.id}/isolate", json={"reason": "test"}).status_code == 403
    assert v.post(f"/api/devices/{pc.id}/screenshot", json={"reason": "test"}).status_code == 403
    assert v.get("/api/audit").status_code == 403 and a.get("/api/audit").status_code == 200
    assert o.post(f"/api/devices/{pc.id}/isolate", json={"reason": "test"}).status_code == 200
    assert o.get("/api/settings").status_code == 403
    assert o.post("/api/departments", json={"name": "x"}).status_code == 403
    job = {"kind": "script", "device_ids": [pc.id]}
    assert o.post("/api/jobs", json={**job, "content": "whoami"}).status_code == 403
    script = admin.get("/api/scripts").json()[0]["id"]
    assert o.post("/api/jobs", json={**job, "script_id": script}).status_code == 200


def test_disabling_a_user_ends_their_session(admin):
    v = login_as(admin, "viewer")
    u = next(u for u in admin.get("/api/users").json() if u["username"] == "viewer1")
    admin.put(f"/api/users/{u['id']}", json={"username": "viewer1", "role": "viewer", "is_active": False})
    assert v.get("/api/devices").status_code == 401


# ---------- agents ----------
def test_token_is_single_use(admin):
    token = admin.post("/api/enrollment-tokens", json={}).json()["token"]
    body = {"token": token, "csr": csr(), "hostname": "A", "os": "Linux"}
    c = TestClient(agent_app)
    assert c.post("/agent/v1/enroll", json=body).status_code == 200
    assert c.post("/agent/v1/enroll", json=body).status_code == 403


def test_revoked_or_wrong_key_is_refused(admin, enroll):
    pc, other = enroll("PC-1"), enroll("PC-2")
    assert pc.get("/agent/v1/policy", headers={"X-Device-Id": other.id}).status_code == 401
    admin.post(f"/api/devices/{pc.id}/revoke")
    assert pc.beat().status_code == 401


def test_devices_cannot_touch_each_others_commands(admin, enroll):
    a, b = enroll("A"), enroll("B")
    admin.post("/api/jobs", json={"kind": "message", "text": "hi", "device_ids": [a.id]})
    assert b.get("/agent/v1/commands").json() == []
    cmd = a.get("/agent/v1/commands").json()[0]
    assert b.post(f"/agent/v1/commands/{cmd['id']}/result", json={"ok": True}).status_code == 404


def test_hardware_diff():
    old = {"cpu": "i5", "ram_total": 16 * GB, "disks": [{"serial": "S1", "size": 512 * GB}, {"serial": "S2", "size": GB}]}
    assert diff_hardware(old, old) == []
    assert diff_hardware(old, {"ram_total": None, "disks": [], "cpu": ""}) == []  # unreadable is not removed
    changes = diff_hardware(old, {"cpu": "i5", "ram_total": 8 * GB, "disks": [{"serial": "S1", "size": 512 * GB}]})
    assert [(c[0], c[1]) for c in changes] == [("RAM", "removed"), ("Disk", "removed")]


def test_removed_ram_raises_alert(admin, enroll, db):
    pc = enroll("PC-1")
    for ram in (16, 16, 8):
        pc.post("/agent/v1/inventory", json={"hardware": {"cpu": "i5", "ram_total": ram * GB}})
    assert [a.severity for a in alerts(db, "hardware_change")] == ["critical"]
    assert admin.get(f"/api/devices/{pc.id}").json()["hardware_changes"][0]["component"] == "RAM"


def test_health_alerts_open_once_and_clear(enroll, db):
    pc = enroll("PC-1")
    disk = lambda p: {"disks": [{"mount": "C:", "percent": p, "free": GB}]}
    pc.beat(**disk(95), battery_health=40, temp=95)
    assert not alerts(db, "cpu_hot")  # one hot sample is not enough
    pc.beat(**disk(96), battery_health=40, temp=96)
    assert len(alerts(db, "disk_full")) == 1 and alerts(db, "disk_full")[0].count == 2
    assert alerts(db, "battery_worn") and alerts(db, "cpu_hot")
    pc.beat(**disk(50), battery_health=90, temp=50)
    assert not alerts(db, "disk_full") and not alerts(db, "battery_worn") and not alerts(db, "cpu_hot")


def test_unauthorized_software_and_licenses(admin, enroll, db):
    pc = enroll("PC-1")
    admin.post("/api/licenses", json={"name": "Office", "pattern": "Microsoft Office", "seats": 0})
    pc.post("/agent/v1/inventory", json={"hardware": {}, "software": [{"name": "Steam", "version": "1"}, {"name": "Microsoft Office 2021"}]})
    assert [a.title for a in alerts(db, "unauthorized_software")] == ["[PC-1] Unauthorized software: Steam"]
    assert list(admin.get("/api/license-usage").json().values()) == [1]
    scheduler.daily(db)
    db.commit()
    assert alerts(db, "license_overuse")
    admin.put("/api/settings/software", json={"mode": "allowlist"})
    assert len(alerts(db, "unauthorized_software")) == 2
    pc.post("/agent/v1/inventory", json={"hardware": {}, "software": [{"name": "Microsoft Office 2021"}]})
    assert len(alerts(db, "unauthorized_software")) == 1


# ---------- DLP ----------
def test_usb_whitelist_reaches_the_agent(admin, enroll, db):
    pc = enroll("PC-1")
    admin.post("/api/usb-devices", json={"serial": "GOOD1"})
    p = pc.get("/agent/v1/policy").json()
    assert p["usb_whitelist"] and p["usb_serials"] == ["GOOD1"]
    pc.post("/agent/v1/events", json={"events": [{"kind": "usb", "action": "blocked", "serial": "BAD", "name": "Kingston"},
                                                 {"kind": "file", "channel": "usb", "filename": "salary.xlsx", "size": 10, "target": "GOOD1"}]})
    assert alerts(db, "usb_blocked")
    assert admin.get("/api/file-transfers").json()[0]["filename"] == "salary.xlsx"


def frame(hours, per_hour_gb, last_gb, at):
    rows = [(at - timedelta(hours=h, minutes=1), per_hour_gb * GB * (1 + 0.1 * (h % 3))) for h in range(1, hours)]
    return pd.DataFrame(rows + [(at - timedelta(minutes=5), last_gb * GB)], columns=["at", "bytes"])


def test_anomaly_math():
    at = datetime(2026, 1, 10, 12)
    run = lambda *a: anomaly.analyse(frame(*a, at), at, 2.0, 4.0)
    assert run(2, 0.01, 3)["anomaly"]           # over the fixed limit, no history needed
    assert not run(2, 0.01, 1)["anomaly"]       # under it, too little history to judge
    assert run(72, 0.05, 1)["anomaly"]          # far above its own normal
    assert not run(72, 0.001, 0.1)["anomaly"]   # small amounts are never unusual
    assert not run(72, 1.0, 1.1)["anomaly"]


def test_big_upload_cuts_the_machine_off_once(admin, enroll, db):
    pc = enroll("PC-1")
    assert pc.beat(sent=3 * GB).json()["policy"]["isolated"]
    assert alerts(db, "network_anomaly")
    admin.post(f"/api/devices/{pc.id}/release")
    assert not pc.beat(sent=0).json()["policy"]["isolated"]  # an admin's decision stands


def test_exempt_machine_is_only_reported(admin, enroll, db):
    pc = enroll("SERVER")
    admin.put(f"/api/devices/{pc.id}", json={"auto_isolate_exempt": True})
    assert not pc.beat(sent=3 * GB).json()["policy"]["isolated"]
    assert alerts(db, "network_anomaly")


def test_disk_forecast(enroll, db):
    pc = enroll("PC-1")
    for day in range(10):
        db.add(MetricSample(device_id=pc.id, at=now() - timedelta(days=9 - day), disk=60 + 3 * day))
    db.commit()
    assert 3 < anomaly.days_to_full(db, db.get(Device, pc.id)) < 5
    scheduler.daily(db)
    db.commit()
    assert alerts(db, "disk_forecast")


# ---------- automation ----------
def test_job_on_many_machines(admin, enroll):
    pcs = [enroll(f"PC-{i}") for i in range(3)]
    job = admin.post("/api/jobs", json={"kind": "script", "content": "echo hi", "all_devices": True}).json()
    assert job["count"] == 3
    for i, pc in enumerate(pcs):
        cmd = pc.get("/agent/v1/commands").json()[0]
        assert cmd["payload"]["content"] == "echo hi"
        assert pc.get("/agent/v1/commands").json() == []  # handed out once
        pc.post(f"/agent/v1/commands/{cmd['id']}/result", json={"ok": i > 0, "exit_code": 0 if i else 1, "output": "hi\x00"})
    assert admin.get("/api/jobs").json()[0]["counts"] == {"success": 2, "failed": 1}


def test_package_only_for_assigned_machine(admin, enroll):
    a, b = enroll("A"), enroll("B")
    p = admin.post("/api/packages", data={"name": "App", "platform": "windows"}, files={"file": ("../../evil app.msi", b"MZ123")}).json()
    assert p["filename"] == "evil_app.msi" and p["sha256"] == hashlib.sha256(b"MZ123").hexdigest()
    admin.post("/api/jobs", json={"kind": "package", "package_id": p["id"], "device_ids": [a.id]})
    a.get("/agent/v1/commands")
    assert a.get(f"/agent/v1/packages/{p['id']}").content == b"MZ123"
    assert b.get(f"/agent/v1/packages/{p['id']}").status_code == 404


def test_app_id_cannot_inject_options(admin, enroll):
    pc = enroll("A")
    for bad in ("--force", "a; rm -rf /", "a b", ""):
        assert admin.post("/api/jobs", json={"kind": "app", "app_id": bad, "device_ids": [pc.id]}).status_code == 422


def test_power_schedule_fires_once_in_its_window(enroll, db):
    pc = enroll("PC-1")
    db.add(PowerSchedule(name="Night", days="0,1,2,3,4", shutdown_time="19:00", idle_minutes=15))
    db.commit()
    count = lambda: len(db.scalars(select(Command).where(Command.device_id == pc.id, Command.type == "shutdown")).all())
    monday = datetime(2026, 1, 5, 18, 59)
    for minutes, expect in ((0, 0), (1, 1), (2, 1), (60, 1)):
        scheduler.power(db, monday + timedelta(minutes=minutes))
        db.commit()
        assert count() == expect
    scheduler.power(db, datetime(2026, 1, 10, 19, 1))  # Saturday
    assert count() == 1
    scheduler.power(db, datetime(2026, 1, 6, 21, 0))   # two hours late
    assert count() == 1


def test_magic_packet():
    assert magic_packet("AA:BB:CC:DD:EE:FF") == b"\xff" * 6 + bytes.fromhex("AABBCCDDEEFF") * 16
    with pytest.raises(ValueError):
        magic_packet("nope")


def test_stale_shutdown_expires(admin, enroll, db):
    pc = enroll("PC-1")
    admin.post("/api/jobs", json={"kind": "shutdown", "device_ids": [pc.id]})
    db.scalar(select(Command)).expires_at = now() - timedelta(minutes=1)
    db.commit()
    assert pc.get("/agent/v1/commands").json() == []
    scheduler.expire(db)
    assert db.scalar(select(Command.status)) == "expired"


# ---------- productivity ----------
def test_matching():
    assert matches("domain", "facebook.com", "m.facebook.com") and not matches("domain", "facebook.com", "notfacebook.com")
    assert matches("app", "excel", "EXCEL.EXE") and not matches("app", "code", "xcode")
    assert matches("software", "steam", "Steam Client")


def test_departments_get_their_own_rules(admin, enroll, db):
    mk = admin.post("/api/departments", json={"name": "Marketing"}).json()["id"]
    acc = admin.post("/api/departments", json={"name": "Accounting"}).json()["id"]
    admin.post("/api/access-rules", json={"kind": "domain", "pattern": "facebook.com"})
    admin.post("/api/access-rules", json={"kind": "domain", "pattern": "facebook.com", "action": "allow", "department_id": mk})
    admin.post("/api/category-rules", json={"kind": "domain", "pattern": "facebook.com", "category": "productive", "department_id": mk})
    first = lambda pc: pc.get("/agent/v1/policy").json()["rules"][0]["action"]
    assert first(enroll("M", department_id=mk)) == "allow" and first(enroll("A", department_id=acc)) == "block"
    c = Classifier(db)
    assert c("chrome", "facebook.com", mk) == "productive" and c("chrome", "facebook.com", acc) == "unproductive"


def test_activity_report(admin, enroll):
    pc = enroll("PC-1")
    day = "2026-01-05"
    ev = [{"kind": "activity", "day": day, "app": "chrome", "domain": "youtube.com", "seconds": 100},
          {"kind": "activity", "day": day, "app": "chrome", "domain": "youtube.com", "seconds": 50},
          {"kind": "activity", "day": day, "app": "EXCEL.EXE", "seconds": 300},
          {"kind": "idle", "day": day, "at": "2026-01-05T03:00:00", "seconds": 900}]
    assert pc.post("/agent/v1/events", json={"events": ev}).status_code == 200
    r = admin.get("/api/productivity", params={"start": "2026-01-04", "end": day}).json()
    assert len(r["days"]) == 2 and r["days"][1] == {"day": day, "productive": 300, "neutral": 0, "unproductive": 150, "idle": 900}
    assert r["top"][0]["name"] == "EXCEL.EXE"


# ---------- accountability ----------
def test_screenshot_is_reasoned_audited_and_encrypted(admin, enroll, db):
    pc = enroll("PC-1")
    assert admin.post(f"/api/devices/{pc.id}/screenshot", json={"reason": ""}).status_code == 422
    admin.post(f"/api/devices/{pc.id}/screenshot", json={"reason": "virus check"})
    cmd = pc.get("/agent/v1/commands").json()[0]
    assert pc.post("/agent/v1/screenshots", json={"command_id": cmd["id"], "image": JPEG}).status_code == 200
    assert pc.post("/agent/v1/screenshots", json={"command_id": cmd["id"], "image": JPEG}).status_code == 404
    from app.config import config
    assert all(b"\xff\xd8\xff" not in f.read_bytes()[:10] for f in Path(config.data_dir, "screenshots").iterdir())
    shot = admin.get(f"/api/devices/{pc.id}").json()["screenshots"][0]
    assert admin.get(f"/api/screenshots/{shot['id']}").content == base64.b64decode(JPEG)
    actions = list(db.scalars(select(AuditLog.action)))
    assert "screenshot.request" in actions and "screenshot.view" in actions


def test_audit_chain_detects_edits(admin, db):
    for n in ("a", "b", "c"):
        admin.post("/api/departments", json={"name": n})
    assert audit.verify(db)["ok"]
    row = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()[1]
    row.actor = "someone else"
    db.commit()
    assert audit.verify(db)["broken_at"] == row.id


# ---------- integrations ----------
def test_bot(admin, enroll, db):
    enroll("PC-1", ip="192.168.1.50")
    settings.put(db, "telegram", {"allowed_user_ids": "42"})
    db.commit()
    assert "not allowed" in bot.run_command("telegram", "7", "eve", "/block 192.168.1.50")
    assert "Machines: 1" in bot.run_command("telegram", "42", "dara", "/status")
    assert "cut off" in bot.run_command("telegram", "42", "dara", "/block 192.168.1.50")
    db.expire_all()
    assert db.scalar(select(Device.isolated))
    bot.run_command("telegram", "42", "dara", "/unblock@CrossLabBot PC-1")
    db.expire_all()
    assert not db.scalar(select(Device.isolated))
    assert {"bot.denied", "bot.block", "bot.unblock"} <= set(db.scalars(select(AuditLog.action)))


def test_slack_signature(admin, db):
    settings.put(db, "slack", {"enabled": True, "signing_secret": "s3", "allowed_user_ids": "U1"})
    db.commit()
    body, ts = urlencode({"user_id": "U1", "user_name": "dara", "text": "status"}), str(int(time.time()))
    sig = "v0=" + hmac.new(b"s3", f"v0:{ts}:{body}".encode(), hashlib.sha256).hexdigest()
    post = lambda s, t=ts: admin.post("/hooks/slack", content=body, headers={"X-Slack-Request-Timestamp": t, "X-Slack-Signature": s})
    assert "Machines" in post(sig).json()["text"]
    assert post("v0=bad").status_code == 401 and post(sig, "1").status_code == 401


def test_discord_signature(admin, db):
    key = Ed25519PrivateKey.generate()
    settings.put(db, "discord", {"enabled": True, "public_key": key.public_key().public_bytes_raw().hex(), "allowed_user_ids": "9"})
    db.commit()
    ts = str(int(time.time()))

    def post(data, k=key):
        body = json.dumps(data).encode()
        return admin.post("/hooks/discord", content=body, headers={"X-Signature-Timestamp": ts, "X-Signature-Ed25519": k.sign(ts.encode() + body).hex()})
    assert post({"type": 1}).json() == {"type": 1}
    r = post({"type": 2, "member": {"user": {"id": "9", "username": "dara"}}, "data": {"options": [{"value": "status"}]}})
    assert "Machines" in r.json()["data"]["content"]
    assert post({"type": 1}, Ed25519PrivateKey.generate()).status_code == 401


def test_secrets_are_masked_and_encrypted(admin, db):
    admin.put("/api/settings/telegram", json={"token": "123:abc", "chat_ids": "1"})
    assert admin.get("/api/settings").json()["telegram"]["token"] == "********"
    admin.put("/api/settings/telegram", json={"token": "********", "chat_ids": "2"})
    assert settings.get(db, "telegram").token == "123:abc"
    assert "123:abc" not in json.dumps(db.get(Setting, "telegram").value)
    assert "123:abc" not in json.dumps([r.detail for r in db.scalars(select(AuditLog))])


def test_ticket_from_the_tray(admin, enroll, db):
    pc = enroll("PC-1")
    assert pc.post("/agent/v1/tickets", json={"reporter": "sok", "title": "Printer broken", "image": JPEG}).json()["id"]
    t = admin.get("/api/tickets").json()[0]
    assert t["device"] == "PC-1" and t["screenshot_id"] and t["device_info"]["hostname"] == "PC-1" and alerts(db, "ticket")
    admin.put(f"/api/tickets/{t['id']}", json={"title": t["title"], "status": "closed"})
    assert "បានបិទ" in pc.get("/agent/v1/commands").json()[0]["payload"]["text"]


# ---------- updates and database ----------
def test_update_check_against_a_real_repository(admin, db, tmp_path):
    import subprocess
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "x")
    git("tag", "v1.0.0")
    settings.put(db, "updates", {"repo_url": f"file://{tmp_path}"})
    db.commit()
    assert not updates.check(db)["update_available"]
    git("tag", "v99.10.0")
    git("tag", "v99.9.0")
    r = updates.check(db)
    assert r["update_available"] and r["latest"] == "v99.10.0"
    settings.put(db, "updates", {"repo_url": "--upload-pack=touch /tmp/x"})
    assert updates.check(db)["error"]


def test_migrations_up_and_down(tmp_path):
    from sqlalchemy import inspect, text
    from app.db import make_engine
    e = make_engine(f"sqlite:///{tmp_path}/m.db")
    migrate.upgrade(e, "0001")
    with e.begin() as c:
        c.execute(text("INSERT INTO devices (id, hostname, label, location, assigned_user, os, os_version, ip, mac, agent_version, key_hash, cert_fingerprint, revoked, isolated,"
                       " isolate_reason, auto_isolate_exempt, enforcing, enrolled_at) VALUES ('d1','OLD','','','','','','','','','','',0,0,'',0,0,'2026-01-01')"))
    assert migrate.upgrade(e).exists()  # took a backup first
    with e.connect() as c:
        assert c.execute(text("SELECT hostname, notes FROM devices")).one() == ("OLD", "")
    with e.begin() as c:
        c.execute(text("INSERT INTO usb_events (device_id, at, serial, name, action) VALUES ('d1','2026-01-01','S','n','blocked')"))
    migrate.downgrade(e, "0001")
    with e.connect() as c:
        assert c.execute(text("SELECT count(*) FROM usb_events")).scalar() == 1  # the rebuild kept child rows
    assert "notes" not in [c["name"] for c in inspect(e).get_columns("devices")]
    with e.begin() as c:
        c.execute(text("UPDATE alembic_version SET version_num='9999'"))
    with pytest.raises(SystemExit):
        migrate.upgrade(e)


def test_copy_to_another_database(admin, enroll, tmp_path):
    from sqlalchemy.orm import Session
    from app.db import engine, make_engine
    enroll("PC-1")
    e = make_engine(f"sqlite:///{tmp_path}/copy.db")
    assert migrate.copy_all(engine, e)["devices"] == 1
    with Session(e) as s:
        assert s.scalar(select(Device.hostname)) == "PC-1"
    with pytest.raises(SystemExit):
        migrate.copy_all(engine, e)


def test_oversight_consent_and_admin_alert(admin, enroll, db):
    """Consent makes the agent ask; admins are alerted when someone who is not an admin watches a machine."""
    pc = enroll("PC-1")
    o = login_as(admin, "operator")
    admin.put("/api/settings/oversight", json={"staff_notice": "consent", "alert_admin": True})
    last = lambda: db.scalars(select(Command).where(Command.device_id == pc.id, Command.type == "remote")).all()[-1]
    r = o.post(f"/api/devices/{pc.id}/remote", json={"kind": "screen", "reason": "help the user"})
    assert r.status_code == 200, r.text
    assert last().payload["ask"] is True and last().payload["notice"] == "consent"
    assert db.scalar(select(Alert).where(Alert.type == "oversight")) is not None

    # An admin's own session raises no alert, and "none" leaves asking to the remote setting.
    db.query(Alert).delete()
    db.commit()
    admin.put("/api/settings/remote", json={"ask_user": False})
    admin.put("/api/settings/oversight", json={"staff_notice": "none", "alert_admin": True})
    assert admin.post(f"/api/devices/{pc.id}/remote", json={"kind": "screen", "reason": "admin look"}).status_code == 200
    assert last().payload["ask"] is False and last().payload["notice"] == "none"
    assert db.scalar(select(Alert).where(Alert.type == "oversight")) is None
