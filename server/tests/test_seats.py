"""Computer users: time, passwords, requests."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import AuditLog, ComputerUser, SeatSession, TimeRequest
from app.services import bot, seats
from .test_server import alerts, login_as

PW = "first-password"
NOON = datetime(2026, 1, 5, 12, 0)  # a Monday


@pytest.fixture
def clock(monkeypatch):
    """The local time, which the tests can move. The server runs on UTC, 7 hours behind Phnom Penh."""
    c = type("Clock", (), {"at": NOON})()
    utc = lambda: c.at - timedelta(hours=7)
    monkeypatch.setattr(seats, "now", utc)
    c.forward = lambda **k: setattr(c, "at", c.at + timedelta(**k))
    return c


@pytest.fixture
def user(admin):
    def make(name="sok", **k):
        r = admin.post("/api/computer-users", json={"username": name, "password": PW, "must_change": False, **k})
        assert r.status_code == 200, r.text
        return r.json()["id"]
    return make


def act(pc, action, **k):
    r = pc.post(f"/agent/v1/seat/{action}", json=k)
    assert r.status_code == 200, r.text
    return r.json()


login = lambda pc, name="sok", pw=PW: act(pc, "login", username=name, password=pw)


def test_daily_minutes_run_out_and_a_request_gives_more(admin, enroll, user, clock, db):
    pc = enroll("PC-1")
    user(minutes_per_day=60, full_name="សុខ")
    r = login(pc)
    assert r["ok"] and r["state"]["remaining"] == 3600 and r["state"]["user"] == "សុខ"
    clock.forward(minutes=50)
    assert act(pc, "sync", seconds=3000)["remaining"] == 600
    assert act(pc, "request", minutes=30, reason="ត្រូវបញ្ចប់ការងារ")["ok"]
    assert act(pc, "request", minutes=30)["code"] == "already_asked"
    assert alerts(db, "time_request") and admin.get("/api/overview").json()["time_requests"] == 1
    clock.forward(minutes=11)
    s = act(pc, "sync", seconds=660)
    assert s["user"] is None and s["why"] == "used_up" and login(pc)["code"] == "used_up"
    (q,) = admin.get("/api/time-requests").json()
    assert q["user"] == "សុខ" and q["reason"] == "ត្រូវបញ្ចប់ការងារ"
    assert admin.post(f"/api/time-requests/{q['id']}", json={"minutes": 20}).status_code == 200
    assert admin.post(f"/api/time-requests/{q['id']}", json={"minutes": 20}).status_code == 409
    assert login(pc)["state"]["remaining"] == 19 * 60  # 60 + 20 - 61
    assert not alerts(db, "time_request")
    clock.forward(days=1)
    act(pc, "logout")
    assert login(pc)["state"]["remaining"] == 3600  # a new day


def test_a_machine_cannot_claim_more_time_than_passed(enroll, user, clock):
    pc = enroll("PC-1")
    user(minutes_per_day=60)
    login(pc)
    clock.forward(minutes=1)
    assert act(pc, "sync", seconds=99999)["remaining"] == 3600 - 65


def test_hours_and_days(admin, enroll, user, clock, db):
    pc = enroll("PC-1")
    id = user(days="0,1,2,3,4", start_time="08:00", end_time="17:00")
    clock.at = NOON.replace(hour=7)
    r = login(pc)
    assert r["code"] == "too_early" and r["at"] == "08:00"
    clock.at = NOON.replace(hour=16, minute=30)
    assert login(pc)["state"]["remaining"] == 1800
    clock.at = NOON.replace(hour=17)
    assert act(pc, "sync", seconds=1800)["why"] == "hours_over"
    # More time also moves the closing hour, even when it is given later.
    clock.at = NOON.replace(hour=18)
    assert admin.post(f"/api/computer-users/{id}/time", json={"minutes": 45}).status_code == 200
    assert login(pc)["state"]["remaining"] == 45 * 60
    clock.at = NOON + timedelta(days=5)  # Saturday
    act(pc, "logout")
    assert login(pc)["code"] == "not_today"
    assert admin.put(f"/api/computer-users/{id}", json={"username": "sok", "start_time": "17:00", "end_time": "08:00"}).status_code == 422


def test_past_midnight_the_new_day_counts(enroll, user, clock, db):
    pc = enroll("PC-1")
    user(minutes_per_day=60)
    clock.at = NOON.replace(hour=23, minute=50)
    login(pc)
    clock.forward(minutes=20)
    assert act(pc, "sync", seconds=1200)["remaining"] == 3600
    assert [s.day for s in db.scalars(select(SeatSession).order_by(SeatSession.id))] == ["2026-01-05", "2026-01-06"]


def test_passwords(admin, enroll, user, clock, db):
    pc = enroll("PC-1")
    admin.post("/api/computer-users", json={"username": "Dara", "password": PW})
    assert login(pc, "dara")["code"] == "must_change"
    change = lambda **k: act(pc, "password", **k)
    assert change(username="dara", password=PW, new="short")["code"] == "weak_password"
    assert change(username="dara", password=PW, new=PW)["code"] == "weak_password"
    assert change(username="dara", password="wrong", new="my-own-secret")["code"] == "wrong"
    assert change(username="dara", password=PW, new="my-own-secret")["ok"]
    assert login(pc, "DARA", "my-own-secret")["ok"]
    assert change(password="guess", new="another-secret")["code"] == "wrong"  # signed in, but the old one is still needed
    assert change(password="my-own-secret", new="another-secret")["ok"]
    for _ in range(5):
        login(pc, "dara", "nope")
    assert login(pc, "dara", "another-secret")["code"] == "locked_out"
    clock.forward(minutes=16)
    assert login(pc, "dara", "another-secret")["ok"]
    assert login(pc, "nobody", "x")["code"] == "wrong"
    text = admin.get("/api/audit").text + admin.get("/api/computer-users").text
    assert "secret" not in text and PW not in text and "password_hash" not in text


def test_one_seat_per_person_and_sign_out_from_it(admin, enroll, user, clock):
    a, b = enroll("A"), enroll("B")
    id = user()
    login(a)
    login(b)
    assert act(a, "sync")["why"] == "elsewhere" and act(b, "sync")["user"]
    assert admin.get("/api/computer-users").json()["users"][0]["device"] == "B"
    admin.post(f"/api/computer-users/{id}/sign-out")
    assert act(b, "sync")["why"] == "by_it"
    admin.put(f"/api/computer-users/{id}", json={"username": "sok", "is_active": False})
    assert login(b)["code"] == "disabled"
    assert act(b, "request", username="sok", password=PW, minutes=10)["code"] == "disabled"


def test_policy_roles_and_bot(admin, enroll, user, clock, db):
    dept = admin.post("/api/departments", json={"name": "Lab"}).json()["id"]
    pc, other = enroll("PC-1", department_id=dept), enroll("PC-2")
    required = lambda c: c.get("/agent/v1/policy").json()["signin"]["required"]
    assert not required(pc)
    assert admin.put("/api/settings/signin", json={"enabled": True, "department_id": dept}).status_code == 409  # nobody could sign in
    user(minutes_per_day=1)
    assert admin.put("/api/settings/signin", json={"enabled": True, "department_id": dept}).status_code == 200
    assert required(pc) and not required(other)
    act(pc, "request", username="sok", password=PW, minutes=15, reason="x")
    o, v = login_as(admin, "operator"), login_as(admin, "viewer")
    assert v.post("/api/time-requests/1", json={"minutes": 5}).status_code == 403 and o.post("/api/computer-users", json={"username": "zz", "password": PW}).status_code == 403
    n = db.scalar(select(TimeRequest.id))
    assert "sok" in bot.handle(db, "/requests", "t") and "Usage" in bot.handle(db, "/approve x", "t")
    assert "15 minutes" in bot.handle(db, f"/approve {n}", "t") and "already" in bot.handle(db, f"/deny {n}", "t")
    assert db.scalar(select(AuditLog).where(AuditLog.action == "bot.approve"))
    id = db.scalar(select(ComputerUser.id))
    assert admin.delete(f"/api/computer-users/{id}").status_code == 200 and admin.get("/api/time-requests").json() == []


def test_lock_and_people_per_machine(admin, enroll, user, clock, db):
    a, b = enroll("A"), enroll("B")
    set_ = lambda *ids, **k: admin.post("/api/seating", json={"device_ids": list(ids), **k})
    required = lambda c: c.get("/agent/v1/policy").json()["signin"]["required"]
    row = lambda c: next(d for d in admin.get("/api/devices").json() if d["id"] == c.id)
    assert set_(a.id, signin_mode="on").status_code == 409 and not required(a)
    sok, dara = user(full_name="សុខ"), user("dara")
    assert set_(a.id, signin_mode="on").json() == {"changed": 1} and required(a) and not required(b)
    admin.put("/api/settings/signin", json={"enabled": True})
    set_(b.id, signin_mode="off")
    assert required(a) and not required(b)
    assert set_(a.id, b.id, user_ids=[sok]).json() == {"changed": 2}
    assert row(a)["assigned"] == [{"id": sok, "name": "សុខ"}] and row(a)["signin_mode"] == "on" and row(a)["signin"]
    assert login(a, "dara")["code"] == "not_here" and login(a)["ok"]
    a.post("/agent/v1/heartbeat", json={"os_user": "student", "enforcing": True})
    b.post("/agent/v1/heartbeat", json={"os_user": "student", "enforcing": True})
    assert row(a)["person"] == "សុខ" and row(b)["person"] == "student"
    set_(a.id, user_ids=[dara])  # someone else's machine now
    assert act(a, "sync")["why"] == "not_here" and row(a)["person"] == ""
    set_(a.id, only_assigned=False)
    assert login(a)["ok"] and row(a)["assigned"][0]["name"] == "dara"
    admin.put(f"/api/computer-users/{dara}", json={"username": "dara", "is_active": False})
    assert set_(a.id, only_assigned=True).status_code == 409 and not row(a)["only_assigned"]
    assert set_(a.id, user_ids=[999]).status_code == 422 and set_("nope", signin_mode="on").status_code == 422
    assert login_as(admin, "operator").post("/api/seating", json={"device_ids": [a.id], "signin_mode": "off"}).status_code == 403
    admin.delete(f"/api/computer-users/{dara}")
    assert row(a)["assigned"] == []


def test_only_the_assigned_apps(admin, enroll, user, db):
    pc = enroll("PC-1")
    limit = lambda: pc.get("/agent/v1/policy").json()["only_apps"]
    sok, dara = user(apps_only=True, apps=["Microsoft Word", " acad ", "ACAD"]), user("dara", apps_only=True, apps=["Google Chrome"])
    free = user("free")
    assert limit() is None  # nobody is known to sit there
    seat = lambda *ids, **k: admin.post("/api/seating", json={"device_ids": [admin.get("/api/devices").json()[0]["id"]], "user_ids": list(ids), **k})
    seat(sok)
    assert limit() == {"names": ["acad", "microsoft word", "winword"], "show": ["ACAD", "Microsoft Word"]}
    seat(sok, dara)
    assert limit()["show"] == ["ACAD", "Google Chrome", "Microsoft Word"]
    seat(sok, free)
    assert limit() is None
    seat(sok, dara, signin_mode="on")
    assert limit() is None  # the sign-in screen is up
    assert login(pc, "dara")["ok"]
    assert limit()["show"] == ["Google Chrome"]
    admin.put(f"/api/computer-users/{dara}", json={"username": "dara", "apps": ["VLC"]})
    assert limit() is None and admin.get("/api/computer-users").json()["users"][0]["apps"] == ["VLC"]
    for bad in ({"apps": []}, {"apps": [" "]}, {"apps": ["*"]}, {"apps": ["x" * 121]}):
        assert admin.put(f"/api/computer-users/{dara}", json={"username": "dara", "apps_only": True, **bad}).status_code == 422
    c = admin.get("/api/app-choices").json()
    assert "Google Chrome" in c["catalog"] and c["seen"] == []
