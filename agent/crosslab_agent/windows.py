"""The sign-in screen that covers the desktop, and the small "my time" window. A process of its own, started by the
tray app: windows need the main thread, which the tray icon already has.

This keeps honest people to their hours. It is not a wall against someone with administrator rights: they can end it,
which is reported, and the agent brings it back."""
from __future__ import annotations

import getpass
import sys
import time

import httpx

from . import brand, texts
from .store import SESSION, SYSTEM, read_json

BLUE, INK, MUTED, RED, GREEN, CARD, BACK = "#1677ff", "#1d232b", "#5d6875", "#b42332", "#14804a", "#ffffff", "#0b2545"
CANNOT_SHOW = 3
# Tk on Linux draws these letters side by side instead of joined, which nobody can read.
UNREADABLE = ("km", "lo") if SYSTEM == "linux" else ()


def call(path: str, body: dict) -> dict:
    s = read_json(SESSION, None)
    if not s:
        raise httpx.ConnectError("agent not running")
    return httpx.post(f"http://127.0.0.1:{s['port']}{path}", json=body, headers={"X-CrossLab-Session": s["token"]}, timeout=40, trust_env=False).raise_for_status().json()


def clock(seconds: int) -> str:
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


class Window:
    """mode "lock": full screen until someone is signed in. mode "time": time left, password, more time, sign out."""

    def __init__(self, mode: str):
        import tkinter as tk
        from tkinter import font
        self.tk, self.mode = tk, mode
        brand.name_program()
        self.root = root = tk.Tk()
        brand.set_icon(root)
        self.view, self.failed, self.seen_at = {}, 0, time.monotonic()
        self.poll(first=True)
        self.big, self.title, self.bold, self.small = (font.Font(size=n, weight=w) for n, w in ((30, "bold"), (18, "bold"), (13, "bold"), (11, "normal")))
        self.use_language()
        root.title("CrossLab")
        root.configure(bg=BACK if mode == "lock" else CARD)
        self.card = tk.Frame(root, bg=CARD, padx=34, pady=28)
        self.page = "home"
        if mode == "lock":
            root.protocol("WM_DELETE_WINDOW", lambda: None)
            for keys in ("<Alt-F4>", "<Command-q>", "<Escape>"):
                try:
                    root.bind_all(keys, lambda e: "break")
                except tk.TclError:
                    pass
            if SYSTEM == "windows":
                import ctypes
                u = ctypes.windll.user32  # every monitor, not only the first
                x, y, w, h = (u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
                root.overrideredirect(True)
                root.geometry(f"{w}x{h}+{x}+{y}")
                self.card.place(x=-x + u.GetSystemMetrics(0) // 2, y=-y + u.GetSystemMetrics(1) // 2, anchor="center")
            else:
                root.geometry(f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0")  # some desktops ignore the next line
                root.attributes("-fullscreen", True)
                self.card.place(relx=0.5, rely=0.5, anchor="center")
            root.attributes("-topmost", True)
            self.stay_on_top()
        else:
            root.resizable(False, False)
            self.card.pack()
            root.after(100, root.focus_force)
        self.logo()
        self.show("home")
        root.after(1000, self.tick)

    def use_language(self) -> None:
        from tkinter import font
        self.language = self.view.get("language", "en")
        self.texts = None if self.language in UNREADABLE else self.view.get("texts")
        family = {"windows": {"km": "Khmer UI", "lo": "Leelawadee UI", "zh": "Microsoft YaHei UI"}.get(self.language, "Segoe UI"), "macos": "Helvetica Neue"}.get(SYSTEM, "Noto Sans")
        for name in ("TkDefaultFont", "TkTextFont"):
            font.nametofont(name, root=self.root).configure(family=family, size=13)
        for f in (self.big, self.title, self.bold, self.small):
            f.configure(family=family)

    def pick_language(self, lang: str) -> None:
        try:
            self.view.update(call("/session/language", {"user": getpass.getuser(), "language": lang}))
        except (httpx.HTTPError, OSError, ValueError):
            return
        if self.mode == "lock":
            self.last_name = self.name.get()
        self.use_language()
        self.show(self.page)

    def language_row(self) -> None:
        """Plain words side by side: a list that drops down would be closed by the sign-in screen, which keeps itself in front."""
        names = {k: v for k, v in self.view.get("languages", {}).items() if k not in UNREADABLE}
        if len(names) < 2:
            return
        row = self.tk.Frame(self.card, bg=CARD)
        row.pack(anchor="w", pady=(16, 0))
        for lang, name in names.items():
            on = lang == self.language
            w = self.tk.Label(row, text=name, font=self.small, bg=CARD, fg=BLUE if on else MUTED, cursor="hand2", takefocus=1, highlightthickness=1, highlightbackground=CARD, highlightcolor=INK)
            for e in ("<Button-1>", "<Return>", "<space>"):
                w.bind(e, lambda _, lang=lang: self.pick_language(lang))
            w.pack(side="left", padx=(0, 10))

    def t(self, key: str, **v) -> str:
        return texts.say(self.texts, key, **v)

    def logo(self) -> None:
        from .logo import PNG
        self.image = self.tk.PhotoImage(data=PNG)

    def stay_on_top(self) -> None:
        self.root.lift()
        if self.root.focus_displayof() is None:
            self.root.focus_force()
        self.root.after(700, self.stay_on_top)

    # ---------- parts ----------
    def label(self, text, font=None, color=INK, pad=(0, 8)):
        w = self.tk.Label(self.card, text=text, font=font or "TkDefaultFont", fg=color, bg=CARD, wraplength=400, justify="left")
        w.pack(anchor="w", pady=pad)
        return w

    def entry(self, text, secret=False, value=""):
        self.label(text, pad=(6, 2))
        w = self.tk.Entry(self.card, show="•" if secret else "", width=36, font="TkTextFont", relief="solid", bd=1, bg="white", fg=INK, insertbackground=INK)
        w.insert(0, value)
        w.pack(fill="x", ipady=6)
        return w

    def button(self, text, action, main=False):
        # A label, because buttons on macOS ignore colours; it still takes the keyboard.
        w = self.tk.Label(self.card, text=text, font=self.bold, bg=BLUE if main else "#eef2f7", fg="white" if main else INK, padx=16, pady=9, cursor="hand2", takefocus=1, highlightthickness=2, highlightbackground=CARD, highlightcolor=INK)
        for e in ("<Button-1>", "<Return>", "<space>"):
            w.bind(e, lambda _: action())
        w.pack(fill="x", pady=(12 if main else 6, 0))
        return w

    # ---------- pages ----------
    def show(self, page: str, note: str = "", good=False) -> None:
        for w in self.card.winfo_children():
            w.destroy()
        self.page, self.clock = page, None
        head = self.tk.Frame(self.card, bg=CARD)
        head.pack(anchor="w", pady=(0, 10))
        self.tk.Label(head, image=self.image, bg=CARD).pack(side="left", padx=(0, 12))
        self.tk.Label(head, text=self.view.get("org", "CrossLab"), font=self.title, bg=CARD, fg=INK).pack(side="left")
        getattr(self, f"page_{page}")()
        self.note = self.label(note, color=GREEN if good else RED, pad=(12, 0))
        self.language_row()

    def page_home(self) -> None:
        if self.mode == "lock":
            why = self.view.get("why")
            if why and why not in ("signed_out", "midnight"):
                self.label(self.t(f"seat_{why}", at=self.view.get("at") or ""), color=RED)
            self.name = self.entry(self.t("seat_username"), value=getattr(self, "last_name", ""))
            self.word = self.entry(self.t("seat_password"), secret=True)
            for w in (self.name, self.word):
                w.bind("<Return>", lambda _: self.login())
            (self.word if self.name.get() else self.name).focus_set()
            self.button(self.t("seat_sign_in"), self.login, main=True)
            self.button(self.t("seat_ask_more"), lambda: self.show("more"))
            self.button(self.t("seat_change_password"), lambda: self.show("password"))
            return
        p = self.view.get("person")
        if not p:
            self.label(self.t("seat_nobody"))
            return
        self.label(p["user"], font=self.bold)
        self.label(self.t("seat_time_left"), color=MUTED, pad=(4, 0))
        self.clock = self.label("", font=self.big)
        self.draw_clock()
        r = p.get("request") or {}
        if r.get("status") == "pending":
            self.label(self.t("seat_waiting", n=r["minutes"]), color=MUTED)
        elif self.view.get("left") is not None:
            self.button(self.t("seat_ask_more"), lambda: self.show("more"), main=True)
        self.button(self.t("seat_change_password"), lambda: self.show("password"))
        self.button(self.t("menu_update"), self.update)
        self.button(self.t("seat_sign_out"), self.sign_out)

    def who(self) -> None:
        """On the sign-in screen nobody is known yet, so they say who they are."""
        if self.mode == "lock":
            self.name = self.entry(self.t("seat_username"), value=getattr(self, "last_name", ""))

    def page_more(self) -> None:
        self.label(self.t("seat_ask_more"), font=self.bold)
        self.who()
        if self.mode == "lock":
            self.word = self.entry(self.t("seat_password"), secret=True)
        self.label(self.t("seat_how_long"), pad=(8, 2))
        row = self.tk.Frame(self.card, bg=CARD)
        row.pack(anchor="w")
        self.minutes = self.tk.IntVar(value=30)
        for n in (15, 30, 60, 120):
            self.tk.Radiobutton(row, text=self.t("seat_minutes", n=n), value=n, variable=self.minutes, bg=CARD, fg=INK, activebackground=CARD, activeforeground=INK, selectcolor="white").pack(side="left", padx=(0, 8))
        self.why = self.entry(self.t("seat_reason"))
        self.button(self.t("form_send"), self.ask, main=True)
        self.button(self.t("seat_back"), lambda: self.show("home"))

    def page_password(self) -> None:
        self.label(self.t("seat_change_password"), font=self.bold)
        self.who()
        self.word = self.entry(self.t("seat_old_password"), secret=True, value=getattr(self, "carry", ""))
        self.carry = ""
        self.new = self.entry(self.t("seat_new_password"), secret=True)
        self.again = self.entry(self.t("seat_new_again"), secret=True)
        self.again.bind("<Return>", lambda _: self.change())
        (self.new if self.word.get() else self.word).focus_set()
        self.button(self.t("seat_change_password"), self.change, main=True)
        self.button(self.t("seat_back"), lambda: self.show("home"))

    # ---------- actions ----------
    def send(self, action: str, **body) -> dict:
        self.note.configure(text="…", fg=MUTED)
        self.root.update_idletasks()
        if self.mode == "lock" and "username" in body:
            self.last_name = body["username"]
        try:
            r = call(f"/session/seat/{action}", body)
        except (httpx.HTTPError, OSError, ValueError):
            r = {"ok": False, "code": "no_server"}
        if not r.get("ok"):
            self.note.configure(text=self.t(f"seat_{r.get('code') or 'no_server'}", at=r.get("at") or ""), fg=RED)
        return r

    def login(self) -> None:
        password = self.word.get()
        r = self.send("login", username=self.name.get(), password=password)
        if r.get("ok"):
            self.root.destroy()
        elif r.get("code") == "must_change":
            self.carry = password
            self.show("password", self.t("seat_must_change"))
        else:
            self.word.delete(0, "end")

    def change(self) -> None:
        if self.new.get() != self.again.get():
            self.note.configure(text=self.t("seat_not_same"), fg=RED)
            return
        r = self.send("password", password=self.word.get(), new=self.new.get(), **({"username": self.name.get()} if self.mode == "lock" else {}))
        if r.get("ok"):
            self.show("home", self.t("seat_password_changed"), good=True)

    def ask(self) -> None:
        r = self.send("request", minutes=self.minutes.get(), reason=self.why.get(), **({"username": self.name.get(), "password": self.word.get()} if self.mode == "lock" else {}))
        if r.get("ok"):
            self.poll()
            self.show("home", self.t("seat_asked"), good=True)

    def update(self) -> None:
        self.note.configure(text="…", fg=MUTED)
        self.root.update_idletasks()
        try:
            r = call("/session/update", {})
        except (httpx.HTTPError, OSError, ValueError):
            r = {"code": "not_running"}
        self.note.configure(text=self.t(r["code"], v=r.get("version", "")), fg=GREEN if r["code"] in ("update_current", "update_started") else RED)

    def sign_out(self) -> None:
        self.send("logout")
        self.root.destroy()

    # ---------- time ----------
    def poll(self, first=False) -> None:
        try:
            self.view, self.failed, self.seen_at = call("/session/seat/view", {"user": getpass.getuser()}), 0, time.monotonic()
        except (httpx.HTTPError, OSError, ValueError):
            if first:
                raise SystemExit(1)
            self.failed += 1

    def draw_clock(self) -> None:
        if self.clock:
            left = self.view.get("left")
            self.clock.configure(text=self.t("seat_no_limit") if left is None else clock(max(0, int(left - (time.monotonic() - self.seen_at)))))

    def tick(self) -> None:
        self.n = getattr(self, "n", 0) + 1
        if self.n % 3 == 0:
            before = self.view.get("person")
            self.poll()
            # The agent has been gone for a while: it is starting again, or was removed. Do not keep the desktop hostage.
            if self.mode == "lock" and (self.failed > 40 or not self.failed and not self.view.get("locked")):
                return self.root.destroy()
            if self.mode == "time" and self.page == "home" and (self.view.get("person"), self.view.get("language", "en")) != (before, self.language):
                self.use_language()
                self.show("home")
        self.draw_clock()
        self.root.after(1000, self.tick)


def main(mode: str) -> int:
    try:
        w = Window(mode)
    except ImportError as e:
        print(f"no windows here: {e}", file=sys.stderr, flush=True)
        return CANNOT_SHOW
    except Exception as e:
        if type(e).__name__ != "TclError":
            raise
        print(f"no windows here: {e}", file=sys.stderr, flush=True)
        return CANNOT_SHOW
    w.root.mainloop()
    return 0
