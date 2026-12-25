"""The small second program. It starts the agent, starts it again when someone kills it, puts deleted or
edited files back, undoes an update that does not start, and reports all of that. Standard library only,
so it keeps working when the agent's own dependencies are damaged."""
from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from .store import ALIVE, DATA, HOME, SYSTEM, TAMPER, read_json, write

APP = HOME / "app" / "crosslab_agent"
GOOD, PENDING, SELF_ALIVE = DATA / "good.zip", DATA / "update.pending", DATA / "watchdog.alive"
INSTALLED = Path(__file__).resolve().parent == APP.resolve()
RESTART_CODE = 42
_reported_at = 0.0
_silent = 0
# Started by the agent in place of one that was killed. It leaves again once the operating system runs one.
SPARE = os.environ.get("CROSSLAB_SPARE") == "1"


def pack() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(APP.glob("*.py")):
            z.writestr(zipfile.ZipInfo(f"crosslab_agent/{p.name}", (2020, 1, 1, 0, 0, 0)), p.read_bytes(), zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def contents(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}


def install_zip(data: bytes, pending=False) -> None:
    files = contents(data)
    if pending:
        write(PENDING, str(time.time()))
    for name, body in files.items():
        write(APP / name, body, 0o644)
    for p in APP.glob("*.py"):
        if p.name not in files:
            p.unlink()


def mark_good() -> None:
    """The agent calls this once it has reached the server: this version works."""
    if INSTALLED and (PENDING.exists() or not GOOD.exists()):
        write(GOOD, pack())
        PENDING.unlink(missing_ok=True)


def tamper(detail: str) -> None:
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        with open(TAMPER, "a") as f:
            f.write(json.dumps({"kind": "tamper", "detail": detail, "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())}) + "\n")
    except OSError:
        pass


def alive(path: Path) -> tuple[int, float]:
    """(pid, seconds since its last sign of life)"""
    d = read_json(path, {})
    return int(d.get("pid") or 0), time.time() - float(d.get("at") or 0)


def pid_running(pid: int) -> bool:
    if not pid:
        return False
    if SYSTEM == "windows":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def spawn(role: str, **more) -> subprocess.Popen:
    kw = {"creationflags": 0x08000000 | 0x200} if SYSTEM == "windows" else {"start_new_session": True}
    log = open(DATA / f"{role}.log", "ab")
    if log.tell() > 5_000_000:
        log.truncate(0)
    env = {**os.environ, "PYTHONPATH": str(HOME / "app"), "CROSSLAB_AGENT_HOME": str(HOME), "PYTHONDONTWRITEBYTECODE": "1", "CROSSLAB_SPARE": "0", **more}
    return subprocess.Popen([sys.executable, "-m", "crosslab_agent", role], stdout=log, stderr=log, stdin=subprocess.DEVNULL, cwd=str(HOME), env=env, **kw)


def check_watchdog(emit) -> None:
    """The agent watches back: whoever kills the watchdog gets it back too."""
    global _reported_at, _silent
    if not INSTALLED or not SELF_ALIVE.exists():
        return
    pid, age = alive(SELF_ALIVE)
    # After the computer slept, the last sign of life is old although nothing is wrong: give it time to show a new one.
    _silent = _silent + 1 if age > 30 else 0
    if (_silent > 4 or not pid_running(pid)) and time.time() - _reported_at > 60:
        _reported_at = time.time()
        emit({"kind": "tamper", "detail": "The watchdog was stopped; it has been started again"})
        spawn("watchdog", CROSSLAB_SPARE="1")


class Watchdog:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.adopted = 0
        self.started = 0.0
        self.crashes = 0
        self.good = GOOD.read_bytes() if GOOD.exists() else (pack() if APP.exists() else b"")
        self.stopping = False

    def start(self) -> None:
        pid, age = alive(ALIVE)
        # After a restart of the watchdog alone the agent is still there; take it over instead of starting a second one.
        if self.proc is None and age < 15 and pid_running(pid):
            self.adopted = pid
        else:
            self.proc, self.adopted = spawn("run"), 0
        self.started = time.time()

    def running(self) -> tuple[bool, int | None]:
        if self.adopted:
            return pid_running(self.adopted), None
        code = self.proc.poll() if self.proc else 1
        return code is None, code

    def kill(self) -> None:
        pid = self.adopted or (self.proc.pid if self.proc else 0)
        if pid and pid_running(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            for _ in range(20):
                if self.proc and not self.adopted and self.proc.poll() is not None or not pid_running(pid):
                    return
                time.sleep(0.25)
            try:
                os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            except OSError:
                pass

    def files_ok(self) -> bool:
        if PENDING.exists() or not self.good:
            return True
        want = contents(self.good)
        have = {p.name: p.read_bytes() for p in APP.glob("*.py")} if APP.exists() else {}
        return want == have

    def other(self) -> bool:
        """Is there another watchdog that this one has to make room for? Two would undo each other's updates."""
        pid, age = alive(SELF_ALIVE)
        return age < 15 and pid != os.getpid() and pid_running(pid) and (SPARE or not read_json(SELF_ALIVE, {}).get("spare"))

    def step(self) -> None:
        write(SELF_ALIVE, json.dumps({"pid": os.getpid(), "at": time.time(), "spare": SPARE}))
        if GOOD.exists() and not PENDING.exists():
            fresh = GOOD.read_bytes()
            if fresh != self.good:
                self.good = fresh
        if not self.files_ok():
            install_zip(self.good)
            write(GOOD, self.good)
            tamper("Agent files were deleted or changed; they have been restored")
        up, code = self.running()
        if up:
            if time.time() - self.started > 120:
                self.crashes = 0
            if time.time() - self.started > 180 and alive(ALIVE)[1] > 180:
                tamper("The agent was frozen; it has been restarted")
                self.kill()
                self.start()
            return
        if code == RESTART_CODE:  # it installed an update
            self.crashes = 0
            return self.start()
        self.crashes += 1
        if PENDING.exists() and self.crashes >= 3:
            install_zip(self.good)
            PENDING.unlink(missing_ok=True)
            tamper("The agent update did not start; the previous version is back")
        elif not PENDING.exists():
            tamper(f"The agent was stopped (exit code {code}); it has been started again")
        # At once after a kill, slower when it keeps failing by itself.
        time.sleep(min(60, 0 if self.crashes < 3 else 5 * self.crashes))
        self.start()

    def run(self) -> int:
        if self.other():
            return 0  # one is enough

        def stop(*_):
            self.stopping = True
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        self.start()
        last = time.time()
        while not self.stopping:
            if SPARE and self.other():
                return 0  # the agent goes on; the other one looks after it
            if time.time() - last > 60:  # the machine was asleep: old signs of life mean nothing
                self.started = time.time()
            last = time.time()
            try:
                self.step()
            except OSError as e:
                print(f"watchdog: {e}", flush=True)
            time.sleep(2)
        # The operating system is stopping the service (shutdown or uninstall): not tampering.
        SELF_ALIVE.unlink(missing_ok=True)
        self.kill()
        return 0


def main() -> int:
    return Watchdog().run()
