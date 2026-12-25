"""Where things live on disk, and the event queue that survives being offline."""
from __future__ import annotations

import json
import os
import platform
import subprocess
import threading
import time
from pathlib import Path

SYSTEM = {"Windows": "windows", "Darwin": "macos"}.get(platform.system(), "linux")
OS_NAME = {"windows": "Windows", "macos": "macOS", "linux": "Linux"}[SYSTEM]


def is_admin() -> bool:
    if SYSTEM == "windows":
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return os.geteuid() == 0


def default_home() -> Path:
    if os.environ.get("CROSSLAB_AGENT_HOME"):
        return Path(os.environ["CROSSLAB_AGENT_HOME"])
    # The package is installed in <home>/app/crosslab_agent, so every process finds the same home.
    here = Path(__file__).resolve().parent.parent
    if here.name == "app":
        return here.parent
    return {"windows": Path(os.environ.get("ProgramData", "C:/ProgramData")) / "CrossLabAgent",
            "macos": Path("/Library/Application Support/CrossLabAgent"), "linux": Path("/opt/crosslab-agent")}[SYSTEM]


HOME = default_home()
DATA = HOME / "data"      # private: keys, queue
PUBLIC = HOME / "public"  # readable by the signed-in user: how to reach the local API
STATE, POLICY, QUEUE, TAMPER = DATA / "state.json", DATA / "policy.json", DATA / "queue.jsonl", DATA / "tamper.jsonl"
ALIVE, SESSION = DATA / "agent.alive", PUBLIC / "session.json"


def write(path: Path, data: str | bytes, mode=0o600) -> None:
    """Atomic: a power cut leaves the old file or the new one, never half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data.encode() if isinstance(data, str) else data)
        f.flush()
        os.fsync(f.fileno())
    _patient(lambda: os.replace(tmp, path))


def _patient(fn):
    """Windows refuses to replace a file that another process is reading, and to read one being replaced. It is over in a moment."""
    for wait in (0.02, 0.05, 0.1, 0.2, 0.5, 1):
        try:
            return fn()
        except PermissionError:
            if SYSTEM != "windows":
                raise
            time.sleep(wait)
    return fn()


def read_json(path: Path, default):
    try:
        return json.loads(_patient(path.read_text))
    except (OSError, ValueError):
        return default


def run(cmd: list[str], timeout=60, **kw) -> subprocess.CompletedProcess:
    if SYSTEM == "windows":
        kw.setdefault("creationflags", 0x08000000)  # no console window
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, **kw)


# Several at once make a small machine crawl, and then all of them run out of time.
_shells = threading.Semaphore(2)


def powershell(script: str, timeout=60):
    """Runs a PowerShell snippet and parses its JSON output; None when it fails or takes too long."""
    try:
        with _shells:
            r = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script], timeout)
        return json.loads(r.stdout) if r.stdout.strip() else None
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return None


class Queue:
    """Events wait here, in memory and on disk, until the server has confirmed them."""
    LIMIT = 50000

    def __init__(self, path: Path = QUEUE):
        self.path, self.lock = path, threading.Lock()
        self.items: list[dict] = []
        try:
            for line in path.read_text().splitlines():
                try:
                    self.items.append(json.loads(line))
                except ValueError:
                    pass  # a line cut short by a power loss
        except OSError:
            pass

    def add(self, *events: dict) -> None:
        at = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        events = [{"at": at, **e} for e in events]
        with self.lock:
            self.items += events
            if len(self.items) > self.LIMIT:
                self.items = self.items[-self.LIMIT:]
                self._rewrite()
                return
            with open(self.path, "a") as f:
                f.writelines(json.dumps(e) + "\n" for e in events)

    def _rewrite(self) -> None:
        write(self.path, "".join(json.dumps(e) + "\n" for e in self.items))

    def flush(self, send) -> None:
        """send(batch) must raise when the server did not take it."""
        while True:
            with self.lock:
                batch = self.items[:500]
            if not batch:
                return
            send(batch)
            with self.lock:
                self.items = self.items[len(batch):]
                self._rewrite()
