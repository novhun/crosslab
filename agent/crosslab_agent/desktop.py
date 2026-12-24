"""Pictures of the desktop, and mouse and keyboard for a remote session. Runs in the tray app, as the signed-in
person: it can do what they can do, and not more. The Windows sign-in and "run as administrator" screens stay out of reach."""
from __future__ import annotations

import io
import subprocess

from .store import SYSTEM, run


class Camera:
    def __init__(self):
        self.last = None
        self.area = (0, 0, 1, 1)  # left, top, width, height of the shown monitor, in the system's own pixels
        try:
            import mss
            self.mss = (getattr(mss, "MSS", None) or mss.mss)()
        except Exception:
            self.mss = None

    @property
    def monitors(self) -> int:
        return max(1, len(self.mss.monitors) - 1) if self.mss else 1

    def picture(self, monitor: int):
        from PIL import Image, ImageGrab
        if self.mss:
            m = self.mss.monitors[1:][monitor % self.monitors]
            self.area = (m["left"], m["top"], m["width"], m["height"])
            shot = self.mss.grab(m)
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        img = ImageGrab.grab().convert("RGB")
        self.area = (0, 0, *img.size)
        return img

    def take(self, monitor: int) -> bytes | None:
        """JPEG, or None when nothing changed since the last one."""
        img = self.picture(monitor)
        img.thumbnail((1600, 1600))
        data = img.tobytes()
        same = data == self.last
        self.last = data
        if same:
            return None
        out = io.BytesIO()
        img.save(out, "JPEG", quality=60)
        return out.getvalue()

    def point(self, x: float, y: float) -> tuple[int, int]:
        left, top, w, h = self.area
        return left + round(max(0.0, min(1.0, x)) * (w - 1)), top + round(max(0.0, min(1.0, y)) * (h - 1))


# Names as browsers report them -> Windows virtual key, macOS key code, X11 name.
KEYS = {"Enter": (0x0D, 36, "Return"), "Backspace": (0x08, 51, "BackSpace"), "Tab": (0x09, 48, "Tab"), "Escape": (0x1B, 53, "Escape"), "Delete": (0x2E, 117, "Delete"), "Insert": (0x2D, 114, "Insert"),
        "ArrowLeft": (0x25, 123, "Left"), "ArrowUp": (0x26, 126, "Up"), "ArrowRight": (0x27, 124, "Right"), "ArrowDown": (0x28, 125, "Down"), "Home": (0x24, 115, "Home"), "End": (0x23, 119, "End"),
        "PageUp": (0x21, 116, "Prior"), "PageDown": (0x22, 121, "Next"), "Shift": (0x10, 56, "Shift_L"), "Control": (0x11, 59, "Control_L"), "Alt": (0x12, 58, "Alt_L"), "Meta": (0x5B, 55, "Super_L"), "CapsLock": (0x14, 57, "Caps_Lock"),
        **{f"F{i + 1}": (0x70 + i, m, f"F{i + 1}") for i, m in enumerate((122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111))}}
MAC_LETTERS = dict(zip("asdfhgzxcvbqweryt123465=97-80]ou[ip", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35)))
MAC_LETTERS.update(dict(zip("lj'k;\\,/nm. `", (37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 49, 50))))


class Windows:
    def __init__(self):
        import ctypes
        self.u = ctypes.windll.user32

    def move(self, x, y):
        self.u.SetCursorPos(x, y)

    def button(self, x, y, b, down):
        self.move(x, y)
        self.u.mouse_event({0: (0x4, 0x2), 1: (0x40, 0x20), 2: (0x10, 0x8)}[b][down], 0, 0, 0, 0)

    def wheel(self, x, y, dy):
        self.u.mouse_event(0x800, 0, 0, -int(dy) * 120, 0)

    def key(self, name, down):
        vk = KEYS[name][0] if name in KEYS else self.u.VkKeyScanW(ord(name)) & 0xFF
        # 1: the arrows and the like are "extended" keys; without it they act as the number pad.
        self.u.keybd_event(vk, 0, (0 if down else 2) | (1 if 0x21 <= vk <= 0x2E or vk == 0x5B else 0), 0)

    def text(self, s):
        import ctypes
        from ctypes import wintypes

        class Key(ctypes.Structure):
            _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

        class Input(ctypes.Structure):
            # The real union also holds the larger mouse record; the padding gives the size Windows expects.
            _fields_ = [("type", wintypes.DWORD), ("ki", Key), ("pad", ctypes.c_ubyte * 8)]
        raw = s.encode("utf-16-le")
        for i in range(0, len(raw), 2):
            for flags in (4, 6):  # Unicode, then Unicode + key up
                e = Input(1, Key(0, int.from_bytes(raw[i:i + 2], "little"), flags, 0, 0))
                self.u.SendInput(1, ctypes.byref(e), ctypes.sizeof(Input))


class Mac:
    """Works once the person has allowed it under Privacy & Security > Accessibility."""

    def __init__(self):
        import Quartz
        self.q = Quartz
        self.held = None
        self.flags = 0

    def _mouse(self, kind, x, y, b=0):
        self.q.CGEventPost(self.q.kCGHIDEventTap, self.q.CGEventCreateMouseEvent(None, kind, (x, y), b))

    def move(self, x, y):
        q = self.q
        self._mouse({None: q.kCGEventMouseMoved, 0: q.kCGEventLeftMouseDragged, 2: q.kCGEventRightMouseDragged, 1: q.kCGEventOtherMouseDragged}[self.held], x, y)

    def button(self, x, y, b, down):
        q = self.q
        kinds = {0: (q.kCGEventLeftMouseUp, q.kCGEventLeftMouseDown, 0), 2: (q.kCGEventRightMouseUp, q.kCGEventRightMouseDown, 1), 1: (q.kCGEventOtherMouseUp, q.kCGEventOtherMouseDown, 2)}[b]
        self.held = b if down else None
        self._mouse(kinds[down], x, y, kinds[2])

    def wheel(self, x, y, dy):
        self.q.CGEventPost(self.q.kCGHIDEventTap, self.q.CGEventCreateScrollWheelEvent(None, self.q.kCGScrollEventUnitLine, 1, -int(dy) * 3))

    def key(self, name, down):
        code = KEYS[name][1] if name in KEYS else MAC_LETTERS.get(name.lower())
        if code is None:
            return
        flag = {"Shift": 1 << 17, "Control": 1 << 18, "Alt": 1 << 19, "Meta": 1 << 20}.get(name, 0)
        self.flags = self.flags | flag if down else self.flags & ~flag
        e = self.q.CGEventCreateKeyboardEvent(None, code, down)
        self.q.CGEventSetFlags(e, self.flags)
        self.q.CGEventPost(self.q.kCGHIDEventTap, e)

    def text(self, s):
        for down in (True, False):
            e = self.q.CGEventCreateKeyboardEvent(None, 0, down)
            self.q.CGEventKeyboardSetUnicodeString(e, len(s.encode("utf-16-le")) // 2, s)
            self.q.CGEventPost(self.q.kCGHIDEventTap, e)


class Linux:
    """X11, through xdotool. Wayland allows no program to do this."""

    def _do(self, *a):
        run(["xdotool", *map(str, a)], 5)

    def move(self, x, y):
        self._do("mousemove", x, y)

    def button(self, x, y, b, down):
        self._do("mousemove", x, y, "mousedown" if down else "mouseup", b + 1)

    def wheel(self, x, y, dy):
        self._do("click", "--repeat", abs(int(dy)), 5 if dy > 0 else 4)

    def key(self, name, down):
        self._do("keydown" if down else "keyup", KEYS[name][2] if name in KEYS else f"U{ord(name):04X}")

    def text(self, s):
        self._do("type", "--clearmodifiers", "--", s)


class Hands:
    """Plays back what the dashboard sends, and lets go of everything at the end."""

    def __init__(self, camera: Camera, system=None):
        self.camera = camera
        self.system = system or {"windows": Windows, "macos": Mac, "linux": Linux}[SYSTEM]()
        self.keys: set[str] = set()
        self.buttons: dict[int, tuple[int, int]] = {}

    def play(self, events: list[dict]) -> None:
        for e in events:
            try:
                self._one(e)
            except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError):
                pass  # one odd key must not end the session

    def _one(self, e: dict) -> None:
        s = self.system
        if e["t"] == "text":
            return s.text(str(e["d"])[:5000])
        if e["t"] == "key":
            name, down = str(e["k"]), bool(e["down"])
            if name not in KEYS and len(name) != 1:
                return
            if len(name) == 1 and not self.keys & {"Control", "Alt", "Meta"} and name not in self.keys:
                if down:
                    s.text(name)  # as text, so that it is the right letter whatever keyboard layout the machine has
                return
            self.keys.add(name) if down else self.keys.discard(name)
            return s.key(name, down)
        x, y = self.camera.point(float(e["x"]), float(e["y"]))
        if e["t"] == "wheel":
            return s.wheel(x, y, max(-10, min(10, float(e["dy"]))) or 0)
        if e["a"] == "move":
            return s.move(x, y)
        b = int(e["b"])
        if e["a"] == "down":
            self.buttons[b] = (x, y)
        else:
            self.buttons.pop(b, None)
        s.button(x, y, b, e["a"] == "down")

    def release(self) -> None:
        for k in list(self.keys):
            self.play([{"t": "key", "k": k, "down": False}])
        for b, (x, y) in self.buttons.items():
            self.system.button(x, y, b, False)
        self.buttons.clear()


def ask(title: str, text: str, yes: str, no: str, seconds=30) -> bool | None:
    """A yes/no window on top of everything. False when nobody answers; None when this desktop has no way to ask."""
    if SYSTEM == "windows":
        import ctypes
        # Yes/No, question mark, on top, "No" preselected. 32000: the time ran out.
        return ctypes.windll.user32.MessageBoxTimeoutW(0, text, title, 0x4 | 0x20 | 0x40000 | 0x100, 0, seconds * 1000) == 6
    try:
        if SYSTEM == "macos":
            r = run(["osascript", "-e", "on run a", "-e", f"display dialog (item 1 of a) with title (item 2 of a) buttons {{item 4 of a, item 3 of a}} default button 1 giving up after {seconds}",
                     "-e", "if gave up of result then return \"\"", "-e", "return button returned of result", "-e", "end run", text, title, yes, no], seconds + 10)
            return r.stdout.strip() == yes
        r = run(["zenity", "--question", "--no-markup", f"--timeout={seconds}", f"--title={title}", f"--text={text}", f"--ok-label={yes}", f"--cancel-label={no}"], seconds + 10)
        return r.returncode == 0
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return False
