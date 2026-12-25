"""Who sits at this machine and how long they may. The server decides; this counts the seconds, also while the
network is down, and says when the sign-in screen has to be up."""
from __future__ import annotations

import json
import logging
import threading
import time

import httpx
import psutil

from .store import DATA, read_json, write

log = logging.getLogger("agent.signin")
STATE = DATA / "seat.json"
WARN = (10, 5, 1)  # minutes


class SignIn:
    def __init__(self, agent):
        self.agent = agent
        self.lock = threading.RLock()
        self.person: dict | None = None      # {"user", "username", "request"}
        self.left: float | None = None       # seconds, None is no limit
        self.unsent = 0.0                    # counted, but not yet told to the server
        self.why, self.at = "", ""           # the reason the last session ended
        self.ticked = time.monotonic()
        self.contact = time.monotonic()
        self.next_sync = 0.0
        self.warned: set[int] = set()
        self.gone_since = 0.0
        saved = read_json(STATE, {})
        # An update or a crash of the agent changes nothing for the person; after a restart someone else may sit here.
        self.same_boot = abs(saved.get("boot", 0) - psutil.boot_time()) < 120
        if self.same_boot and saved.get("person"):
            self.person, self.left, self.unsent = saved["person"], saved.get("left"), saved.get("unsent", 0.0)
        self.fresh = not self.same_boot

    @property
    def rule(self) -> dict:
        return self.agent.policy.get("signin") or {}

    @property
    def required(self) -> bool:
        return bool(self.rule.get("required")) and self.agent.enforce

    @property
    def offline(self) -> bool:
        return time.monotonic() - self.contact > 180

    @property
    def locked(self) -> bool:
        if not self.required or self.person:
            return False
        return not (self.offline and self.rule.get("offline") != "locked")

    def view(self) -> dict:
        """For the tray app and its windows."""
        with self.lock:
            return {"required": self.required, "locked": self.locked, "person": self.person, "left": None if self.left is None else max(0, int(self.left)), "offline": self.offline, "why": self.why, "at": self.at}

    # ---------- counting ----------
    def tick(self) -> None:
        """Every few seconds."""
        with self.lock:
            t = time.monotonic()
            passed, self.ticked = min(t - self.ticked, 30), t  # a sleeping computer is not being used
            if not self.required:
                if self.person:
                    self._send("logout", {"seconds": self.unsent})
                    self._clear("")
                return
            if self.fresh:
                if self._send("logout", {}) is None:
                    return  # not reachable yet; nobody is signed in here, so nothing is lost
                self.fresh = False
            if self.person:
                self.unsent += passed
                if self.left is not None:
                    self.left -= passed
                # Signed out of the operating system without signing out here.
                self.gone_since = 0.0 if self.agent.local.has_session else (self.gone_since or t)
                if self.gone_since and t - self.gone_since > 90:
                    self.sign_out()
                    return
                self._warn()
            if t >= self.next_sync or (self.left is not None and self.left <= 0 and self.person):
                self.sync()
            self._save()

    def sync(self) -> None:
        with self.lock:
            if not self.required or self.fresh:
                return
            self.next_sync = time.monotonic() + 20
            sent = self.unsent
            r = self._send("sync", {"seconds": sent})
            if r is None:
                if self.person and self.left is not None and self.left <= 0:
                    self._clear("used_up")
                return
            self.unsent = max(0.0, self.unsent - sent)
            self._take(r)

    def _take(self, state: dict) -> None:
        if not state.get("user"):
            if self.person or state.get("why"):
                self._clear(state.get("why") or "", state.get("at") or "")
            return
        before = (self.person or {}).get("request") or {}
        self.person = {k: state.get(k) for k in ("user", "username", "request")}
        new = state.get("request") or {}
        if before.get("id") == new.get("id") and before.get("status") == "pending" and new.get("status") in ("approved", "denied"):
            self.agent.tell_user(f"time_{new['status']}", n=new.get("minutes"))
        more = self.left is not None and state["remaining"] is not None and state["remaining"] > self.left + 60
        self.left = state["remaining"]
        if more or self.left is None:
            self.warned = {m for m in self.warned if self.left is not None and self.left < m * 60}

    def _warn(self) -> None:
        if self.left is None:
            return
        due = [m for m in WARN if self.left <= m * 60 and m not in self.warned]
        if due:
            self.warned.update(due)
            if self.left > 20:
                self.agent.tell_user("time_left", n=max(1, round(self.left / 60)))

    def _clear(self, why: str, at: str = "") -> None:
        self.person, self.left, self.unsent, self.why, self.at = None, None, 0.0, why, at
        self.warned.clear()
        self._save()

    def _save(self) -> None:
        try:
            write(STATE, json.dumps({"boot": psutil.boot_time(), "person": self.person, "left": self.left, "unsent": self.unsent}))
        except OSError as e:
            log.warning("%s", e)

    # ---------- what the person does ----------
    def _send(self, action: str, body: dict) -> dict | None:
        """None when the server cannot be reached."""
        try:
            r = self.agent.client.post(f"/seat/{action}", body)
            self.contact = time.monotonic()
            return r
        except (httpx.HTTPError, OSError) as e:
            log.info("%s: %s", action, type(e).__name__)
            return None

    def do(self, action: str, d: dict) -> dict:
        """login, password, request, logout: typed in the window of the tray app."""
        with self.lock:
            if action == "logout":
                self.sign_out()
                return {"ok": True}
            body = {k: str(d.get(k) or "")[:200] for k in ("username", "password", "new", "reason")}
            r = self._send(action, {**body, "username": body["username"][:80], "minutes": max(0, min(int(d.get("minutes") or 0), 720))})
            if r is None:
                return {"ok": False, "code": "no_server"}
            if action == "login" and r.get("ok"):
                self._clear("")
                self.gone_since = 0.0
                self._take(r["state"])
                self.next_sync = time.monotonic() + 20
                self.agent.wake.set()  # this person may have another list of apps
            elif action == "request" and r.get("ok") and self.person:
                self.sync()
            return {k: r.get(k) for k in ("ok", "code", "at")}

    def sign_out(self) -> None:
        with self.lock:
            if self.person:
                self._send("logout", {"seconds": self.unsent})
            self._clear("signed_out")
