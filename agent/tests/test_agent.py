import json
import threading
import time
from pathlib import Path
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
    agent = SimpleNamespace(limited=False, close_others=lambda pids: None, seat=SimpleNamespace(view=dict, required=False), policy={"tracking": True, "idle_minutes": 10, "log_file_transfers": True, "rules": [rule("tiktok.com")]}, wake=threading.Event(),
                            queue=SimpleNamespace(add=lambda *e: events.extend(e)), activity={}, events=events, tickets=tickets,
                            client=SimpleNamespace(post=lambda path, body: tickets.append(body) or {"id": 7}))
    agent.count_activity = lambda day, app, domain, s: agent.activity.__setitem__((app, domain), agent.activity.get((app, domain), 0) + s)
    a = local.LocalApi(agent)
    if not hasattr(api_state, "server"):
        a.start()
        api_state.server = a
    api_state.server.agent = agent
    api_state.server.__dict__.update(domain="", domain_at=0.0, last_sync=0.0, idle_since=None, outbox=[], drafts={}, languages=local.Languages(agent))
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
    a = SimpleNamespace(policy={"signin": {"required": True, "offline": "open"}}, enforce=True, client=SimpleNamespace(post=post), local=SimpleNamespace(has_session=True), tell_user=lambda k, **v: told.append((k, v)), wake=threading.Event())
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


# ---------- what stopped the agent on a slow Windows machine ----------
def test_windows_file_in_use_is_tried_again(tmp_path, monkeypatch):
    from crosslab_agent import store
    monkeypatch.setattr(store, "SYSTEM", "windows")
    monkeypatch.setattr(store.time, "sleep", lambda s: None)
    real, tries = store.os.replace, []

    def busy(a, b):
        tries.append(1)
        if len(tries) < 4:
            raise PermissionError(5, "Access is denied")
        real(a, b)
    monkeypatch.setattr(store.os, "replace", busy)
    store.write(tmp_path / "x", "hi")
    assert (tmp_path / "x").read_text() == "hi" and len(tries) == 4


def test_slow_powershell_is_no_answer(monkeypatch):
    import subprocess
    from crosslab_agent import store

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("powershell", 60)
    monkeypatch.setattr(store, "run", slow)
    assert store.powershell("x") is None


def test_heartbeat_does_not_wait_for_slow_readings(monkeypatch):
    import threading
    from crosslab_agent import inventory
    gate = threading.Event()
    monkeypatch.setattr(inventory, "battery_health", lambda: gate.wait(5) and 88)
    m = inventory.Metrics()
    t = time.time()
    assert m.read()[0]["battery_health"] is None and time.time() - t < 2
    gate.set()
    for _ in range(50):
        if m.read()[0]["battery_health"] == 88:
            break
        time.sleep(0.05)
    assert m.read()[0]["battery_health"] == 88


def test_unexpected_error_does_not_end_the_agent(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import threading
    from crosslab_agent import agent
    a = agent.Agent.__new__(agent.Agent)
    a.stop, a.wake, a.enforce, a.exit_code, a.period, calls = threading.Event(), threading.Event(), False, 0, 60, []
    a.local = SimpleNamespace(start=lambda: None)
    a.pool = SimpleNamespace(shutdown=lambda **k: None)
    a._forever = lambda fn: None
    a.client, a.failures, a.next_beat = SimpleNamespace(server="https://x"), 0, 0.0
    a.finder = SimpleNamespace(loop=lambda: None, listen=lambda: None)
    monkeypatch.setattr(agent, "is_admin", lambda: False)
    monkeypatch.setattr(agent, "ALIVE", tmp_path / "alive")

    def sync(full):
        calls.append(1)
        a.wake.set()
        if len(calls) == 3:
            a.stop.set()
        raise RuntimeError("bad reading")
    a.sync = sync
    assert a.run() == 0 and len(calls) == 3


def test_tray_app_is_started_when_missing_on_windows(monkeypatch):
    from types import SimpleNamespace
    from crosslab_agent import agent, service
    a, now, started = agent.Agent.__new__(agent.Agent), [1000.0], []
    a.no_tray_since, a.tray_wait, a.enforce, a.only = 0.0, 20, True, (None, 0.0)
    a.seat, a.local = SimpleNamespace(required=False), SimpleNamespace(has_session=False)
    people = [1]
    monkeypatch.setattr(agent, "SYSTEM", "windows")
    monkeypatch.setattr(agent.psutil, "users", lambda: people)
    monkeypatch.setattr(agent.time, "time", lambda: now[0])
    monkeypatch.setattr(service, "start_session", lambda: started.append(now[0]))
    for _ in range(40):
        a._keep_tray()
        now[0] += 5
    assert started[0] <= 1030 and len(started) == 3  # less and less often
    a.local.has_session = True
    a._keep_tray()
    assert a.tray_wait == 20
    a.local.has_session, people[:] = False, []
    now[0] += 500
    a._keep_tray(), a._keep_tray()
    assert len(started) == 3  # nobody is signed in to Windows


def test_windows_usb_list_is_made_only_when_needed(monkeypatch):
    now, signs, asked, answer = [1000.0], [(1, (), ())], [], [[{"id": "pnp:1", "serial": "S", "name": "Stick", "mounts": "E:\\"}]]
    monkeypatch.setattr(usb.time, "time", lambda: now[0])
    w = usb.WindowsLister(lambda: signs[0], lambda: asked.append(now[0]) or answer[0])
    for _ in range(100):  # five minutes
        assert w()[0]["mounts"] == ["E:\\"]
        now[0] += 3
    assert len(asked) == 1
    signs[0], answer[0] = (3, (), ()), None  # something changed, but PowerShell runs out of time
    for _ in range(100):
        assert w()[0]["id"] == "pnp:1"  # not reported as unplugged
        now[0] += 3
    assert 2 <= len(asked) - 1 <= 4
    answer[0], now[0] = [], now[0] + 600
    assert w() == []


# ---------- desktop installers ----------
def _setup_app():
    import importlib.util
    spec = importlib.util.spec_from_file_location("setup_app", Path(__file__).resolve().parents[2] / "packaging/setup_app.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_connection_code():
    s, ca = _setup_app(), "ab" * 32
    want = {"server": "https://10.0.0.5:8443", "token": "T-_1", "ca": ca}
    assert s.parse(f"--server https://10.0.0.5:8443 --token T-_1 --ca {ca}") == want
    assert s.parse(f"  sudo python3 install.py --server https://10.0.0.5:8443\n --token 'T-_1' --ca={ca} --no-enforce \n") == want
    for bad in ("", "hello", f"--server http://x --token a --ca {ca}", "--server https://x --token a --ca 12", f"--server https://x --ca {ca}"):
        assert s.parse(bad) is None
    cmd = s.command(want, True)
    assert cmd[-1] == "--no-enforce" and cmd[cmd.index("--token") + 1] == "T-_1"


def test_runtime_is_copied_once(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("install", Path(__file__).resolve().parents[1] / "install.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    src, dst = tmp_path / "python", tmp_path / "home/runtime"
    src.mkdir(), dst.parent.mkdir()
    (src / "runtime-id").write_text("1"), (src / "x").write_text("a")
    assert m.copy_runtime(src, src) == src
    assert m.copy_runtime(src, dst) == dst and (dst / "x").read_text() == "a"
    (dst / "x").write_text("same version stays")
    m.copy_runtime(src, dst)
    assert (dst / "x").read_text() == "same version stays"
    (src / "runtime-id").write_text("2")
    m.copy_runtime(src, dst)
    assert (dst / "x").read_text() == "a" and [p.name for p in dst.parent.iterdir()] == ["runtime"]


# ---------- finding the server again ----------
def _ca():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
            .not_valid_before(datetime(2020, 1, 1)).not_valid_after(datetime(2040, 1, 1)).sign(key, hashes.SHA256()))
    return key, cert.public_bytes(serialization.Encoding.PEM)


def _call(key, servers):
    import base64
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    body = json.dumps({"servers": servers}).encode()
    return b"\n".join([b"CROSSLAB1", base64.b64encode(body), base64.b64encode(key.sign(b"crosslab-call:" + body, ec.ECDSA(hashes.SHA256())))])


def test_only_our_server_is_listened_to():
    from crosslab_agent import find
    (key, pem), (stranger, _) = _ca(), _ca()
    good = _call(key, ["https://10.0.0.9:8443", "http://10.0.0.9", 5])
    assert find.read_call(good, pem) == ["https://10.0.0.9:8443"]
    for bad in (_call(stranger, ["https://10.0.0.9"]), good[:-9], good.replace(b"CROSSLAB1", b"X"), b"", b"\n\n", b"\xff" * 300):
        assert find.read_call(bad, pem) == []


def test_which_addresses_are_tried():
    from crosslab_agent import find
    got = find.candidates({("10.1.0.7", "10.1.0.0/24")}, "192.168.1.5")
    assert len(got) == 253 + 254 and "10.1.0.7" not in got and "192.168.1.5" in got
    assert find.candidates({("10.1.0.7", "10.1.0.0/24")}, "8.8.8.8") == find.candidates({("10.1.0.7", "10.1.0.0/24")}, "crosslab.example.com")
    assert find.candidates(frozenset(), "") == []


class FakeClient:
    def __init__(self, alive):
        self.server, self.alive, self.asked = "https://10.0.0.5:8443", alive, []
        self.endpoint = ("10.0.0.5", 8443)

    def answers(self, server):
        self.asked.append(server)
        return server in self.alive

    def move(self, server):
        self.server = server


def _finder(monkeypatch, alive=(), **policy):
    from crosslab_agent import find
    a = SimpleNamespace(client=FakeClient(alive), policy=policy, enforce=True, failures=0, unknown=False, next_ask=99, stop=threading.Event(), server_ip="10.0.0.5", firewall=threading.RLock(), retried=0,
                        share=SimpleNamespace(watch=network.AttackWatch(lambda e: None)))
    a.stop.set()  # no waiting in tests
    a.came_back = lambda: setattr(a, "retried", a.retried + 1)
    f = find.Finder(a)
    f.called.wait = lambda t: f.called.is_set()
    monkeypatch.setattr(find, "own_networks", lambda: frozenset({("10.1.0.7", "10.1.0.0/24")}))
    monkeypatch.setattr(find, "listening", lambda ips, port: [ip for ip in ("10.1.0.3", "10.1.0.9") if ip in ips])
    return a, f


def test_search_after_the_server_moved(monkeypatch):
    a, f = _finder(monkeypatch, {"https://10.1.0.9:8443"})
    f.loop()
    assert not a.client.asked  # connected: nothing to do
    a.failures = 3
    f.loop()
    assert a.client.server == "https://10.1.0.9:8443" and a.retried == 1
    assert "https://10.1.0.3:8443" in a.client.asked  # something else listens there and was turned down


def test_search_gets_rarer(monkeypatch):
    a, f = _finder(monkeypatch)
    a.failures = 3
    f.loop()
    n = len(a.client.asked)
    f.loop()
    assert len(a.client.asked) == n and 40 < f.next - time.time() < 80
    f.next = 0
    f.loop()
    assert f.delay == 120
    a.failures = 0
    f.loop()
    assert f.delay == 0


def test_known_addresses_and_calls(monkeypatch):
    a, f = _finder(monkeypatch, {"https://vpn.example:8443"}, servers=["https://10.0.0.5:8443", "https://vpn.example:8443"])
    f.loop()
    f.networks = frozenset()  # the computer was carried to another network
    f.loop()
    assert a.client.server == "https://vpn.example:8443" and a.client.asked[0] == "https://10.0.0.5:8443"
    a.client.alive = {"https://10.7.7.7:8443"}
    f.servers = ["https://10.7.7.7:8443"]
    f.called.set()
    f.loop()
    assert a.client.server == "https://10.7.7.7:8443" and not f.called.is_set()


def test_isolated_machine_opens_only_for_known_addresses(monkeypatch):
    opened = []
    monkeypatch.setattr(network, "isolate", lambda ip, port: opened.append((ip, port)))
    monkeypatch.setattr(network, "resolve", lambda host: host)
    a, f = _finder(monkeypatch, set(), isolated=True, servers=["https://10.0.0.8:8443"])
    a.failures = 3
    f.loop()
    assert opened == [("10.0.0.8", 8443), ("10.0.0.5", 8443)]  # tried, then closed again
    assert not any("10.1.0" in s for s in a.client.asked)
    a.client.alive, f.next = {"https://10.0.0.8:8443"}, 0
    f.loop()
    assert opened[-1] == ("10.0.0.8", 8443) and a.server_ip == "10.0.0.8"


def test_own_search_is_not_an_attack():
    told = []
    w = network.AttackWatch(told.append)
    scan = lambda port: [w.syn(f"10.0.0.{i}", port) for i in range(1, 100)]
    w.expect(8443, 60)
    scan(8443), w.check()
    assert not told
    scan(445), w.check()
    assert told[0]["attack"] == "network_scan"


def test_deleted_machine_asks_to_come_back(monkeypatch):
    from crosslab_agent import agent
    asked = []
    a = agent.Agent.__new__(agent.Agent)
    a.unknown, a.next_ask = False, 0.0
    a.client = SimpleNamespace(ask_back=lambda v: asked.append(v) or True)
    a._ask_back()
    a._ask_back()  # not every minute
    assert a.unknown and len(asked) == 1
    b, f = _finder(monkeypatch, {"https://10.0.0.5:8443"})
    b.unknown = True
    f.called.set()
    f.loop()  # an admin scans: ask again at once
    assert b.next_ask == 0 and b.retried == 1 and b.client.server == "https://10.0.0.5:8443"


def test_window_icon():
    import base64, io
    from PIL import Image
    from crosslab_agent import brand
    assert [Image.open(io.BytesIO(base64.b64decode(p))).size[0] for p in brand.pictures()] == list(brand.SIZES)
    brand.set_icon(object())  # whatever goes wrong, the window must still open


PACKS = {"version": "1", "languages": {"en": texts.EN, "km": {**texts.EN, "language_name": "ខ្មែរ", "form_problem": "បញ្ហា", "released": "ភ្ជាប់ហើយ"}}}


def test_everyone_chooses_a_language(api):
    from crosslab_agent import language
    post = lambda path, body: httpx.post(f"{URL}/session{path}", json=body, headers={"X-CrossLab-Session": api.token}).json()
    api.languages.packs = PACKS
    assert post("/language", {"user": "sok", "language": "km"})["texts"]["form_problem"] == "បញ្ហា"
    assert post("/language", {"user": "sok", "language": "xx"})["language"] == "km"
    assert post("/language", {"user": "dara", "language": "en"})["language"] == "en"
    assert language.Languages(api.agent).chosen == {"sok": "km", "dara": "en"}  # also after a restart
    language.CHOSEN.unlink()

    url = post("/draft", {"image": "QUJD", "user": "dara"})["url"]
    page = httpx.get(url).text
    assert ">Problem<" in page and page.index(">Send<") < page.index('name="lang"')
    typed = {"title": 'x"><b>{{image}}[[form_send]]', "description": "\nline", "priority": "high", "lang": "km"}
    page = httpx.post(url, data=typed).text
    assert ">បញ្ហា<" in page and 'value="x&quot;&gt;&lt;b&gt;{{image}}[[form_send]]"' in page and '"high" selected' in page
    assert 'value="1">' in page and page.count("QUJD") == 1  # the picture was unticked, and stays so
    assert api.languages.of("dara")[0] == "km"


def test_languages_are_fetched_once(tmp_path, monkeypatch):
    from crosslab_agent import language
    monkeypatch.setattr(language, "PACKS", tmp_path / "texts.json")
    got = []
    a = SimpleNamespace(policy={"texts_version": "1", "language": "lo", "texts": {"released": "ລາວ"}}, client=SimpleNamespace(get=lambda p: got.append(p) or SimpleNamespace(json=lambda: PACKS)))
    l = language.Languages(a)
    assert l.of("x") == ("lo", {"released": "ລາວ"})
    l.refresh(); l.refresh()
    assert got == ["/texts"] and language.Languages(a).names() == {"en": "English", "km": "ខ្មែរ"}


def test_person_asks_for_an_update(monkeypatch):
    from crosslab_agent import agent
    ask = lambda reply, can=True: agent.Agent.check_update(SimpleNamespace(can_update=lambda: can, client=SimpleNamespace(post=reply)))
    def down(*a): raise httpx.ConnectError("down")
    assert ask(lambda *a: {"version": "9.0.0", "update": True}) == {"code": "update_started", "version": "9.0.0"}
    assert ask(lambda *a: {"version": "1.0.0", "update": False})["code"] == "update_current"
    assert ask(down)["code"] == "seat_no_server" and ask(down, can=False)["code"] == "update_by_it"


def test_tray_language_menu(monkeypatch):
    from crosslab_agent import session
    s, sent = session.Session(), []
    monkeypatch.setattr(s, "call", lambda path, body: sent.append((path, body["language"])) or {"texts": PACKS["languages"]["km"], "language": "km", "languages": {"en": "English", "km": "ខ្មែរ"}})
    s.speak({"texts": None, "language": "en", "languages": {"en": "English", "km": "ខ្មែរ"}})
    en, km = s.language_menu()
    assert en.checked and not km.checked and km.text == "ខ្មែរ"
    km(None)
    assert sent == [("/session/language", "km")] and km.checked and texts.say(s.texts, "form_problem") == "បញ្ហា"


def test_sleep_is_not_a_dead_watchdog(monkeypatch):
    started, state = [], {"age": 4000, "up": True}
    monkeypatch.setattr(watchdog, "INSTALLED", True)
    monkeypatch.setattr(watchdog, "SELF_ALIVE", SimpleNamespace(exists=lambda: True))
    monkeypatch.setattr(watchdog, "alive", lambda p: (1, state["age"]))
    monkeypatch.setattr(watchdog, "pid_running", lambda pid: state["up"])
    monkeypatch.setattr(watchdog, "spawn", lambda role, **k: started.append(k))
    monkeypatch.setattr(watchdog, "_reported_at", 0.0)
    monkeypatch.setattr(watchdog, "_silent", 0)
    check = lambda: watchdog.check_watchdog(lambda e: None)
    check()  # right after waking up
    state["age"] = 1; check()
    assert not started
    state["age"] = 60
    for _ in range(5): check()  # really stuck
    assert started == [{"CROSSLAB_SPARE": "1"}]
    monkeypatch.setattr(watchdog, "_reported_at", 0.0)
    state.update(age=1, up=False); check()  # killed: at once
    assert len(started) == 2


@pytest.mark.skipif(store.SYSTEM == "windows", reason="signals")
def test_only_one_watchdog_stays_and_the_installer_finds_all(tmp_path):
    import os, shutil, subprocess, sys
    home = tmp_path / "Cross Lab"
    shutil.copytree(Path(watchdog.__file__).parent, home / "app/crosslab_agent", ignore=shutil.ignore_patterns("__pycache__"))
    (home / "data").mkdir()
    (home / "app/crosslab_agent/agent.py").write_text("import time\ndef main():\n    time.sleep(60)\n")
    env = {**os.environ, "PYTHONPATH": str(home / "app"), "CROSSLAB_AGENT_HOME": str(home)}
    start = lambda **k: subprocess.Popen([sys.executable, "-m", "crosslab_agent", "watchdog"], env={**env, **k}, cwd=home)
    spare = start(CROSSLAB_SPARE="1")
    time.sleep(1.5)
    main = start()
    assert spare.wait(10) == 0 and main.poll() is None  # the spare one makes room
    again = start()
    assert again.wait(10) == 0  # and there is never a second
    (home / "data/watchdog.alive").unlink()
    lost = start()  # one nobody keeps a record of
    time.sleep(1)
    assert main.poll() is None and lost.poll() is None
    count = "from crosslab_agent import service as s; print(len(s._ours('watchdog')), len(s._ours('run')))"
    ask = lambda code: subprocess.run([sys.executable, "-c", code], env=env, cwd=home, capture_output=True, text=True).stdout.split()
    before = ask(count)
    ask("from crosslab_agent import service as s; s.stop_processes()")
    main.wait(5), lost.wait(5)
    assert before[0] == "2" and int(before[1]) >= 1 and ask(count) == ["0", "0"]


def test_neighbours_only_in_own_networks(monkeypatch):
    import socket
    from crosslab_agent import neighbours
    monkeypatch.setattr(neighbours.psutil, "net_if_addrs", lambda: {"en0": [SimpleNamespace(family=socket.AF_INET, address="172.30.9.5")]})
    assert [str(n) for n in neighbours.own_networks(["172.30.9.0/28", "10.0.0.0/24", "172.16.0.0/12", "8.8.8.0/24"])] == ["172.30.9.0/28"]
    assert neighbours.parse("Interface: 172.30.9.5\n  172.30.9.1   4c-5e-0c-01-02-03  dynamic\n? (172.30.9.7) at (incomplete)") == {"172.30.9.1": "4c-5e-0c-01-02-03"}
    monkeypatch.setattr(neighbours.time, "sleep", lambda s: None)
    monkeypatch.setattr(neighbours, "Path", lambda p: SimpleNamespace(exists=lambda: False))
    monkeypatch.setattr(neighbours, "run", lambda *a: SimpleNamespace(stdout="172.30.9.1 4c-5e-0c-01-02-03\n10.0.0.1 4c-5e-0c-01-02-04"))
    monkeypatch.setattr(neighbours, "own_networks", lambda asked: [])
    assert neighbours.scan({"networks": ["10.0.0.0/24"]})[0] == 1


def test_the_server_scanning_is_not_an_attack():
    seen = []
    w = network.AttackWatch(seen.append)
    w.scanner = {445}
    for port in (445, 446):
        for i in range(100):
            w.syn(f"192.168.1.{i}", port)
        w.check()
        assert len(seen) == port - 445


def test_only_assigned_apps_stay_open(monkeypatch):
    from crosslab_agent import agent as mod
    now, told, ended = [5000.0], [], []
    names = {10: "WINWORD.EXE", 11: "steam.exe", 12: "explorer.exe", 13: "SearchHost.exe", 14: "old-game.exe", 15: "avservice.exe"}

    class P:
        def __init__(self, pid):
            if pid not in names:
                raise mod.psutil.NoSuchProcess(pid)
            self.pid = pid
        name = lambda self: names[self.pid]
        create_time = lambda self: 100.0 if self.pid == 14 else 5001.0
        terminate = lambda self: ended.append(self.pid)
    monkeypatch.setattr(mod.psutil, "Process", P)
    monkeypatch.setattr(mod.psutil, "wait_procs", lambda ps, t: (ps, []))
    monkeypatch.setattr(mod, "of_a_person", lambda p: p.pid != 15)
    monkeypatch.setattr(mod.time, "time", lambda: now[0])
    a = SimpleNamespace(enforce=True, only=(None, 0.0), closed_at={}, policy={}, emit=lambda e: told.append(e["app"]), tell_user=lambda k, **v: told.append(k))
    a.limited = True
    step = lambda: mod.Agent.close_others(a, [*names, 99, "x", True, 0])
    step()
    assert ended == []  # no list
    a.policy = {"only_apps": {"names": ["winword"], "show": ["Microsoft Word"]}}
    mod.Agent._new_list(a)
    mod.Agent._new_list(a)
    assert told == ["apps_only"]
    step()
    assert ended == [11] and told[1:] == ["steam.exe", "app_not_assigned"]
    now[0] += 61  # what was already open had a minute
    step()
    assert ended == [11] + sorted(ended[1:]) and set(ended[1:]) == {11, 14}
    a.enforce = False
    step()
    assert len(ended) == 3


def test_windows_are_listed_here():
    from crosslab_agent import session
    if session.SYSTEM == "macos":
        assert all(isinstance(p, int) for p in session.windowed())


def test_a_real_program_that_is_not_assigned_is_closed():
    import subprocess
    from crosslab_agent import agent as mod
    p = subprocess.Popen(["sleep", "60"])  # the only one named below; nothing else on this computer is touched
    try:
        told = []
        a = SimpleNamespace(enforce=True, only=({"names": ["sleep"], "show": []}, 0.0), closed_at={}, emit=told.append, tell_user=lambda k, **v: None)
        mod.Agent.close_others(a, [p.pid])
        assert p.poll() is None and not told
        a.only = ({"names": ["winword"], "show": []}, 0.0)
        mod.Agent.close_others(a, [p.pid])
        p.wait(5)  # raises when it is still running
        assert told == [{"kind": "app_blocked", "app": "sleep"}]
    finally:
        p.kill()
