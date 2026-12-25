"""The main process: heartbeat, policy, enforcement and commands."""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import socket
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import httpx
import psutil

from . import VERSION, commands, find, icons, inventory, neighbours, network, remote, rules, signin, texts, watchdog
from .client import Client
from .local import LocalApi
from .store import ALIVE, DATA, HOME, POLICY, SYSTEM, TAMPER, Queue, is_admin, read_json, write
from .usb import FileWatcher, UsbGuard

log = logging.getLogger("agent")
RESTART_CODE = 42
# Refused on a machine installed with --no-enforce, which only observes.
CHANGES_MACHINE = {"package", "app", "os_update", "shutdown", "restart", "sleep", "lock"}


class Agent:
    def __init__(self, heartbeat=60.0):
        self.client = Client()
        self.enforce = bool(self.client.state.get("enforce")) and is_admin()
        self.period = heartbeat
        self.policy: dict = read_json(POLICY, {})
        self.queue = Queue()
        self.stop, self.wake = threading.Event(), threading.Event()
        self.exit_code = 0
        self.activity: dict[tuple, float] = {}
        self.activity_lock = threading.Lock()
        self.local = LocalApi(self)
        self.metrics = inventory.Metrics()
        self.share = network.ExternalShare(network.AttackWatch(self.emit))
        self.pool = ThreadPoolExecutor(4, thread_name_prefix="command")
        self.usb = UsbGuard(self.emit, self.enforce)
        self.files = FileWatcher(self.queue.add, self.usb_serial)
        self.seat = signin.SignIn(self)
        self.no_tray_since, self.tray_wait = 0.0, 20
        self.waiting_power: dict | None = None
        self.server_ip = ""
        self.firewall = threading.RLock()
        self.failures, self.next_beat = 0, 0.0
        self.unknown, self.next_ask = False, 0.0  # deleted on the server
        self.socket, self.pause = None, threading.Event()
        self.finder = find.Finder(self)
        self.next_shot = 0.0
        self.closed_at: dict[str, float] = {}
        self.only = (self.policy.get("only_apps"), 0.0)  # the apps this person is limited to, and since when

    def emit(self, event: dict) -> None:
        """For events an admin should see right away."""
        self.queue.add(event)
        self.wake.set()

    def usb_serial(self, mount: str) -> str:
        return next((f"{d['name']} ({d['serial']})" for d in self.usb.present.values() if mount in d["mounts"]), "")

    def tell_user(self, key: str, **values) -> None:
        self.local.outbox.append({"type": "message", "text": texts.both(self.local.languages.of(self.local.user)[1], key, **values)})

    def count_activity(self, day: str, app: str, domain: str, seconds: float) -> None:
        with self.activity_lock:
            self.activity[(day, app, domain)] = self.activity.get((day, app, domain), 0) + seconds

    # ---------- threads ----------
    def run(self) -> int:
        self.local.start()  # also makes sure only one agent runs: the port can be taken once
        for name in ("socket_loop", "guard_loop", "usb_loop", "inventory_loop"):
            threading.Thread(target=self._forever, args=(getattr(self, name),), daemon=True, name=name).start()
        for fn in (self.finder.loop, self.finder.listen):
            threading.Thread(target=self._forever, args=(fn,), daemon=True, name=f"find-{fn.__name__}").start()
        if is_admin():
            threading.Thread(target=self.share.loop, args=(self.stop,), daemon=True, name="capture").start()
        log.info("agent %s started, enforcing=%s", VERSION, self.enforce)
        while not self.stop.is_set():
            try:
                write(ALIVE, json.dumps({"pid": os.getpid(), "at": time.time()}))
            except OSError as e:  # a full disk
                log.warning("sign of life not written: %s", e)
            if time.time() >= self.next_beat or self.wake.is_set():
                self.wake.clear()
                full, server = time.time() >= self.next_beat, self.client.server
                try:
                    self.sync(full)
                    self.failures, self.unknown, self.next_ask = 0, False, 0.0
                    if full:
                        self.next_beat = time.time() + self.period
                        watchdog.mark_good()
                except httpx.HTTPStatusError as e:
                    self.failures = 0  # it is there
                    log.warning("server refused: %s", e.response.status_code)
                    self.next_beat = time.time() + 60
                    if e.response.status_code == 401:
                        self._ask_back()
                except (httpx.HTTPError, OSError) as e:
                    self.failures += 1
                    self.next_beat = time.time() + min(60, 5 * self.failures)
                    log.info("server unreachable (%s), retrying", type(e).__name__)
                    if server != self.client.server:  # found at another address while this was waiting for the old one
                        self.next_beat = 0.0
                except Exception:  # one bad reading must not end the program that everything else depends on
                    self.failures += 1
                    self.next_beat = time.time() + min(60, 5 * self.failures)
                    log.exception("sync failed, retrying")
            self.wake.wait(2)
        self.pool.shutdown(wait=False, cancel_futures=True)
        return self.exit_code

    def _ask_back(self) -> None:
        self.unknown = True
        if time.time() < self.next_ask:
            return
        self.next_ask = time.time() + 600
        try:
            log.info("this machine was deleted on the server; %s", "asked to come back" if self.client.ask_back(inventory.os_version()) else "it may not come back without a new code")
        except (httpx.HTTPError, OSError) as e:
            log.info("could not ask to come back: %s", type(e).__name__)

    def retry(self) -> None:
        """A full heartbeat now, not when the current wait is over."""
        self.next_beat = 0.0
        self.wake.set()

    def came_back(self) -> None:
        """After a move. The old socket would hang for another minute, and commands with it."""
        self.retry()
        ws = self.socket
        if ws:
            try:
                ws.close()
            except Exception as e:
                log.debug("socket: %s", e)
        self.pause.set()

    def _forever(self, fn) -> None:
        while not self.stop.is_set():
            try:
                fn()
            except httpx.HTTPStatusError as e:  # for example after this machine was deleted on the server
                log.info("%s: server refused: %s", fn.__name__, e.response.status_code)
                self.stop.wait(60)
            except Exception:
                log.exception("%s failed, continuing", fn.__name__)
                self.stop.wait(10)

    def sync(self, full: bool) -> None:
        self._drain()
        self.queue.flush(self._send_events)
        if full:
            ip = self.client.local_ip()
            mac = next((a.address for addrs in psutil.net_if_addrs().values() if any(x.address == ip for x in addrs) for a in addrs if a.family == psutil.AF_LINK), "")
            m, net = self.metrics.read()
            share = self.share.take()
            m["ext_sent"] = None if share is None else int(m["sent"] * share)
            r = self.client.post("/heartbeat", {"hostname": os.environ.get("CROSSLAB_HOSTNAME") or socket.gethostname(), "os_version": inventory.os_version(), "ip": ip,
                                                "mac": mac.replace("-", ":").upper(), "agent_version": VERSION, "enforcing": self.enforce, "metrics": m, "os_user": self.local.user if self.local.has_session else ""})
            self.metrics.delivered(net)
            policy = r["policy"]
        else:
            policy = self.client.get("/policy").json()
        if policy != self.policy:
            self.policy = policy
            write(POLICY, json.dumps(policy))
        self._new_list()
        self.local.languages.refresh()
        self.share.watch.scanner = set(policy.get("scanner_ports", []))
        self.seat.sync()  # an answer to a request, or signed out by IT
        for c in self.client.get("/commands").json():
            self.pool.submit(self.execute, c)

    def _send_events(self, batch: list[dict]) -> None:
        try:
            self.client.post("/events", {"events": batch})
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 422:
                raise
            log.error("the server rejected %d events; dropped so newer ones get through", len(batch))

    def _drain(self) -> None:
        with self.activity_lock:
            done, self.activity = self.activity, {}
        self.queue.add(*({"kind": "activity", "day": d, "app": a, "domain": w, "seconds": round(s)} for (d, a, w), s in done.items() if s >= 1))
        if TAMPER.exists():
            taken = TAMPER.with_suffix(".sending")
            os.replace(TAMPER, taken)
            self.queue.add(*(json.loads(line) for line in taken.read_text().splitlines()))
            taken.unlink()

    def socket_loop(self) -> None:
        """Lets the server reach us at once instead of at the next heartbeat."""
        try:
            with self.client.websocket() as ws:
                self.socket = ws
                self.wake.set()
                try:
                    for _ in ws:
                        self.wake.set()
                finally:
                    self.socket = None
                    self.retry()  # cut off: see at once whether the server is still there
        except Exception as e:
            log.debug("socket: %s", e)
        self.pause.wait(10)
        self.pause.clear()

    def inventory_loop(self) -> None:
        found = inventory.software()
        where = {s["name"]: s.pop("icon", "") for s in found}
        r = self.client.post("/inventory", {"hardware": inventory.hardware(), "software": found})
        self._icons({n: where[n] for n in r.get("icons", []) if n in where})
        self.stop.wait(3600)

    def _icons(self, wanted: dict[str, str]) -> None:
        """A decoration: whatever goes wrong here must not stop the inventory."""
        try:
            got = [{"name": n, "png": base64.b64encode(p).decode()} for n, p in icons.collect(wanted).items()] if wanted else []
            for i in range(0, len(got), 50):
                self.client.post("/icons", {"icons": got[i:i + 50]})
            if wanted:
                log.info("icons: %d of %d found", len(got), len(wanted))
        except Exception as e:
            log.warning("icons: %s: %s", type(e).__name__, e)

    def usb_loop(self) -> None:
        mounts = self.usb.step(self.policy)
        if self.policy.get("log_file_transfers"):
            self.files.step(mounts)
        self.stop.wait(3)

    # ---------- enforcement ----------
    def guard_loop(self) -> None:
        self._power_when_idle()
        self._periodic_screenshot()
        self.seat.tick()
        self._keep_tray()
        watchdog.check_watchdog(self.queue.add)
        if self.enforce:
            self._isolation()
            self._apps()
            blocked = rules.blocked_domains(self.policy.get("rules", []))
            host = self.client.endpoint[0]
            by_name = self.policy.get("isolated") and self.server_ip and host != self.server_ip
            try:
                network.write_hosts(blocked, (self.server_ip, host) if by_name else None)
            except OSError as e:
                log.warning("hosts file: %s", e)
        self.stop.wait(5)

    def _isolation(self) -> None:
        with self.firewall:
            self._isolate_or_release(bool(self.policy.get("isolated")), network.is_isolated())

    def _isolate_or_release(self, want: bool, have: bool) -> None:
        if want and not have:
            # The address is looked up before the cut: afterwards there is no DNS.
            self.server_ip = network.resolve(self.client.endpoint[0])
            network.isolate(self.server_ip, self.client.endpoint[1])
            self.tell_user("isolated")
        elif have and not want:
            network.release()
            self.tell_user("released")

    @property
    def limited(self) -> bool:
        return self.enforce and bool(self.only[0])

    def _new_list(self) -> None:
        new = self.policy.get("only_apps")
        if new == self.only[0]:
            return
        self.only = (new, time.time())
        if self.limited:
            self.tell_user("apps_only", list=", ".join(new["show"]))

    def close_others(self, pids: list) -> None:
        """pids: programs with a window, as the tray app sees them. Everything about them is looked up again here, because
        that list comes from the person's own account. What was already open when the list began gets a minute, for saving."""
        allowed, since = self.only
        if not self.enforce or not allowed:
            return
        closing = []
        for pid in {x for x in pids if type(x) is int and x > 4} - {os.getpid(), os.getppid()}:
            try:
                p = psutil.Process(pid)
                name = p.name()
                if rules.assigned(allowed["names"], name) or p.create_time() < since and time.time() < since + 60 or not of_a_person(p):
                    continue
                p.terminate()
                closing.append(p)
            except psutil.Error:
                continue
            if time.time() - self.closed_at.get(name, 0) > 300:
                self.closed_at[name] = time.time()
                self.emit({"kind": "app_blocked", "app": name})
                self.tell_user("app_not_assigned", app=name)
        for p in psutil.wait_procs(closing, 3)[1] if closing else []:
            try:
                p.kill()
            except psutil.Error:
                pass

    def _apps(self) -> None:
        app_rules = [r for r in self.policy.get("rules", []) if r["kind"] == "app"]
        if not any(r["action"] == "block" for r in app_rules):
            return
        for p in psutil.process_iter(["name", "pid"]):
            name = p.info["name"] or ""
            if p.info["pid"] in (os.getpid(), os.getppid()) or rules.base(name) in rules.PROTECTED or rules.decide(app_rules, "app", name) != "block":
                continue
            try:
                p.terminate()
                try:
                    p.wait(3)
                except psutil.TimeoutExpired:
                    p.kill()
            except psutil.Error:
                continue
            if time.time() - self.closed_at.get(name, 0) > 300:
                self.closed_at[name] = time.time()
                self.emit({"kind": "app_blocked", "app": name})
                self.tell_user("app_blocked", app=name)

    def _power_when_idle(self) -> None:
        w = self.waiting_power
        if not w:
            return
        if time.time() > w["until"]:
            self.waiting_power = None
        elif not self.local.has_session or self.local.idle_seconds >= w["idle_minutes"] * 60:
            self.waiting_power = None
            self.tell_user("shutdown_minutes", n=w["delay"] // 60)
            commands.power("shutdown", w["delay"])

    def _keep_tray(self) -> None:
        """Without the tray app nobody can be asked, shown or told anything, so it is started again when it is gone.
        macOS does that by itself; on Linux it only matters where people must sign in."""
        must = self.seat.required or self.limited
        wanted = self.seat.required or (SYSTEM == "windows" or self.limited) and bool(psutil.users())
        if not wanted or self.local.has_session:
            self.no_tray_since, self.tray_wait = 0.0, 20
        elif not self.no_tray_since:
            self.no_tray_since = time.time()
        elif time.time() - self.no_tray_since > self.tray_wait:
            self.no_tray_since, self.tray_wait = time.time(), 20 if must else min(600, self.tray_wait * 2)
            from .service import start_session
            start_session()

    def _periodic_screenshot(self) -> None:
        """When an admin switched it on: during the set hours, and only while someone is working."""
        s = self.policy.get("screenshot")
        if not s:
            self.next_shot = 0.0
            return
        if not self.next_shot:
            self.next_shot = time.time() + s["minutes"] * 60
        hours = {"days": "0,1,2,3,4,5,6", "start": s.get("start"), "end": s.get("end")}
        if time.time() < self.next_shot or not self.local.has_session or self.local.idle_seconds > 300 or not rules.active(hours, datetime.now()):
            return
        self.next_shot = time.time() + s["minutes"] * 60
        self.local.outbox.append({"type": "screenshot", "command_id": "scheduled", "auto": True, "by": self.policy.get("org_name", "IT"), "reason": f"{s['minutes']} min"})

    # ---------- commands ----------
    def execute(self, c: dict) -> None:
        kind, p = c["type"], c["payload"]
        try:
            if kind in CHANGES_MACHINE and not self.enforce:
                result = (1, "This machine only observes (installed with --no-enforce, or not as administrator); nothing was changed")
            elif kind == "screenshot":
                return self._ask_screenshot(c)
            elif kind == "remote":
                # Its own thread: a session lasts long, and other commands must go on.
                threading.Thread(target=self._remote, args=(p,), daemon=True, name="remote").start()
                result = (0, f"{p['kind']} session for {p.get('by', '')}: {p.get('reason', '')}")
            elif kind == "update_agent":
                return self._update(c)
            elif kind in ("message", "lock"):
                if not self.local.has_session:
                    result = (1, "Nobody is signed in on this machine")
                else:
                    self.local.outbox.append({"type": kind, **p})
                    result = (0, "Delivered")
            elif kind == "shutdown" and p.get("idle_minutes"):
                self.waiting_power = {**p, "until": time.time() + 4 * 3600}
                result = (0, f"Shuts down once nobody has used it for {p['idle_minutes']} minutes")
            elif kind in ("shutdown", "restart"):
                self.tell_user(f"{kind}_seconds", n=p["delay"])
                result = commands.power(kind, p["delay"])
            elif kind == "package":
                result = commands.package(p, self.client)
            else:
                result = {"script": commands.script, "app": commands.app, "os_update": commands.os_update, "sleep": commands.sleep, "wol_relay": commands.wol, "neighbours": neighbours.scan}[kind](p)
        except Exception as e:
            log.exception("command %s failed", kind)
            result = (1, f"{type(e).__name__}: {e}")
        self.report(c["id"], result[0] == 0, *result)

    def _remote(self, p: dict) -> None:
        try:
            remote.run(self, p)
        except Exception as e:
            log.warning("remote %s ended: %s: %s", p.get("kind"), type(e).__name__, e)

    def report(self, id: str, ok: bool, code: int, output: str) -> None:
        # The work is done and cannot be repeated, so keep trying to deliver the result.
        for wait in (0, 2, 10, 30, 60, 120, 300, 600):
            self.stop.wait(wait)
            try:
                self.client.post(f"/commands/{id}/result", {"ok": ok, "exit_code": code, "output": output})
                return
            except httpx.HTTPStatusError as e:
                if e.response.status_code < 500:
                    return
            except (httpx.HTTPError, OSError):
                pass

    def _ask_screenshot(self, c: dict) -> None:
        if not self.local.has_session:
            return self.report(c["id"], False, 1, "Nobody is signed in on this machine")
        self.local.outbox.append({"type": "screenshot", "command_id": c["id"], "by": c["payload"].get("by", ""), "reason": c["payload"].get("reason", "")})

    def screenshot_done(self, id: str, image: str | None, error: str) -> None:
        if id == "scheduled":
            try:
                if image:
                    self.client.post("/screenshots", {"command_id": id, "image": image})
                else:
                    log.warning("scheduled screenshot: %s", error)
            except (httpx.HTTPError, OSError) as e:  # switched off in the meantime, or offline: the next one will do
                log.info("scheduled screenshot not taken over: %s", type(e).__name__)
            return
        if image:
            self.client.post("/screenshots", {"command_id": id, "image": image})
        else:
            self.report(id, False, 1, error or "The screenshot failed")

    def can_update(self) -> bool:
        return Path(__file__).resolve().parent == (HOME / "app" / "crosslab_agent").resolve()

    def check_update(self) -> dict:
        """The person at the machine asked. The server then sends the update like any other command."""
        if not self.can_update():
            return {"code": "update_by_it"}
        try:
            r = self.client.post("/update/check", {"version": VERSION})
        except (httpx.HTTPError, OSError):
            return {"code": "seat_no_server"}
        return {"code": "update_started" if r["update"] else "update_current", "version": r["version"]}

    def _update(self, c: dict) -> None:
        """Installs the new version next to the old one. The watchdog goes back if it does not come up."""
        p = c["payload"]
        if p["version"] == VERSION:
            return self.report(c["id"], True, 0, f"Already at {VERSION}")
        if not self.can_update():
            return self.report(c["id"], False, 1, "This agent runs from its source folder; update it there")
        with tempfile.TemporaryDirectory(dir=DATA) as tmp:
            z = Path(tmp) / "agent.zip"
            self.client.download("/update", z, p["sha256"])
            data = z.read_bytes()
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        if not all(n.startswith("crosslab_agent/") and n.count("/") == 1 and n.endswith(".py") for n in names):
            return self.report(c["id"], False, 1, "Unexpected files in the update")
        watchdog.install_zip(data, pending=True)
        self.report(c["id"], True, 0, f"{VERSION} → {p['version']}, restarting")
        self.exit_code = RESTART_CODE
        self.stop.set()


def of_a_person(p: psutil.Process) -> bool:
    """Not a program of the system itself."""
    if SYSTEM != "windows":
        return p.uids().real != 0
    import ctypes
    session = ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.ProcessIdToSessionId(p.pid, ctypes.byref(session))) and session.value != 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        return Agent(float(os.environ.get("CROSSLAB_HEARTBEAT", 60))).run()
    except OSError as e:
        log.error("cannot start (is another agent running?): %s", e)
        return 1
