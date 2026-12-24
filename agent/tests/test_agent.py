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
    agent = SimpleNamespace(policy={"tracking": True, "idle_minutes": 10, "log_file_transfers": True, "rules": [rule("tiktok.com")]}, wake=threading.Event(),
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
