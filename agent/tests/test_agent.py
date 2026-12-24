import json
import threading
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from crosslab_agent import commands, local, network, rules, store, texts, usb, watchdog
from crosslab_agent.inventory import parse_dmidecode

MON = datetime(2026, 1, 5, 12, 0)


def rule(pattern, action="block", kind="domain", days="0,1,2,3,4,5,6", start=None, end=None):
    return {"kind": kind, "pattern": pattern, "action": action, "days": days, "start": start, "end": end}


# ---------- rules ----------
def test_first_matching_rule_wins():
    marketing = [rule("facebook.com", "allow"), rule("facebook.com")]
    assert rules.decide(marketing, "domain", "m.facebook.com", MON) == "allow"
    assert rules.decide(marketing[1:], "domain", "m.facebook.com", MON) == "block"
    assert rules.decide(marketing, "domain", "notfacebook.com", MON) == "allow"


def test_hours_and_days():
    office = [rule("tiktok.com", days="0,1,2,3,4", start="08:00", end="17:00")]
    on = lambda at: rules.blocked_domains(office, at) == ["tiktok.com"]
    assert on(MON) and not on(MON.replace(hour=17)) and not on(MON + timedelta(days=5))
    night = [rule("tiktok.com", days="0", start="20:00", end="06:00")]
    assert rules.blocked_domains(night, MON.replace(hour=23)) and rules.blocked_domains(night, MON.replace(day=6, hour=5))
    assert not rules.blocked_domains(night, MON.replace(hour=5))


def test_app_names():
    r = [rule("steam", kind="app"), rule("roblox*", kind="app")]
    assert rules.decide(r, "app", "Steam.exe", MON) == "block" and rules.decide(r, "app", "RobloxPlayerBeta.exe", MON) == "block"
    assert rules.decide(r, "app", "steamed", MON) == "allow"


# ---------- hosts file ----------
def test_hosts_block_is_added_and_removed_cleanly():
    original = "127.0.0.1 localhost\n# my own line\n"
    blocked = network.render_hosts(original, ["tiktok.com"], ("10.0.0.5", "crosslab.lan"))
    assert blocked.startswith(original) and "0.0.0.0 www.tiktok.com" in blocked and "10.0.0.5 crosslab.lan" in blocked
    assert network.render_hosts(blocked, ["tiktok.com"], ("10.0.0.5", "crosslab.lan")) == blocked
    assert network.render_hosts(blocked, [], None) == original


def test_external_share():
    s = network.ExternalShare()
    s.working = True
    own = {"192.168.1.5"}
    s.count("192.168.1.5", "8.8.8.8", 300, own)
    s.count("192.168.1.5", "192.168.1.9", 100, own)
    s.count("8.8.8.8", "192.168.1.5", 9999, own)  # incoming does not count
    assert s.take() == 0.75


# ---------- USB ----------
def guard(enforce=True, works=True):
    out, plugged, calls = [], [], []

    def blocker(d):
        calls.append(("block", d["id"]))
        return works
    g = usb.UsbGuard(out.append, enforce, lambda: list(plugged), blocker, lambda d: calls.append(("unblock", d["id"])))
    return g, out, plugged, calls


def drive(serial, id="d1"):
    return {"id": id, "serial": serial, "name": "Kingston", "mounts": ["/m/" + id]}


def test_whitelist():
    g, out, plugged, calls = guard()
    policy = {"usb_whitelist": True, "usb_serials": ["GOOD"]}
    plugged += [drive("GOOD"), drive("BAD", "d2"), drive("", "d3")]
    assert g.step(policy) == ["/m/d1"]
    assert [(e["serial"], e["action"]) for e in out] == [("GOOD", "allowed"), ("BAD", "blocked"), ("", "blocked")]
    n = len(out)
    g.step(policy)
    assert len(out) == n                               # no repeated events
    assert calls.count(("block", "d2")) == 2           # but still mounted, so blocked again
    policy["usb_serials"].append("BAD")
    g.step(policy)
    assert ("unblock", "d2") in calls and out[-1]["action"] == "allowed"
    plugged.clear()
    g.step(policy)
    assert out[-1]["action"] == "removed"


def test_block_failure_is_reported_honestly():
    for g, out, plugged, calls in (guard(works=False), guard(enforce=False)):
        plugged.append(drive("BAD"))
        g.step({"usb_whitelist": True, "usb_serials": []})
        assert out[0]["action"] == "block_failed"
    assert calls == []  # observe-only machines are not touched


def test_copied_files_are_logged_once_with_final_size(tmp_path):
    out = []
    w = usb.FileWatcher(out.append)
    m = str(tmp_path)
    (tmp_path / "old.txt").write_text("already there")
    w.step([m])
    f = tmp_path / "salary.xlsx"
    f.write_bytes(b"1" * 10)
    w.step([m])
    f.write_bytes(b"1" * 5000)  # still copying
    w.step([m])
    assert out == []
    w.step([m])
    w.step([m])
    assert [(e["filename"], e["size"]) for e in out] == [("salary.xlsx", 5000)]


def test_ioreg_finds_disk_and_serial_behind_a_hub():
    disk = {"IORegistryEntryChildren": [{"Whole": True, "BSD Name": "disk4", "IORegistryEntryChildren": [{"Whole": False, "BSD Name": "disk4s1"}]}]}
    stick = {"USB Product Name": "DataTraveler", "idVendor": 1, "USB Serial Number": "SN1", "IORegistryEntryChildren": [disk]}
    hub = {"USB Product Name": "Hub", "idVendor": 2, "USB Serial Number": "HUB", "IORegistryEntryChildren": [stick]}
    mouse = {"USB Product Name": "Mouse", "idVendor": 3, "IORegistryEntryChildren": []}
    assert [(d["id"], d["serial"]) for d in usb.parse_ioreg([hub, stick, mouse])] == [("disk4", "SN1")]


def test_linux_usb_through_sysfs(tmp_path, monkeypatch):
    dev = tmp_path / "devices/pci/usb1/1-2"
    blk = dev / "1-2:1.0/host/block/sdb"
    blk.mkdir(parents=True)
    for k, v in {"idVendor": "0951", "serial": "SN9\n", "product": "DataTraveler\n", "authorized": "1"}.items():
        (dev / k).write_text(v)
    (tmp_path / "block").mkdir()
    (tmp_path / "block/sdb").symlink_to(blk)
    monkeypatch.setattr(usb, "SYS", tmp_path)
    monkeypatch.setattr(usb, "SYSTEM", "linux")
    d = usb._linux()[0]
    assert d["serial"] == "SN9" and d["name"] == "DataTraveler"
    assert usb.block(d) and (dev / "authorized").read_text() == "0"
    usb.unblock(d)
    assert (dev / "authorized").read_text() == "1"


def test_dmidecode():
    text = "Memory Device\n\tSize: 8 GB\n\tLocator: DIMM 0\n\tManufacturer: Samsung\n\tSerial Number: ABC\n\nMemory Device\n\tSize: No Module Installed\n"
    assert parse_dmidecode(text) == [{"size": 8 * 1024 ** 3, "serial": "ABC", "slot": "DIMM 0", "model": "Samsung"}]


# ---------- queue ----------
def test_queue_survives_restart_and_failed_sends(tmp_path):
    q = store.Queue(tmp_path / "q")
    q.add({"kind": "a"}, {"kind": "b"})

    def down(_):
        raise httpx.ConnectError("down")
    with pytest.raises(httpx.ConnectError):
        q.flush(down)
    sent = []
    again = store.Queue(tmp_path / "q")
    again.flush(sent.extend)
    assert [e["kind"] for e in sent] == ["a", "b"] and store.Queue(tmp_path / "q").items == []


# ---------- commands ----------
def test_script_output_exit_code_and_timeout():
    store.DATA.mkdir(parents=True, exist_ok=True)
    run = lambda content, timeout=20: commands.script({"shell": "auto", "content": content, "timeout": timeout})
    assert run("echo សួស្តី; exit 3") == (3, "សួស្តី\n")
    t = time.time()
    code, out = run("echo start; sleep 60", 1)
    assert code == -1 and "start" in out and "longer than" in out and time.time() - t < 10
    assert not list(store.DATA.glob("job-*"))


# ---------- local API ----------
@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(local, "PORT", 47699)
    events, tickets = [], []
    agent = SimpleNamespace(seat=SimpleNamespace(view=dict, required=False), policy={"tracking": True, "idle_minutes": 10, "log_file_transfers": True, "rules": [rule("tiktok.com")]}, wake=threading.Event(),
                            queue=SimpleNamespace(add=lambda *e: events.extend(e)), activity={}, events=events, tickets=tickets,
                            client=SimpleNamespace(post=lambda path, body: tickets.append(body) or {"id": 7}))
    agent.count_activity = lambda day, app, domain, s: agent.activity.__setitem__((app, domain), agent.activity.get((app, domain), 0) + s)
    a = local.LocalApi(agent)
    if not hasattr(api_state, "server"):
        a.start()
        api_state.server = a
    api_state.server.agent = agent
    api_state.server.__dict__.update(domain="", domain_at=0.0, last_sync=0.0, idle_since=None, outbox=[], drafts={})
    return api_state.server


api_state = SimpleNamespace()
URL = "http://127.0.0.1:47699"
EXT = {"Origin": "chrome-extension://abc"}


def test_websites_cannot_use_the_local_api(api):
    assert httpx.post(f"{URL}/ext/activity", json={}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert httpx.post(f"{URL}/ext/activity", json={}, headers={**EXT, "Host": "evil.example"}).status_code == 403
    assert httpx.post(f"{URL}/session/sync", json={}).status_code == 403


def test_extension_reports_and_gets_blocks(api):
    r = httpx.post(f"{URL}/ext/upload", json={"domain": "drive.google.com", "files": [{"name": "plan.pdf", "size": 9}]}, headers=EXT).json()
    assert r["blocked"] == ["tiktok.com"] and api.agent.events[0]["filename"] == "plan.pdf"


def test_activity_uses_the_website_only_for_browsers(api, monkeypatch):
    clock = [1_800_000_000.0]
    monkeypatch.setattr(local.time, "time", lambda: clock[0])
    api.extension("/ext/activity", {"domain": "www.youtube.com"})
    for app in ("chrome.exe", "chrome.exe", "EXCEL.EXE"):
        api.activity(app, 0, "sok")
        clock[0] += 5
    assert api.agent.activity == {("chrome.exe", "youtube.com"): 5, ("EXCEL.EXE", ""): 5}


def test_idle_period_is_recorded_when_the_person_returns(api, monkeypatch):
    clock = [datetime(2026, 1, 5, 12, 0).timestamp()]
    monkeypatch.setattr(local.time, "time", lambda: clock[0])
    monkeypatch.setattr(local, "datetime", type("D", (datetime,), {"now": classmethod(lambda c, tz=None: c.fromtimestamp(clock[0]))}))
    for idle in (0, 599, 700, 900, 0):
        api.activity("Word", idle, "sok")
        clock[0] += 5
    (e,) = api.agent.events
    assert e["kind"] == "idle" and e["day"] == "2026-01-05" and 700 <= e["seconds"] <= 720


def test_support_form(api):
    url = httpx.post(f"{URL}/session/draft", json={"image": "QUJD"}, headers={"X-CrossLab-Session": api.token}).json()["url"]
    assert "QUJD" in httpx.get(url).text
    r = httpx.post(url, data={"title": "ម៉ាស៊ីនបោះពុម្ពខូច", "priority": "high"})  # checkbox off
    assert "#7" in r.text and api.agent.tickets[0]["image"] is None and api.agent.tickets[0]["title"] == "ម៉ាស៊ីនបោះពុម្ពខូច"
    assert httpx.get(url).status_code == 404


# ---------- watchdog ----------
@pytest.fixture
def dog(monkeypatch):
    app = watchdog.APP
    app.mkdir(parents=True, exist_ok=True)
    for f in app.glob("*"):
        f.unlink()
    for f in (watchdog.GOOD, watchdog.PENDING, watchdog.TAMPER, watchdog.ALIVE):
        f.unlink(missing_ok=True)
    (app / "a.py").write_text("good")
    monkeypatch.setattr(watchdog.time, "sleep", lambda s: None)
    monkeypatch.setattr(watchdog, "INSTALLED", True)
    started = []

    class Proc:
        pid, code = 0, None

        def poll(self):
            return self.code
    monkeypatch.setattr(watchdog, "spawn", lambda role: started.append(Proc()) or started[-1])
    d = watchdog.Watchdog()
    d.start()
    d.started_list = started
    d.reports = lambda: [json.loads(x)["detail"] for x in watchdog.TAMPER.read_text().splitlines()] if watchdog.TAMPER.exists() else []
    return d


def test_killed_agent_comes_back(dog):
    dog.step()
    assert dog.reports() == []
    dog.proc.code = -9
    dog.step()
    assert len(dog.started_list) == 2 and "stopped" in dog.reports()[0]


def test_deleted_and_edited_files_are_restored(dog):
    (watchdog.APP / "a.py").unlink()
    dog.step()
    assert (watchdog.APP / "a.py").read_text() == "good" and "restored" in dog.reports()[0]
    (watchdog.APP / "a.py").write_text("evil")
    (watchdog.APP / "extra.py").write_text("evil")
    dog.step()
    assert (watchdog.APP / "a.py").read_text() == "good" and not (watchdog.APP / "extra.py").exists()


def new_version(text):
    import io, zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("crosslab_agent/a.py", text)
    return b.getvalue()


def test_working_update_is_kept(dog):
    watchdog.install_zip(new_version("v2"), pending=True)
    dog.proc.code = 42
    dog.step()
    watchdog.mark_good()
    dog.step()
    assert (watchdog.APP / "a.py").read_text() == "v2" and dog.reports() == []


def test_broken_update_is_undone(dog):
    watchdog.install_zip(new_version("broken"), pending=True)
    dog.proc.code = 42
    dog.step()
    for _ in range(3):
        dog.proc.code = 1
        dog.step()
    assert (watchdog.APP / "a.py").read_text() == "good" and "previous version" in dog.reports()[0]


# ---------- attacks ----------
def attacks(fill):
    out = []
    w = network.AttackWatch(out.append)
    fill(w)
    w.check()
    fill(w)
    w.check()  # within ten minutes: not reported again
    return [e["attack"] for e in out]


def test_attack_patterns():
    assert attacks(lambda w: [w.syn("10.0.0.1", p) for p in range(100)]) == ["port_scan"]
    assert attacks(lambda w: [w.syn(f"192.168.1.{i}", 445) for i in range(1, 120)]) == ["network_scan"]
    assert attacks(lambda w: [w.syn("8.8.8.8", 80) for _ in range(900)]) == ["flood"]


def test_ordinary_traffic_is_not_an_attack():
    assert attacks(lambda w: [w.syn(f"142.250.{i // 200}.{i % 200 + 1}", 443) for i in range(300)]) == []
    assert attacks(lambda w: [w.syn("192.168.1.5", p) for p in range(30)]) == []


# ---------- detailed history ----------
def watch(api, monkeypatch, policy, steps):
    api.agent.policy = {"tracking": True, "idle_minutes": 10, "rules": [], **policy}
    api.window = None
    clock = [1_800_000_000.0]
    monkeypatch.setattr(local.time, "time", lambda: clock[0])
    for app, title in steps:
        if app == "chrome.exe":
            api.extension("/ext/activity", {"domain": "github.com", "url": "https://github.com/a?token=SECRET#x"})
        api.activity(app, 0, "sok", title)
        clock[0] += 5
    api.close_window()
    return [{k: e[k] for k in ("app", "domain", "title", "url", "seconds")} for e in api.agent.events if e["kind"] == "window"]


STEPS = [("WINWORD.EXE", "Plan.docx"), ("WINWORD.EXE", "Plan.docx"), ("chrome.exe", "Repo"), ("chrome.exe", "Repo"), ("chrome.exe", "Repo")]


def test_history_is_off_by_default(api, monkeypatch):
    assert watch(api, monkeypatch, {}, STEPS) == []


def test_history_without_titles_or_addresses(api, monkeypatch):
    assert watch(api, monkeypatch, {"history": True}, STEPS) == [{"app": "WINWORD.EXE", "domain": "", "title": "", "url": "", "seconds": 10}, {"app": "chrome.exe", "domain": "github.com", "title": "", "url": "", "seconds": 10}]


def test_history_with_everything_leaves_out_queries_and_private_windows(api, monkeypatch):
    rows = watch(api, monkeypatch, {"history": True, "window_titles": True, "full_urls": True}, [*STEPS, ("chrome.exe", "Bank - Google Chrome (Incognito)"), ("chrome.exe", "Bank - Google Chrome (Incognito)")])
    assert rows[0]["title"] == "Plan.docx" and rows[1]["title"] == "Repo" and rows[1]["url"] == "https://github.com/a"
    assert "Bank" not in str(rows) and "SECRET" not in str(api.agent.events)


# ---------- clipboard ----------
def test_sensitive_text():
    from crosslab_agent.session import sensitive
    assert sensitive("pay 4111 1111 1111 1111 now", []) == ["Card number"]
    assert sensitive("order 4111 1111 1111 1112, phone 012 345 678, 0000000000000000", []) == []
    assert sensitive("-----BEGIN RSA PRIVATE KEY-----\nabc", []) == ["Private key"]
    assert sensitive("ឯកសារ សម្ងាត់ របស់ក្រុមហ៊ុន", ["សម្ងាត់", "salary"]) == ["សម្ងាត់"]


def test_clipboard_reports_once_and_never_the_text(monkeypatch):
    from crosslab_agent import session
    s, calls = session.Session(), []
    monkeypatch.setattr(s, "call", lambda path, body: calls.append(body) or {})
    monkeypatch.setattr(session, "clipboard_text", lambda: "4111 1111 1111 1111")
    s.check_clipboard([], "Excel")
    s.check_clipboard([], "Excel")
    assert calls == [{"what": "Card number", "app": "Excel", "size": 19}]


def test_people_are_told_once_about_new_monitoring(monkeypatch, tmp_path):
    from crosslab_agent import session
    said = []
    monkeypatch.setattr(session, "NOTICED", tmp_path / "notice.json")
    monkeypatch.setattr(session, "notify", lambda text, *a, **k: said.append(text))
    session.Session().announce(["titles"])
    session.Session().announce(["titles"])  # signed in again
    assert len(said) == 1 and "window titles" in said[0]
    session.Session().announce(["titles", "screenshots"])
    assert len(said) == 2 and "scheduled screenshots" in said[1] and "titles" not in said[1]


def test_scheduled_screenshot_only_while_someone_works(monkeypatch):
    from crosslab_agent import agent
    a = agent.Agent.__new__(agent.Agent)
    a.policy, a.next_shot = {"screenshot": {"minutes": 30, "start": None, "end": None}, "org_name": "X"}, 0.0
    a.local = SimpleNamespace(has_session=True, idle_seconds=0, outbox=[])
    clock = [1_800_000_000.0]
    monkeypatch.setattr(agent.time, "time", lambda: clock[0])
    a._periodic_screenshot()
    assert a.local.outbox == []
    clock[0] += 1801
    a.local.idle_seconds = 900
    a._periodic_screenshot()
    assert a.local.outbox == []
    a.local.idle_seconds = 0
    a._periodic_screenshot()
    a._periodic_screenshot()
    assert [x["command_id"] for x in a.local.outbox] == ["scheduled"]
    a.policy = {}
    clock[0] += 9999
    a._periodic_screenshot()
    assert len(a.local.outbox) == 1


# ---------- Linux distributions ----------
@pytest.mark.parametrize("tool, want", [("apt-get", ["apt-get", "install", "-y", "htop"]), ("dnf", ["dnf", "install", "-y", "htop"]), ("zypper", ["zypper", "--non-interactive", "install", "htop"]),
                                        ("pacman", ["pacman", "-Syu", "--noconfirm", "--needed", "htop"]), ("apk", ["apk", "add", "htop"])])
def test_package_manager_of_each_distribution(monkeypatch, tool, want):
    ran = []
    monkeypatch.setattr(commands.shutil, "which", lambda x: x if x == tool else None)
    monkeypatch.setattr(commands, "_exec", lambda cmd, timeout, env=None: ran.append(cmd) or (0, ""))
    assert commands._linux_packages("install", "htop", 60)[0] == 0 and ran[-1] == want
    commands._linux_packages("all", None, 60)
    assert None not in ran[-1] and ran[-1][0] == tool


# ---------- languages ----------
def test_english_texts_match_the_server():
    from pathlib import Path
    server = Path(__file__).resolve().parents[2] / "server/app/langs/en/agent.json"
    assert json.loads(server.read_text(encoding="utf-8")) == texts.EN


def test_messages_show_the_chosen_language_and_english():
    zh = {"app_blocked": "{app}：不允许"}
    assert texts.both(zh, "app_blocked", app="Steam").splitlines() == ["Steam：不允许", "Steam: this app is not allowed at this time."]
    assert texts.both(None, "released") == texts.EN["released"]


def test_support_form_in_the_chosen_language(api):
    api.agent.policy = {**api.agent.policy, "texts": {"form_problem": "ບັນຫາ<b>"}}
    page = httpx.get(httpx.post(f"{URL}/session/draft", json={"image": None}, headers={"X-CrossLab-Session": api.token}).json()["url"]).text
    assert "ບັນຫາ&lt;b&gt; / Problem" in page and "[[" not in page


# ---------- remote control ----------
def test_mouse_and_keys_are_played_back_and_released():
    from crosslab_agent.desktop import Hands
    did = []
    system = type("S", (), {n: (lambda self, *a, n=n: did.append((n, *a))) for n in ("move", "button", "wheel", "key", "text")})()
    camera = SimpleNamespace(point=lambda x, y: (int(x * 1000), int(y * 100)))
    h = Hands(camera, system)
    key = lambda k, down: {"t": "key", "k": k, "down": down}
    h.play([{"t": "text", "d": "សួស្តី 你好"}, {"t": "mouse", "a": "down", "x": 0.5, "y": 0.5, "b": 0}, {"t": "mouse", "a": "up", "x": 0.5, "y": 0.5, "b": 0}, key("ខ", True), key("ខ", False), key("Enter", True), key("Enter", False),
            key("Control", True), key("c", True), key("c", False), {"t": "key", "k": "Unknown", "down": True}, {"nonsense": 1}, {"t": "mouse", "a": "down", "x": 0, "y": 0, "b": 2}])
    assert did == [("text", "សួស្តី 你好"), ("button", 500, 50, 0, True), ("button", 500, 50, 0, False), ("text", "ខ"), ("key", "Enter", True), ("key", "Enter", False), ("key", "Control", True), ("key", "c", True), ("key", "c", False), ("button", 0, 0, 2, True)]
    did.clear()
    h.release()  # the line broke while Ctrl and a button were held
    assert did == [("key", "Control", False), ("button", 0, 0, 2, False)]


def test_camera_sends_only_changes(monkeypatch):
    from PIL import Image
    from crosslab_agent.desktop import Camera
    c = Camera()
    shown = [Image.new("RGB", (3200, 1800), "red")]
    monkeypatch.setattr(c, "picture", lambda monitor: shown[0].copy())
    assert c.take(0).startswith(b"\xff\xd8\xff") and c.take(0) is None
    shown[0] = Image.new("RGB", (3200, 1800), "blue")
    assert c.take(0)


def test_nobody_watches_without_consent(monkeypatch):
    from crosslab_agent import session
    s, sent = session.Session(), []
    monkeypatch.setattr(s, "call", lambda path, body: sent.append(body) or {"go": False, "input": [], "monitor": 0})
    monkeypatch.setattr(session, "notify", lambda *a, **k: None)
    monkeypatch.setattr(session.desktop, "Camera", lambda: pytest.fail("took a picture without consent"))
    for answer, state in ((False, "denied"), (None, "cannot_ask")):
        monkeypatch.setattr(session.desktop, "ask", lambda *a, **k: answer)
        s.remote_screen({"by": "boss", "reason": "x", "ask": True})
        assert sent.pop() == {"state": state}


def test_the_person_can_end_the_session(monkeypatch):
    from crosslab_agent import session
    s, sent = session.Session(), []

    def call(path, body):
        sent.append(body)
        s.end_remote()
        return {"go": True, "input": [], "monitor": 0}
    monkeypatch.setattr(s, "call", call)
    monkeypatch.setattr(session, "notify", lambda *a, **k: None)
    monkeypatch.setattr(session.desktop, "ask", lambda *a, **k: True)
    monkeypatch.setattr(session.desktop, "Camera", lambda: SimpleNamespace(take=lambda m: b"x", monitors=1))
    s.remote_screen({"by": "boss", "reason": "x", "ask": True})
    assert sent[0]["state"] == "accepted" and sent[-1] == {"state": "stopped"} and s.watched_by == ""


# ---------- signing in ----------
@pytest.fixture
def seat(monkeypatch):
    from crosslab_agent import signin
    signin.STATE.unlink(missing_ok=True)
    clock, sent, replies, told = [1000.0], [], {}, []
    monkeypatch.setattr(signin.time, "monotonic", lambda: clock[0])

    def post(path, body):
        action = path.rsplit("/", 1)[1]
        sent.append((action, body))
        r = replies.get(action, {"ok": True})
        if r is None:
            raise httpx.ConnectError("down")
        return r
    a = SimpleNamespace(policy={"signin": {"required": True, "offline": "open"}}, enforce=True, client=SimpleNamespace(post=post), local=SimpleNamespace(has_session=True), tell_user=lambda k, **v: told.append((k, v)))
    s = signin.SignIn(a)
    s.fresh = False
    s.clock, s.sent, s.replies, s.told, s.make = clock, sent, replies, told, lambda: signin.SignIn(a)

    def on(remaining=3600, **k):
        replies["sync"] = {"user": "Sok", "username": "sok", "remaining": remaining, "request": None, **k}
        replies["login"] = {"ok": True, "state": replies["sync"]}
    s.on = on

    def wait(seconds, step=5):
        for _ in range(seconds // step):
            clock[0] += step
            if replies.get("sync") and replies["sync"].get("remaining") is not None and s.person:
                replies["sync"]["remaining"] -= step
            s.tick()
    s.wait = wait
    return s


def test_locked_until_someone_signs_in(seat):
    seat.replies["sync"] = {"user": None, "why": ""}
    seat.tick()
    assert seat.locked
    seat.replies["login"] = {"ok": False, "code": "too_early", "at": "08:00"}
    assert seat.do("login", {"username": "sok", "password": "x"}) == {"ok": False, "code": "too_early", "at": "08:00"} and seat.locked
    seat.on(720)
    assert seat.do("login", {"username": "sok", "password": "x"})["ok"] and not seat.locked
    seat.wait(660)
    assert [v["n"] for k, v in seat.told if k == "time_left"] == [10, 5, 1]
    assert 600 <= sum(b["seconds"] for a, b in seat.sent if a == "sync") <= 660
    seat.replies["sync"] = {"user": None, "why": "used_up"}
    seat.wait(60)
    assert seat.locked and seat.view()["why"] == "used_up"


def test_time_goes_on_without_the_server_and_ends(seat):
    seat.on(300)
    seat.do("login", {"username": "sok"})
    seat.replies["sync"] = None
    seat.wait(200)
    assert seat.person and 95 <= seat.left <= 105 and seat.unsent >= 195
    seat.wait(120)
    assert not seat.person
    assert seat.offline and not seat.locked  # "open": nobody could sign in now
    seat.agent.policy["signin"]["offline"] = "locked"
    assert seat.locked


def test_an_approved_request_is_told_and_warns_again(seat):
    seat.on(400, request={"id": 1, "status": "pending", "minutes": 30})
    seat.do("login", {"username": "sok"})
    seat.wait(20)
    seat.on(2100, request={"id": 1, "status": "approved", "minutes": 30})
    seat.sync()
    assert ("time_approved", {"n": 30}) in seat.told and not seat.warned
    seat.wait(1600)
    assert [v["n"] for k, v in seat.told if k == "time_left"].count(10) == 1


def test_restart_of_agent_keeps_the_person_but_restart_of_machine_does_not(seat, monkeypatch):
    from crosslab_agent import signin
    seat.on()
    seat.do("login", {"username": "sok"})
    seat.wait(30)
    again = seat.make()
    assert again.person["username"] == "sok" and not again.fresh
    monkeypatch.setattr(signin.psutil, "boot_time", lambda: time.time() + 9999)
    after = seat.make()
    assert after.person is None and after.fresh
    seat.replies["sync"] = {"user": None, "why": ""}
    after.tick()
    assert ("logout", {}) in seat.sent and after.locked


def test_leaving_the_desktop_signs_out_and_observe_only_never_locks(seat):
    seat.on()
    seat.do("login", {"username": "sok"})
    seat.agent.local.has_session = False
    seat.wait(60)
    assert seat.person
    seat.wait(60)
    assert not seat.person and seat.sent[-1][0] == "logout" or any(a == "logout" for a, _ in seat.sent)
    seat.agent.enforce = False
    assert not seat.locked


# ---------- program icons ----------
def test_where_windows_keeps_an_icon():
    from crosslab_agent.icons import split_windows
    assert split_windows(r'"C:\Program Files\App\app.exe",0') == (r"C:\Program Files\App\app.exe", 0)
    assert split_windows(r"C:\Program Files (x86)\App, Inc\app.exe,-101") == (r"C:\Program Files (x86)\App, Inc\app.exe", -101)
    assert split_windows(r"C:\App\app.ico") == (r"C:\App\app.ico", 0) and split_windows("") == ("", 0)


def test_linux_icons_from_the_menu(tmp_path, monkeypatch):
    from PIL import Image
    from crosslab_agent import icons
    (tmp_path / "applications").mkdir()
    (tmp_path / "applications/org.gnome.Calculator.desktop").write_text("[Desktop Entry]\nName=Calculator\nExec=env X=1 /usr/bin/gnome-calculator %U\nIcon=calc\n[Desktop Action new]\nName=Wrong\nIcon=wrong\n")
    f = tmp_path / "icons/hicolor/128x128/apps/calc.png"
    f.parent.mkdir(parents=True)
    Image.new("RGB", (128, 128), "red").save(f)
    monkeypatch.setattr(icons, "SHARES", [tmp_path])
    got = icons._linux({"gnome-calculator": "", "libc6": ""})
    assert list(got) == ["gnome-calculator"] and Image.open(__import__("io").BytesIO(got["gnome-calculator"])).size == (64, 64)


def test_a_failing_icon_does_not_stop_the_inventory(monkeypatch):
    from crosslab_agent import agent
    a = agent.Agent.__new__(agent.Agent)
    monkeypatch.setattr(agent.icons, "collect", lambda w: 1 / 0)
    a._icons({"App": "/x"})


def test_tray_app_restarts_after_an_agent_update(monkeypatch):
    from crosslab_agent import session
    class Stop(Exception): pass
    def stop(*a): raise Stop
    s, versions = session.Session(), ["1.0", None]
    monkeypatch.setattr(session, "notify", lambda *a, **k: None)
    monkeypatch.setattr(session, "idle_seconds", lambda: 0)
    monkeypatch.setattr(session.time, "sleep", stop)
    again = []
    monkeypatch.setattr(s, "start_again", lambda: again.append(1))
    for v, n in ((session.VERSION, 0), ("0.0.1", 1)):
        monkeypatch.setattr(s, "call", lambda path, body: {"version": v, "do": [], "tracking": False, "org": "X"})
        with pytest.raises(Stop):
            s.loop()
        assert len(again) == n
