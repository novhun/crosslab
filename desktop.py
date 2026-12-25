#!/usr/bin/env python3
"""CrossLab Desktop Launcher.

Start, stop, restart, monitor logs, and open the CrossLab Server & Web Dashboard
in a standalone desktop window or your default web browser.

Usage:
  python desktop.py              # open the launcher window
  python desktop.py --start      # open window and start the server automatically
  python desktop.py --start --open  # start server and open dashboard when ready
  python desktop.py --check      # print detected configuration and server status (no GUI)
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

IS_WINDOWS = os.name == "nt"
IS_MAC = sys.platform == "darwin"
FROZEN = bool(getattr(sys, "frozen", False))
ASSET_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
SETTINGS_FILE = Path.home() / ".crosslab-desktop.json"


def is_crosslab_root(path: Path) -> bool:
    return (path / "server/app/cli.py").exists()


def load_saved_root() -> Path | None:
    try:
        if SETTINGS_FILE.exists():
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            raw = data.get("root")
            if raw:
                p = Path(raw).expanduser().resolve()
                if is_crosslab_root(p):
                    return p
    except (OSError, json.JSONDecodeError):
        pass
    return None


def save_root(path: Path) -> None:
    try:
        SETTINGS_FILE.write_text(json.dumps({"root": str(path.resolve())}, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def detect_root(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_root = os.environ.get("CROSSLAB_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    if not FROZEN:
        return Path(__file__).resolve().parent
    exe_dir = Path(sys.executable).resolve().parent
    candidates = [exe_dir]
    # Walk out of macOS "CrossLab Desktop.app/Contents/MacOS"
    if exe_dir.name == "MacOS" and exe_dir.parent.name == "Contents":
        candidates.append(exe_dir.parent.parent.parent)
    saved = load_saved_root()
    if saved:
        candidates.insert(0, saved)
    candidates.append(Path.cwd().resolve())
    for c in candidates:
        if is_crosslab_root(c):
            return c
    return saved or exe_dir


ROOT = detect_root()
SERVER_DIR = ROOT / "server"
WEB_DIR = ROOT / "web"
DATA_DIR = SERVER_DIR / "data"
VERSION_FILE = ROOT / "VERSION"
ENV_FILE = SERVER_DIR / ".env"


def set_root(path: Path) -> None:
    global ROOT, SERVER_DIR, WEB_DIR, DATA_DIR, VERSION_FILE, ENV_FILE
    ROOT = path.resolve()
    SERVER_DIR = ROOT / "server"
    WEB_DIR = ROOT / "web"
    DATA_DIR = SERVER_DIR / "data"
    VERSION_FILE = ROOT / "VERSION"
    ENV_FILE = SERVER_DIR / ".env"


def read_version() -> str:
    for candidate in (VERSION_FILE, ASSET_ROOT / "VERSION"):
        try:
            text = candidate.read_text(encoding="utf-8").strip()
            if text:
                return text
        except OSError:
            continue
    return "0.0.0"


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                values[key] = val
    except OSError:
        pass
    return values


def get_setting(env_values: dict[str, str], key: str, default: str) -> str:
    return os.environ.get(key) or env_values.get(key) or default


def detect_server_python() -> Path | None:
    candidates = (
        [SERVER_DIR / ".venv/Scripts/python.exe", SERVER_DIR / ".venv/Scripts/python"]
        if IS_WINDOWS
        else [SERVER_DIR / ".venv/bin/python", SERVER_DIR / ".venv/bin/python3"]
    )
    for c in candidates:
        if c.exists():
            return c
    return None


def get_lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def read_config() -> dict:
    env = load_env(ENV_FILE)
    admin_host = get_setting(env, "CROSSLAB_ADMIN_HOST", "127.0.0.1")
    admin_port = int(get_setting(env, "CROSSLAB_ADMIN_PORT", "8000"))
    agent_host = get_setting(env, "CROSSLAB_AGENT_HOST", "0.0.0.0")
    agent_port = int(get_setting(env, "CROSSLAB_AGENT_PORT", "8443"))
    public_host = get_setting(env, "CROSSLAB_PUBLIC_HOST", "")
    mobile_port = int(get_setting(env, "CROSSLAB_MOBILE_PORT", "0"))
    mobile_url = get_setting(env, "CROSSLAB_MOBILE_URL", "")

    admin_tls = admin_host not in ("127.0.0.1", "localhost", "::1")
    open_host = "127.0.0.1" if admin_host in ("0.0.0.0", "::", "") else admin_host
    scheme = "https" if admin_tls else "http"
    dashboard_url = f"{scheme}://{open_host}:{admin_port}"
    agent_url = f"https://{public_host or get_lan_ip()}:{agent_port}"
    mobile_link = (mobile_url.rstrip("/") or f"https://{public_host or get_lan_ip()}:{mobile_port}") if mobile_port else ""

    return {
        "version": read_version(),
        "admin_host": admin_host,
        "admin_port": admin_port,
        "open_host": open_host,
        "agent_host": agent_host,
        "agent_port": agent_port,
        "dashboard_url": dashboard_url,
        "agent_url": agent_url,
        "mobile_link": mobile_link,
        "server_python": detect_server_python(),
        "web_ready": (WEB_DIR / "dist/index.html").exists(),
    }


def is_port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    target = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    try:
        with socket.create_connection((target, port), timeout=timeout):
            return True
    except OSError:
        return False


def find_app_browser() -> list[str] | None:
    """Find a Chromium-based browser that supports --app=<url> standalone window mode."""
    if IS_MAC:
        apps = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
        for exe in apps:
            if Path(exe).exists():
                return [exe]
        return None
    if IS_WINDOWS:
        names = ["chrome.exe", "msedge.exe", "brave.exe", "chromium.exe"]
        known = [
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Microsoft/Edge/Application/msedge.exe",
        ]
        for name in names:
            found = shutil.which(name)
            if found:
                return [found]
        for p in known:
            if p.exists():
                return [str(p)]
        return None
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        found = shutil.which(name)
        if found:
            return [found]
    return None


def open_dashboard_window(url: str) -> tuple[bool, str]:
    """Open the dashboard in a standalone browser app window if available, else default browser."""
    browser_cmd = find_app_browser()
    if browser_cmd:
        try:
            args = [*browser_cmd, f"--app={url}"]
            kwargs: dict = {
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if IS_WINDOWS:
                kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
            else:
                kwargs["start_new_session"] = True
            subprocess.Popen(args, **kwargs)
            return True, f"Opened desktop window via {Path(browser_cmd[0]).name}"
        except OSError:
            pass
    webbrowser.open(url)
    return True, "Opened in default browser"


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if IS_MAC:
        subprocess.Popen(["open", str(path)])
    elif IS_WINDOWS:
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])


def cmd_check() -> int:
    cfg = read_config()
    running = is_port_open(cfg["open_host"], cfg["admin_port"])
    py = cfg["server_python"]
    app_browser = find_app_browser()
    print(f"CrossLab {cfg['version']}")
    print(f"  Dashboard:   {cfg['dashboard_url']} ({'running' if running else 'stopped'})")
    print(f"  Agents:      {cfg['agent_url']}")
    if cfg["mobile_link"]:
        print(f"  Phones:      {cfg['mobile_link']}")
    print(f"  Server venv: {py if py else 'MISSING (create server/.venv)'}")
    print(f"  Web build:   {'ready' if cfg['web_ready'] else 'MISSING (run npm run build in web/)'}")
    print(f"  App window:  {Path(app_browser[0]).name if app_browser else 'fallback to default browser'}")
    return 0


def run_gui(auto_start: bool, auto_open: bool) -> int:
    import tkinter as tk
    from tkinter import font as tkfont
    from tkinter import messagebox, ttk

    cfg = read_config()

    class Launcher:
        def __init__(self, root: tk.Tk) -> None:
            self.root = root
            self.cfg = cfg
            self.proc: subprocess.Popen | None = None
            self.build_proc: subprocess.Popen | None = None
            self.log_queue: queue.Queue[str] = queue.Queue()
            self.stopping = False
            self.open_when_ready = auto_open
            self.auto_scroll = tk.BooleanVar(value=True)
            self.logo_img = None
            self.status_key = "stopped"

            self.root.title(f"CrossLab {self.cfg['version']} – Desktop Launcher")
            self.root.geometry("820x580")
            self.root.minsize(700, 480)
            self.root.configure(bg="#f4f6f9")
            self.root.protocol("WM_DELETE_WINDOW", self.on_close)

            self._setup_style()
            self._build_ui()
            self._append_log(f"CrossLab Desktop Launcher v{self.cfg['version']}\n")
            self._append_log(f"Workspace: {ROOT}\n")
            if not self.cfg["server_python"]:
                self._append_log("WARNING: server/.venv not found. Create it before starting the server.\n")
            if not self.cfg["web_ready"]:
                self._append_log("WARNING: web/dist/index.html not found. Click 'Build Web' first.\n")

            self.root.after(100, self._drain_logs)
            self.root.after(200, self._poll_status)

            if auto_start:
                self.root.after(300, self.start_server)
            elif auto_open and is_port_open(self.cfg["open_host"], self.cfg["admin_port"]):
                self.root.after(350, self.open_app_window)

        def _setup_style(self) -> None:
            style = ttk.Style()
            try:
                if "clam" in style.theme_names():
                    style.theme_use("clam")
            except tk.TclError:
                pass
            style.configure("TFrame", background="#f4f6f9")
            style.configure("Card.TFrame", background="#ffffff", relief="flat")
            style.configure("TLabel", background="#f4f6f9", foreground="#1f2937")
            style.configure("Card.TLabel", background="#ffffff", foreground="#1f2937")
            style.configure("Muted.TLabel", background="#ffffff", foreground="#6b7280")
            style.configure("Action.TButton", padding=(12, 7))
            style.configure("Primary.TButton", padding=(14, 7))

        def _load_logo(self):
            logo_candidates = [
                SERVER_DIR / "app/mobile/logo.png",
                ASSET_ROOT / "server/app/mobile/logo.png",
                WEB_DIR / "src/images/logo-large.png",
            ]
            path = next((p for p in logo_candidates if p.exists()), None)
            if not path:
                return None
            try:
                from PIL import Image, ImageTk

                img = Image.open(path).convert("RGBA")
                img.thumbnail((44, 44))
                self.logo_img = ImageTk.PhotoImage(img)
                return self.logo_img
            except Exception:
                return None

        def _build_ui(self) -> None:
            outer = ttk.Frame(self.root, padding=14)
            outer.pack(fill="both", expand=True)

            # Header card
            header = tk.Frame(outer, bg="#ffffff", highlightbackground="#e5e7eb", highlightthickness=1, padx=16, pady=12)
            header.pack(fill="x", pady=(0, 10))

            left = tk.Frame(header, bg="#ffffff")
            left.pack(side="left", fill="x", expand=True)

            logo = self._load_logo()
            if logo is not None:
                tk.Label(left, image=logo, bg="#ffffff").pack(side="left", padx=(0, 12))

            titles = tk.Frame(left, bg="#ffffff")
            titles.pack(side="left")
            tk.Label(titles, text=f"CrossLab  v{self.cfg['version']}", font=("TkDefaultFont", 16, "bold"), bg="#ffffff", fg="#111827").pack(anchor="w")
            tk.Label(titles, text="Server & Web Dashboard Control", font=("TkDefaultFont", 10), bg="#ffffff", fg="#6b7280").pack(anchor="w")

            self.status_badge = tk.Label(
                header,
                text="●  Stopped",
                font=("TkDefaultFont", 10, "bold"),
                bg="#f3f4f6",
                fg="#4b5563",
                padx=12,
                pady=5,
            )
            self.status_badge.pack(side="right")

            # Connection info card
            info = tk.Frame(outer, bg="#ffffff", highlightbackground="#e5e7eb", highlightthickness=1, padx=16, pady=10)
            info.pack(fill="x", pady=(0, 10))

            def add_info_row(row: int, label: str, value: str) -> None:
                tk.Label(info, text=label, bg="#ffffff", fg="#6b7280", font=("TkDefaultFont", 10), width=12, anchor="w").grid(row=row, column=0, sticky="w", pady=2)
                val_lbl = tk.Label(info, text=value, bg="#ffffff", fg="#111827", font=("TkFixedFont", 10), anchor="w")
                val_lbl.grid(row=row, column=1, sticky="w", pady=2)
                if label == "Dashboard":
                    val_lbl.configure(fg="#2563eb", cursor="hand2")
                    val_lbl.bind("<Button-1>", lambda _e: self.open_app_window())

            add_info_row(0, "Dashboard", self.cfg["dashboard_url"])
            add_info_row(1, "Agents", self.cfg["agent_url"])
            next_row = 2
            if self.cfg["mobile_link"]:
                add_info_row(next_row, "Phones", self.cfg["mobile_link"])
                next_row += 1
            add_info_row(next_row, "Folder", str(ROOT))
            self.root_status_lbl = info.grid_slaves(row=next_row, column=1)[0]
            next_row += 1
            add_info_row(next_row, "Web build", "Ready (web/dist)" if self.cfg["web_ready"] else "Missing (click Build Web)")
            self.web_status_lbl = info.grid_slaves(row=next_row, column=1)[0]
            self.dashboard_lbl = info.grid_slaves(row=0, column=1)[0]
            self.agent_lbl = info.grid_slaves(row=1, column=1)[0]

            # Controls bar
            controls = ttk.Frame(outer)
            controls.pack(fill="x", pady=(0, 10))

            self.btn_start = ttk.Button(controls, text="▶  Start Server", style="Primary.TButton", command=self.start_server)
            self.btn_start.pack(side="left", padx=(0, 6))

            self.btn_stop = ttk.Button(controls, text="■  Stop", style="Action.TButton", command=self.stop_server)
            self.btn_stop.pack(side="left", padx=(0, 6))

            self.btn_restart = ttk.Button(controls, text="↻  Restart", style="Action.TButton", command=self.restart_server)
            self.btn_restart.pack(side="left", padx=(0, 12))

            self.btn_open_app = ttk.Button(controls, text="Open Dashboard Window", style="Primary.TButton", command=self.open_app_window)
            self.btn_open_app.pack(side="left", padx=(0, 6))

            self.btn_open_browser = ttk.Button(controls, text="Open in Browser", style="Action.TButton", command=self.open_in_browser)
            self.btn_open_browser.pack(side="left", padx=(0, 6))

            if not self.cfg["web_ready"]:
                self.btn_build_web = ttk.Button(controls, text="Build Web", style="Action.TButton", command=self.build_web)
                self.btn_build_web.pack(side="right")
            else:
                self.btn_build_web = None

            # Secondary utility bar
            utils = ttk.Frame(outer)
            utils.pack(fill="x", pady=(0, 6))

            tk.Label(utils, text="Server output", bg="#f4f6f9", fg="#374151", font=("TkDefaultFont", 10, "bold")).pack(side="left")

            ttk.Button(utils, text="Clear Log", command=self.clear_log).pack(side="right", padx=(4, 0))
            ttk.Button(utils, text="Copy Log", command=self.copy_log).pack(side="right", padx=(4, 0))
            ttk.Button(utils, text="Choose Folder", command=self.choose_folder).pack(side="right", padx=(4, 0))
            ttk.Button(utils, text="Data Folder", command=lambda: open_folder(DATA_DIR)).pack(side="right", padx=(4, 0))
            ttk.Button(utils, text="Copy URL", command=self.copy_url).pack(side="right", padx=(4, 0))
            ttk.Checkbutton(utils, text="Auto-scroll", variable=self.auto_scroll).pack(side="right", padx=(0, 10))

            # Log viewer
            log_frame = tk.Frame(outer, bg="#0f172a", highlightbackground="#cbd5e1", highlightthickness=1)
            log_frame.pack(fill="both", expand=True)

            mono = tkfont.nametofont("TkFixedFont")
            self.log_text = tk.Text(
                log_frame,
                bg="#0f172a",
                fg="#e2e8f0",
                insertbackground="#e2e8f0",
                font=mono,
                wrap="word",
                relief="flat",
                padx=10,
                pady=8,
                state="disabled",
            )
            scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
            self.log_text.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            self.log_text.pack(side="left", fill="both", expand=True)

            # Footer
            footer = tk.Label(
                outer,
                text="Tip: On first launch, check the server output above for the admin setup code.",
                bg="#f4f6f9",
                fg="#6b7280",
                font=("TkDefaultFont", 9),
                anchor="w",
            )
            footer.pack(fill="x", pady=(6, 0))

        def _set_status(self, key: str, text: str, bg: str, fg: str) -> None:
            self.status_key = key
            self.status_badge.configure(text=f"●  {text}", bg=bg, fg=fg)
            managed = self.proc is not None and self.proc.poll() is None
            port_up = key in ("running", "external")
            self.btn_start.configure(state="disabled" if (managed or port_up or key == "starting") else "normal")
            self.btn_stop.configure(state="normal" if (managed and key != "stopping") else "disabled")
            self.btn_restart.configure(state="normal" if managed else "disabled")
            self.btn_open_app.configure(state="normal" if port_up else "disabled")
            self.btn_open_browser.configure(state="normal" if port_up else "disabled")

        def _append_log(self, text: str) -> None:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", text)
            if self.auto_scroll.get():
                self.log_text.see("end")
            self.log_text.configure(state="disabled")

        def _drain_logs(self) -> None:
            chunks: list[str] = []
            try:
                while True:
                    chunks.append(self.log_queue.get_nowait())
            except queue.Empty:
                pass
            if chunks:
                self._append_log("".join(chunks))
            self.root.after(120, self._drain_logs)

        def _stream_process(self, proc: subprocess.Popen, label: str = "") -> None:
            assert proc.stdout is not None
            for line in iter(proc.stdout.readline, ""):
                self.log_queue.put(f"{label}{line}")
            proc.stdout.close()
            rc = proc.wait()
            if proc is self.proc:
                self.log_queue.put(f"\n[server exited with code {rc}]\n")
                self.stopping = False
            elif proc is self.build_proc:
                self.log_queue.put(f"\n[web build exited with code {rc}]\n")
                self.build_proc = None
                if rc == 0 and (WEB_DIR / "dist/index.html").exists():
                    self.cfg["web_ready"] = True
                    self.root.after(0, self._mark_web_ready)

        def _mark_web_ready(self) -> None:
            self.web_status_lbl.configure(text="Ready (web/dist)")
            if self.btn_build_web is not None:
                self.btn_build_web.destroy()
                self.btn_build_web = None

        def _poll_status(self) -> None:
            managed_alive = self.proc is not None and self.proc.poll() is None
            port_up = is_port_open(self.cfg["open_host"], self.cfg["admin_port"])

            if self.stopping and managed_alive:
                self._set_status("stopping", "Stopping…", "#fef3c7", "#92400e")
            elif managed_alive and port_up:
                self._set_status("running", "Running", "#dcfce7", "#166534")
                if self.open_when_ready:
                    self.open_when_ready = False
                    self.open_app_window()
            elif managed_alive:
                self._set_status("starting", "Starting…", "#dbeafe", "#1e40af")
            elif port_up:
                self._set_status("external", "Running (External)", "#dcfce7", "#166534")
            else:
                self._set_status("stopped", "Stopped", "#f3f4f6", "#4b5563")

            self.root.after(450, self._poll_status)

        def start_server(self) -> None:
            if self.proc is not None and self.proc.poll() is None:
                return
            if is_port_open(self.cfg["open_host"], self.cfg["admin_port"]):
                self._append_log(f"\n[info] Something is already listening on {self.cfg['dashboard_url']}.\n")
                return
            py = self.cfg["server_python"]
            if not py:
                messagebox.showerror(
                    "Python environment missing",
                    "server/.venv was not found.\n\nRun in terminal:\n  cd server\n  python3.12 -m venv .venv\n  .venv/bin/pip install -r requirements.txt",
                )
                return

            self.stopping = False
            env = {**os.environ, "PYTHONUNBUFFERED": "1"}
            kwargs: dict = {
                "cwd": str(SERVER_DIR),
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "stdin": subprocess.DEVNULL,
                "text": True,
                "bufsize": 1,
                "env": env,
            }
            if IS_WINDOWS:
                kwargs["creationflags"] = 0x00000200 | 0x08000000  # NEW_PROCESS_GROUP | NO_WINDOW
            else:
                kwargs["start_new_session"] = True

            self._append_log(f"\n==> Starting server: {py} -m app.cli run\n")
            try:
                self.proc = subprocess.Popen([str(py), "-m", "app.cli", "run"], **kwargs)
            except OSError as e:
                messagebox.showerror("Could not start server", str(e))
                self._append_log(f"[error] {e}\n")
                return

            self._set_status("starting", "Starting…", "#dbeafe", "#1e40af")
            threading.Thread(target=self._stream_process, args=(self.proc,), daemon=True).start()

        def _terminate_proc(self, proc: subprocess.Popen, wait_sec: float = 5.0) -> None:
            try:
                if IS_WINDOWS:
                    proc.terminate()
                else:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except (OSError, ProcessLookupError):
                return
            deadline = time.monotonic() + wait_sec
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    return
                time.sleep(0.1)
            try:
                if IS_WINDOWS:
                    proc.kill()
                else:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (OSError, ProcessLookupError):
                pass

        def stop_server(self, after_stop=None) -> None:
            proc = self.proc
            if proc is None or proc.poll() is not None:
                if after_stop:
                    after_stop()
                return
            self.stopping = True
            self._set_status("stopping", "Stopping…", "#fef3c7", "#92400e")
            self._append_log("\n==> Stopping server...\n")

            def worker() -> None:
                self._terminate_proc(proc)
                self.stopping = False
                if after_stop:
                    self.root.after(150, after_stop)

            threading.Thread(target=worker, daemon=True).start()

        def restart_server(self) -> None:
            self.stop_server(after_stop=self.start_server)

        def build_web(self) -> None:
            if self.build_proc is not None:
                return
            npm = shutil.which("npm")
            if not npm:
                messagebox.showerror("npm not found", "Install Node.js 22+ to build the web dashboard.")
                return
            self._append_log("\n==> Building web dashboard (npm run build)...\n")
            try:
                self.build_proc = subprocess.Popen(
                    [npm, "run", "build"],
                    cwd=str(WEB_DIR),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                )
            except OSError as e:
                messagebox.showerror("Build failed", str(e))
                return
            threading.Thread(target=self._stream_process, args=(self.build_proc, "[web] "), daemon=True).start()

        def open_app_window(self) -> None:
            ok, msg = open_dashboard_window(self.cfg["dashboard_url"])
            self._append_log(f"[ui] {msg}: {self.cfg['dashboard_url']}\n")
            if not ok:
                messagebox.showwarning("Open Dashboard", msg)

        def open_in_browser(self) -> None:
            webbrowser.open(self.cfg["dashboard_url"])
            self._append_log(f"[ui] Opened in default browser: {self.cfg['dashboard_url']}\n")

        def copy_url(self) -> None:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.cfg["dashboard_url"])
            self._append_log(f"[ui] Copied URL: {self.cfg['dashboard_url']}\n")

        def copy_log(self) -> None:
            text = self.log_text.get("1.0", "end-1c")
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

        def choose_folder(self) -> None:
            from tkinter import filedialog

            chosen = filedialog.askdirectory(title="Select CrossLab Project Folder", initialdir=str(ROOT))
            if not chosen:
                return
            path = Path(chosen).resolve()
            if not is_crosslab_root(path):
                messagebox.showerror(
                    "Invalid folder",
                    f"Could not find server/app/cli.py inside:\n{path}\n\nSelect your CrossLab folder.",
                )
                return
            if self.proc is not None and self.proc.poll() is None:
                messagebox.showwarning("Server running", "Stop the running server before switching folders.")
                return
            set_root(path)
            save_root(path)
            self.cfg = read_config()
            self.root_status_lbl.configure(text=str(ROOT))
            self.dashboard_lbl.configure(text=self.cfg["dashboard_url"])
            self.agent_lbl.configure(text=self.cfg["agent_url"])
            self.web_status_lbl.configure(text="Ready (web/dist)" if self.cfg["web_ready"] else "Missing (click Build Web)")
            self._append_log(f"\n[ui] Switched CrossLab folder to: {ROOT}\n")

        def clear_log(self) -> None:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.configure(state="disabled")

        def on_close(self) -> None:
            if self.proc is not None and self.proc.poll() is None:
                answer = messagebox.askyesnocancel(
                    "Quit CrossLab Launcher",
                    "The CrossLab server is still running.\n\nStop the server before closing?",
                )
                if answer is None:
                    return
                if answer:
                    self._terminate_proc(self.proc, wait_sec=4.0)
            self.root.destroy()

    root = tk.Tk()
    Launcher(root)
    root.mainloop()
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", help="path to the CrossLab project folder (contains server/ and web/)")
    p.add_argument("--start", action="store_true", help="start the server automatically on launch")
    p.add_argument("--open", action="store_true", help="open the dashboard window once the server is ready")
    p.add_argument("--check", action="store_true", help="print detected configuration and server status without opening a window")
    a = p.parse_args()
    if a.root:
        set_root(detect_root(a.root))
    if ROOT.exists():
        os.chdir(ROOT)
    if a.check:
        return cmd_check()
    try:
        return run_gui(auto_start=a.start, auto_open=a.open)
    except ImportError as e:
        if "tkinter" in str(e).lower():
            sys.exit(
                "tkinter is required for the desktop launcher.\n"
                "  macOS:  brew install python-tk\n"
                "  Ubuntu: sudo apt install python3-tk\n"
                "  Or run with server/.venv/bin/python desktop.py"
            )
        raise


if __name__ == "__main__":
    raise SystemExit(main())
