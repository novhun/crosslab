"""The window of the desktop installers (.exe, .dmg, .deb): paste the connection code from the dashboard, press Install.
Runs with the Python that comes inside the installer. Without a window:  --code "--server ... --token ... --ca ..." """
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
AGENT = HERE / "crosslab-agent"
RUNTIME = Path(sys.executable).resolve().parent if os.name == "nt" else Path(sys.executable).resolve().parent.parent
LANGS = {"km": "ខ្មែរ", "en": "English", "zh": "中文", "vi": "Tiếng Việt", "lo": "ລາວ"}
LOG = Path(tempfile.gettempdir()) / "crosslab-setup.log"
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}


def system_language() -> str:
    try:
        if os.name == "nt":
            import ctypes
            import locale
            name = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "en")
        elif sys.platform == "darwin":
            name = re.search(r"[a-z]{2}", subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True).stdout)[0]
        else:
            name = os.environ.get("LC_ALL") or os.environ.get("LANG") or "en"
    except Exception:
        name = "en"
    return name[:2] if name[:2] in LANGS else "en"


def texts(lang: str) -> dict:
    read = lambda l: json.loads((HERE / "langs" / f"{l}.json").read_text(encoding="utf-8"))
    return {**read("en"), **read(lang)}


def parse(code: str) -> dict | None:
    """Finds the three parts, also when more was copied along with them."""
    found = {k: re.search(rf"--{k}[ =]+[\"']?([^\s\"']+)", code) for k in ("server", "token", "ca")}
    if not all(found.values()):
        return None
    out = {k: m[1] for k, m in found.items()}
    return out if out["server"].startswith("https://") and re.fullmatch(r"[0-9a-fA-F]{64}", out["ca"]) else None


def command(code: dict, observe: bool) -> list:
    where = ["--in-place"] if (HERE / "in-place").exists() else []
    return [str(Path(sys.executable).with_name("python.exe") if os.name == "nt" else sys.executable), str(AGENT / "install.py"),
            "--server", code["server"], "--token", code["token"], "--ca", code["ca"], "--runtime", str(RUNTIME), *where, *(["--no-enforce"] if observe else [])]


def install(cmd: list) -> tuple:
    """(worked, output). Asks the operating system for administrator rights where this program does not have them."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    if os.name != "nt" and os.geteuid():
        if sys.platform == "darwin":
            line = "PYTHONDONTWRITEBYTECODE=1 " + shlex.join(cmd) + " 2>&1"
            cmd = ["osascript", "-e", "on run a", "-e", "do shell script (item 1 of a) with administrator privileges", "-e", "end run", line]
        else:
            cmd = ["pkexec", *cmd]
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, cwd=tempfile.gettempdir(), **NO_WINDOW)
        ok, out = r.returncode == 0, r.stdout.decode("utf-8", "replace").strip()
    except OSError as e:
        ok, out = False, str(e)
    try:
        LOG.write_text(re.sub(r"(--token )\S+", r"\1***", out) + "\n", encoding="utf-8")
    except OSError:
        pass
    return ok, out


def window() -> int:
    import tkinter as tk
    from tkinter import ttk
    sys.path.insert(0, str(AGENT))
    from crosslab_agent import brand
    brand.name_program()
    root = tk.Tk()
    brand.set_icon(root)
    root.title("CrossLab")
    root.configure(bg="white", padx=30, pady=24)
    root.resizable(False, False)
    # Tk on Linux cannot join Khmer and Lao letters, which makes them unreadable.
    langs = {k: v for k, v in LANGS.items() if not (sys.platform.startswith("linux") and k in ("km", "lo"))}
    state = {"lang": system_language(), "busy": False, "done": False}
    if state["lang"] not in langs:
        state["lang"] = "en"
    family = {"nt": "Segoe UI"}.get(os.name, "Helvetica Neue" if sys.platform == "darwin" else "Noto Sans")
    f, bold = (family, 11 if os.name == "nt" else 13), (family, 16 if os.name == "nt" else 19, "bold")
    label = lambda **k: tk.Label(root, bg="white", fg=k.pop("fg", "#1d232b"), font=k.pop("font", f), justify="left", wraplength=460, **k)

    head = tk.Frame(root, bg="white")
    head.pack(fill="x")
    try:
        logo = tk.PhotoImage(file=str(HERE / "logo.png"))
        tk.Label(head, image=logo, bg="white").pack(side="left", padx=(0, 14))
    except tk.TclError:
        logo = None
    title = tk.Label(head, bg="white", fg="#1d232b", font=bold)
    title.pack(side="left", padx=(0, 16))
    pick = tk.StringVar(value=langs[state["lang"]])
    menu = ttk.Combobox(head, textvariable=pick, values=list(langs.values()), state="readonly", width=11)
    menu.pack(side="right")
    intro = label()
    intro.pack(anchor="w", pady=(16, 6))
    box = tk.Text(root, height=5, width=58, font=("Consolas" if os.name == "nt" else "Menlo" if sys.platform == "darwin" else "monospace", 11), relief="solid", bd=1, wrap="char", bg="white", fg="#1d232b", insertbackground="#1d232b")
    box.pack(fill="x")
    watch = tk.BooleanVar()
    observe = tk.Checkbutton(root, variable=watch, bg="white", fg="#1d232b", activebackground="white", activeforeground="#1d232b", selectcolor="white", font=f)
    observe.pack(anchor="w", pady=(10, 0))
    note = label()
    note.pack(anchor="w", pady=(12, 0))
    bar = ttk.Progressbar(root, mode="indeterminate", length=460)
    button = tk.Label(root, bg="#1677ff", fg="white", font=(f[0], f[1], "bold"), pady=10, cursor="hand2", takefocus=1)
    button.pack(fill="x", pady=(14, 0), side="bottom")

    def show(key="", color="#5d6875", more=""):
        state["note"] = (key, color, more)
        t = texts(state["lang"])
        title.configure(text=t["title"])
        intro.configure(text=t["intro"])
        observe.configure(text=t["observe"])
        button.configure(text=t["close"] if state["done"] else t["installing"] if state["busy"] else t["install"])
        note.configure(text=(t[key] if key else "") + (f"\n{more}" if more else ""), fg=color)

    def language(_=None):
        state["lang"] = next(k for k, v in langs.items() if v == pick.get())
        show(*state["note"])

    def finished(ok, out):
        bar.stop()
        bar.pack_forget()
        state["busy"], state["done"] = False, ok
        show("done" if ok else "failed", "#14804a" if ok else "#b42332", "" if ok else out[-600:])

    def go(_=None):
        if state["busy"]:
            return
        if state["done"]:
            return root.destroy()
        code = parse(box.get("1.0", "end"))
        if not code:
            return show("bad_code", "#b42332")
        state["busy"] = True
        show("wait")
        bar.pack(pady=(12, 0))
        bar.start(12)
        result, box_text = [], [box.get("1.0", "end")]
        threading.Thread(target=lambda: result.append(install(command(code, watch.get() or "--no-enforce" in box_text[0]))), daemon=True).start()

        def look():  # Tk may only be touched from this thread
            finished(*result[0]) if result else root.after(200, look)
        look()

    root.protocol("WM_DELETE_WINDOW", lambda: None if state["busy"] else root.destroy())
    def paste(_=None):  # a new code replaces what was there
        try:
            text = root.clipboard_get()
        except tk.TclError:
            return "break"
        box.delete("1.0", "end")
        box.insert("1.0", text.strip())
        return "break"

    def select_all(_=None):
        box.tag_add("sel", "1.0", "end-1c")
        return "break"
    box.bind("<<Paste>>", paste)
    box.bind("<Command-a>" if sys.platform == "darwin" else "<Control-a>", select_all)
    menu.bind("<<ComboboxSelected>>", language)
    for e in ("<Button-1>", "<Return>", "<space>"):
        button.bind(e, go)
    show()
    box.focus_set()
    root.lift()
    root.mainloop()
    return 0 if state["done"] else 1


def main() -> int:
    # The .exe passes on what it was started with:  CrossLab-Agent-....exe /S /CODE="--server ... --token ... --ca ..."
    argv = ["--code=" + a[6:] if a.upper().startswith("/CODE=") else a for a in sys.argv[1:]]
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--code", help="connection code; installs without a window")
    p.add_argument("--no-enforce", action="store_true", help="observe only: never block or change anything")
    p.add_argument("--check", action="store_true", help="only see whether everything in this installer loads")
    a, _ = p.parse_known_args(argv)
    say = lambda s: print(s, flush=True) if sys.stdout else None
    if a.check:
        sys.path.insert(0, str(AGENT))
        import tkinter  # noqa: F401
        from crosslab_agent import VERSION, agent, desktop, session  # noqa: F401
        [texts(l) for l in LANGS]
        say(f"CrossLab agent {VERSION}, Python {sys.version.split()[0]}: everything loads")
        return 0
    if not a.code and "/S" not in [x.upper() for x in argv] and (os.name == "nt" or sys.platform == "darwin" or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return window()
    t = texts(system_language())
    code = parse(a.code or (input(t["intro"] + "\n> ") if sys.stdin and sys.stdin.isatty() else ""))
    if not code:
        say(t["bad_code"])
        return 2
    ok, out = install(command(code, a.no_enforce or "--no-enforce" in (a.code or "")))
    say(out)
    say(t["done" if ok else "failed"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
