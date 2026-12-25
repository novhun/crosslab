"""The part people see: a tray icon in their own desktop session. It reports which program is in front and
how long the mouse and keyboard were idle, takes screenshots when an admin asks or has scheduled them (and says
so on screen), and opens the support form. Window titles and the clipboard check start switched off, and the
person is told when an admin switches them on. It never records keys, and clipboard text never leaves this process."""
from __future__ import annotations

import base64
import getpass
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import httpx

from . import VERSION, desktop, texts, windows
from .logo import PNG
from .store import SESSION, SYSTEM, read_json, run

TITLE = "CrossLab"


def foreground_app() -> str:
    try:
        if SYSTEM == "windows":
            import ctypes
            import psutil
            pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(pid))
            return psutil.Process(pid.value).name() if pid.value else ""
        if SYSTEM == "macos":
            asn = run(["lsappinfo", "front"], 5).stdout.strip()
            m = re.match(r'\s*"(.+?)" ASN:', run(["lsappinfo", "info", asn], 5).stdout)
            return m[1] if m else ""
        import psutil
        pid = run(["xdotool", "getactivewindow", "getwindowpid"], 5).stdout.strip()
        return psutil.Process(int(pid)).name() if pid.isdigit() else ""
    except Exception:
        return ""


def _windows_windows() -> set[int]:
    import ctypes
    from ctypes import wintypes
    u, dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows.argtypes, u.EnumChildWindows.argtypes = [proc, wintypes.LPARAM], [wintypes.HWND, proc, wintypes.LPARAM]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.IsWindowVisible.argtypes = u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    found: set[int] = set()

    def owner(h) -> int:
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return pid.value

    def each(h, _):
        hidden = ctypes.c_int()
        dwm.DwmGetWindowAttribute(h, 14, ctypes.byref(hidden), 4)  # DWMWA_CLOAKED: there, but not on the screen
        if u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) and not hidden.value:
            pid, name = owner(h), ctypes.create_unicode_buffer(64)
            found.add(pid)
            u.GetClassNameW(h, name, 64)
            if name.value == "ApplicationFrameWindow":  # the frame around a Store app; the app itself is inside
                inside = proc(lambda c, _: found.add(owner(c)) or True)
                u.EnumChildWindows(h, inside, 0)
        return True
    u.EnumWindows(proc(each), 0)
    return found


def _x11_windows() -> set[int]:
    from Xlib import X, display
    d = display.Display()
    try:
        root, out = d.screen().root, set()
        listed = root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType)
        for id in listed.value if listed else []:
            try:
                pid = d.create_resource_object("window", id).get_full_property(d.intern_atom("_NET_WM_PID"), X.AnyPropertyType)
            except Exception:  # closed in the meantime
                continue
            if pid:
                out.add(int(pid.value[0]))
        return out
    finally:
        d.close()


def windowed() -> list[int]:
    """The programs that have a window. On Linux with Wayland only those that still use X11 can be seen."""
    try:
        if SYSTEM == "macos":
            return [int(p) for p in re.findall(r'pid = (\d+)[^\n]* type="Foreground"', run(["lsappinfo", "list"], 5).stdout)]
        return sorted(_windows_windows() if SYSTEM == "windows" else _x11_windows())
    except Exception as e:
        print(f"windows: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return []


def window_title() -> str:
    try:
        if SYSTEM == "windows":
            import ctypes
            buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetWindowTextW(ctypes.windll.user32.GetForegroundWindow(), buf, 256)
            return buf.value
        if SYSTEM == "macos":  # empty until the person allows it under Privacy > Accessibility
            return run(["osascript", "-e", 'tell application "System Events" to get name of front window of (first process whose frontmost is true)'], 5).stdout.strip()[:255]
        return run(["xdotool", "getactivewindow", "getwindowname"], 5).stdout.strip()[:255]
    except Exception:
        return ""


# ---------- clipboard ----------
def _windows_clipboard() -> str:
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    u.GetClipboardData.restype = k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u.OpenClipboard.argtypes = [wintypes.HWND]
    if not u.OpenClipboard(None):
        return ""  # another program is using it; the next round will do
    try:
        h = u.GetClipboardData(13)  # CF_UNICODETEXT
        p = k.GlobalLock(h) if h else None
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def clipboard_text() -> str:
    try:
        if SYSTEM == "windows":
            return _windows_clipboard()
        if SYSTEM == "macos":
            return run(["pbpaste"], 5).stdout
        return run(["wl-paste", "-n"] if os.environ.get("WAYLAND_DISPLAY") else ["xclip", "-o", "-selection", "clipboard"], 5).stdout
    except Exception:
        return ""


def _luhn(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0 and len(set(digits)) > 1


def sensitive(text: str, words: list[str]) -> list[str]:
    """Names of what was found, never the text itself."""
    text = text[:200_000]
    out = []
    if any(_luhn(re.sub(r"\D", "", m)) for m in re.findall(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])", text)):
        out.append("Card number")
    if re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", text):
        out.append("Private key")
    low = text.lower()
    return out + [w for w in words if w.lower() in low]


def idle_seconds() -> float:
    try:
        if SYSTEM == "windows":
            import ctypes

            class Info(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
            i = Info(ctypes.sizeof(Info))
            ctypes.windll.user32.GetLastInputInfo(ctypes.byref(i))
            return ((ctypes.windll.kernel32.GetTickCount() - i.dwTime) & 0xFFFFFFFF) / 1000
        if SYSTEM == "macos":
            m = re.search(r'"HIDIdleTime" = (\d+)', run(["ioreg", "-r", "-c", "IOHIDSystem", "-d", "1"], 5).stdout)
            return int(m[1]) / 1e9 if m else 0
        out = run(["xprintidle"], 5).stdout.strip()
        return int(out) / 1000 if out.isdigit() else 0
    except Exception:
        return 0


def capture() -> str:
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True) if SYSTEM == "windows" else ImageGrab.grab()
    img = img.convert("RGB")
    img.thumbnail((2560, 2560))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=75)
    return base64.b64encode(buf.getvalue()).decode()


def notify(text: str, icon=None, quiet=False) -> None:
    """Text goes in as data (an argument or the environment), never as part of a script.
    quiet: for repeated notices, a balloon instead of a window that has to be closed."""
    try:
        if quiet and SYSTEM == "windows" and icon:
            return icon.notify(text, TITLE)
        if SYSTEM == "macos":
            subprocess.Popen(["osascript", "-e", "on run a", "-e", "display notification (item 1 of a) with title (item 2 of a)", "-e", "end run", text, TITLE])
        elif SYSTEM == "windows":
            # A message box stays until it is read; a balloon can be missed. In a thread, so the tray keeps working.
            import ctypes
            threading.Thread(target=ctypes.windll.user32.MessageBoxW, args=(0, text, TITLE, 0x40 | 0x40000), daemon=True).start()
        else:
            subprocess.Popen(["notify-send", "--", TITLE, text])
    except OSError:
        if icon:
            icon.notify(text, TITLE)


def lock_screen() -> None:
    if SYSTEM == "windows":
        import ctypes
        ctypes.windll.user32.LockWorkStation()
    elif SYSTEM == "macos":
        run(["pmset", "displaysleepnow"])  # locks when "require password" is set, the macOS default
    else:
        run(["loginctl", "lock-session"])


NOTICED = Path.home() / ".crosslab-notice.json"


class Session:
    def __init__(self):
        self.sees: list[str] | None = None  # unknown until the agent has answered
        self.clip_seen = ""
        self.texts: dict | None = None
        self.language, self.languages = "en", {}
        self.user = getpass.getuser()
        self.watched_by = ""     # who sees the screen right now
        self.stop_watching = False
        self.seat: dict = {}
        self.lock_window: subprocess.Popen | None = None
        self.time_window: subprocess.Popen | None = None
        self.told_unavailable = False
        self.icon = None
        self.org = TITLE
        self.connected = False
        self.notice = "written"  # how the person is told: written | consent | none

    def call(self, path: str, body: dict) -> dict:
        s = read_json(SESSION, None)
        if not s:
            raise httpx.ConnectError("agent not running")
        r = httpx.post(f"http://127.0.0.1:{s['port']}{path}", json=body, headers={"X-CrossLab-Session": s["token"]}, timeout=40, trust_env=False)
        return r.raise_for_status().json()

    def loop(self) -> None:
        tracking, titles, limited = False, False, False
        while True:
            try:
                app = foreground_app() if tracking else ""
                r = self.call("/session/sync", {"app": app, "title": window_title() if titles else "", "idle": idle_seconds(), "user": self.user, **({"windows": windowed()} if limited else {})})
                self.connected, tracking, titles, self.org = True, r["tracking"], r.get("titles", False), r["org"]
                limited = r.get("windows", False)
                self.speak(r)
                if r.get("version", VERSION) != VERSION and not self.watched_by:
                    self.start_again()
                self.show_seat(r.get("seat") or {})
                self.notice = r.get("notice", "written")
                self.announce(r.get("sees", []), self.notice)
                if r.get("clipboard") is not None:
                    self.check_clipboard(r["clipboard"], app or foreground_app())
                for a in r["do"]:
                    threading.Thread(target=self.do, args=(a,), daemon=True).start()
            except (httpx.HTTPError, OSError):
                self.connected = False
            time.sleep(2 if limited else 5)

    def speak(self, r: dict) -> None:
        now = r.get("texts"), r.get("language", "en"), r.get("languages", {})
        if now != (self.texts, self.language, self.languages):
            self.texts, self.language, self.languages = now
            self.refresh_tray()

    def language_menu(self):
        import pystray

        def item(lang, name):
            def pick():
                try:
                    self.speak(self.call("/session/language", {"user": self.user, "language": lang}))
                except (httpx.HTTPError, OSError):
                    notify(texts.both(self.texts, "not_running"), self.icon)
            return pystray.MenuItem(name, pick, checked=lambda _: self.language == lang, radio=True)
        return [item(*x) for x in self.languages.items()]

    def both(self, key: str, sees: list[str], **values) -> str:
        """Like texts.both, for a sentence that ends in a list of what is monitored."""
        known = [k for k in sees if f"sees_{k}" in texts.EN]
        line = lambda t: texts.say(t, key, list=", ".join(texts.say(t, f"sees_{k}") for k in known), **values)
        own, en = line(self.texts), line(None)
        return own if own == en else f"{own}\n{en}"

    def start_again(self) -> None:
        """The agent was updated; this program still runs the old code."""
        if SYSTEM != "macos":  # there launchd starts it again by itself
            subprocess.Popen([sys.executable, "-m", "crosslab_agent", "session"], env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)})
        os._exit(0)

    def announce(self, sees: list[str], notice: str = "written") -> None:
        """Everyone who uses this computer is told once about each kind of monitoring that was switched on.
        written: a notice on the screen. consent: a window they must accept. none: nothing is shown."""
        if sees == self.sees:
            return
        self.sees = sees
        told = read_json(NOTICED, [])
        new = [k for k in sees if k not in told]
        if new and notice != "none":
            text = self.both("switched_on", new, org=self.org)
            if notice == "consent":
                # A window they have to answer; "no" opens the support form so they can ask IT about it.
                if self.desktop_ask(text) is False:
                    self.support()
            else:
                notify(text, self.icon)
        if sorted(told) != sorted(sees):  # forgets what was switched off, so switching it on again is announced again
            try:
                NOTICED.write_text(json.dumps(sees))
            except OSError:
                pass

    def desktop_ask(self, text: str):
        return desktop.ask(self.org, text, texts.say(self.texts, "i_understand"), texts.say(self.texts, "menu_support"))

    def check_clipboard(self, words: list[str], app: str) -> None:
        text = clipboard_text()
        seen = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest() if text else ""
        if seen == self.clip_seen:
            return
        self.clip_seen = seen
        for what in sensitive(text, words):
            self.call("/session/clipboard", {"what": what, "app": app, "size": len(text)})

    def do(self, a: dict) -> None:
        if a["type"] == "message":
            notify(a["text"], self.icon)
        elif a["type"] == "lock":
            lock_screen()
        elif a["type"] == "remote_screen":
            self.remote_screen(a)
        elif a["type"] == "screenshot":
            if self.notice != "none":  # silent: take it, but tell the person nothing
                notify(texts.both(self.texts, "screenshot", by=a["by"], reason=a["reason"]), self.icon, quiet=a.get("auto", False))
            try:
                self.call("/session/screenshot", {"command_id": a["command_id"], "image": capture()})
            except Exception as e:
                self.call("/session/screenshot", {"command_id": a["command_id"], "error": f"The screenshot failed: {type(e).__name__}"})

    def remote_screen(self, a: dict) -> None:
        """Shows the screen to someone from IT, after the person here agreed. They can end it at any time."""
        t = lambda key: texts.say(self.texts, key)
        who = {"by": a["by"], "reason": a["reason"]}
        quiet = a.get("notice") == "none"  # the admin chose to show the person nothing
        send = lambda d: self.call("/session/screen", d)
        if a.get("ask", True):
            answer = desktop.ask(self.org, texts.both(self.texts, "remote_ask", **who), t("remote_yes"), t("remote_no"))
            if not answer:
                send({"state": "denied" if answer is False else "cannot_ask"})
                return
        camera = desktop.Camera()
        try:
            image = camera.take(0)
        except Exception as e:
            print(f"screen: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            send({"state": "no_picture"})
            return
        self.watched_by, self.stop_watching, hands = a["by"], False, None
        self.refresh_tray()
        if not quiet:
            notify(texts.both(self.texts, "remote_started", **who), self.icon, quiet=True)
        state = {"state": "accepted", "monitors": camera.monitors}
        try:
            while True:
                if self.stop_watching:
                    send({"state": "stopped"})
                    break
                r = send({**state, "image": base64.b64encode(image).decode() if image else None})
                state = {}
                if not r["go"]:
                    break
                if r["input"]:
                    hands = hands or desktop.Hands(camera)
                    hands.play(r["input"])
                time.sleep(0.08)
                image = camera.take(r["monitor"])
        finally:
            if hands:
                hands.release()
            self.watched_by = ""
            self.refresh_tray()
            if not quiet:
                notify(texts.both(self.texts, "remote_ended"), self.icon, quiet=True)

    def window(self, mode: str) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-m", "crosslab_agent", "window", mode], env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)})

    def show_seat(self, seat: dict) -> None:
        """Puts the sign-in screen up when the agent says so. It goes away by itself."""
        changed = bool(self.seat.get("person")) != bool(seat.get("person")) or self.seat.get("required") != seat.get("required")
        self.seat = seat
        if changed and self.icon:
            self.icon.update_menu()
        if not seat.get("locked"):
            return
        w = self.lock_window
        if w and w.poll() is None:
            return
        if w and w.returncode == windows.CANNOT_SHOW:
            if not self.told_unavailable:
                self.told_unavailable = True
                self.call("/session/seat/unavailable", {"detail": "Python on this machine has no tkinter (on Linux: install python3-tk)"})
            return
        self.lock_window = self.window("lock")

    def my_time(self, *_) -> None:
        if not self.time_window or self.time_window.poll() is not None:
            self.time_window = self.window("time")

    def refresh_tray(self) -> None:
        if self.icon:
            self.icon.title = texts.say(self.texts, "remote_watching", by=self.watched_by) if self.watched_by else TITLE
            self.icon.update_menu()

    def end_remote(self, *_) -> None:
        self.stop_watching = True

    def support(self, *_) -> None:
        try:
            image = capture()  # before the browser covers the problem; the person can still leave it out
        except Exception:
            image = None
        try:
            webbrowser.open(self.call("/session/draft", {"image": image, "user": self.user})["url"])
        except (httpx.HTTPError, OSError):
            notify(texts.both(self.texts, "not_running"), self.icon)

    def update(self, *_) -> None:
        def ask():
            try:
                r = self.call("/session/update", {})
                notify(texts.both(self.texts, r["code"], v=r.get("version", "")), self.icon)
            except (httpx.HTTPError, OSError):
                notify(texts.both(self.texts, "not_running"), self.icon)
        threading.Thread(target=ask, daemon=True).start()  # the server may take a while; the menu must not hang

    def about(self, *_) -> None:
        more = "\n\n" + self.both("also_on", self.sees) if self.sees else ""
        notify(texts.both(self.texts, "about") + more, self.icon)

    def run(self) -> int:
        threading.Thread(target=self.loop, daemon=True).start()
        try:
            import pystray
            from PIL import Image
            img = Image.open(io.BytesIO(base64.b64decode(PNG)))
            self.icon = pystray.Icon("crosslab", img, TITLE, pystray.Menu(
                pystray.MenuItem(lambda _: texts.say(self.texts, "menu_support"), self.support, default=True),
                pystray.MenuItem(lambda _: texts.say(self.texts, "menu_time"), self.my_time, visible=lambda _: bool(self.seat.get("person"))),
                pystray.MenuItem(lambda _: texts.say(self.texts, "menu_about"), self.about),
                pystray.MenuItem(lambda _: texts.say(self.texts, "remote_stop", by=self.watched_by), self.end_remote, visible=lambda _: bool(self.watched_by)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(lambda _: texts.both(self.texts, "menu_language").replace("\n", " / "), pystray.Menu(self.language_menu), visible=lambda _: len(self.languages) > 1),
                pystray.MenuItem(lambda _: texts.say(self.texts, "menu_update"), self.update),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(lambda _: f"{self.org} · {VERSION} · {'●' if self.connected else '○'}", None, enabled=False)))
            self.icon.run()
        except Exception as e:  # no tray on this desktop: keep reporting without the icon
            print(f"no tray icon: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            while True:
                time.sleep(3600)
        return 0


def main() -> int:
    if SYSTEM == "linux" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        print("No desktop session here", file=sys.stderr)
        return 1
    return Session().run()
