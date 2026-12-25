"""The machine's side of a remote terminal or remote screen. It never listens for anybody: when an admin starts a
session, the agent connects out to its server, the way it does for everything else."""
from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import signal
import threading
import time

from .store import SYSTEM

log = logging.getLogger("agent.remote")


# ---------- terminal ----------
class UnixShell:
    def __init__(self):
        import fcntl
        import pty
        import termios
        shell = next((s for s in (os.environ.get("SHELL"), shutil.which("bash"), shutil.which("zsh"), "/bin/sh") if s and os.path.exists(s) and not s.endswith("nologin")), "/bin/sh")
        home = os.path.expanduser("~")
        self.pid, self.fd = pty.fork()
        if not self.pid:  # the new process
            try:
                os.chdir(home if os.path.isdir(home) else "/")
                env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONDONTWRITEBYTECODE")}
                os.execvpe(shell, [shell, "-l"] if not shell.endswith("/sh") else [shell, "-i"], {**env, "TERM": "xterm-256color", "HOME": home})
            finally:
                os._exit(127)
        self._ioctl = lambda rows, cols: fcntl.ioctl(self.fd, termios.TIOCSWINSZ, __import__("struct").pack("HHHH", rows, cols, 0, 0))

    def read(self) -> bytes:
        try:
            return os.read(self.fd, 65536)
        except OSError:  # Linux reports the end of the shell this way
            return b""

    def write(self, text: str) -> None:
        data = text.encode()
        while data:
            data = data[os.write(self.fd, data):]

    def resize(self, rows: int, cols: int) -> None:
        self._ioctl(rows, cols)

    def close(self) -> None:
        for sig in (signal.SIGHUP, signal.SIGKILL):
            try:
                os.killpg(self.pid, sig)
            except OSError:
                pass
            for _ in range(10):
                try:
                    if os.waitpid(self.pid, os.WNOHANG)[0]:
                        break
                except ChildProcessError:
                    break
                time.sleep(0.05)
            else:
                continue
            break
        try:
            os.close(self.fd)
        except OSError:
            pass


class WindowsShell:
    def __init__(self):
        try:
            from winpty import PtyProcess
        except ImportError:
            raise RuntimeError("This agent was installed before remote terminals existed. Install it again on this machine.")
        self.p = PtyProcess.spawn([shutil.which("powershell") or "cmd.exe", "-NoLogo"], cwd=os.environ.get("SystemDrive", "C:") + "\\")

    def read(self) -> bytes:
        try:
            return self.p.read(65536).encode("utf-8", "replace")
        except EOFError:
            return b""

    def write(self, text: str) -> None:
        self.p.write(text)

    def resize(self, rows: int, cols: int) -> None:
        self.p.setwinsize(rows, cols)

    def close(self) -> None:
        self.p.close(force=True)


def terminal(ws) -> None:
    """Until the shell ends or the dashboard leaves."""
    shell = WindowsShell() if SYSTEM == "windows" else UnixShell()

    def output():
        try:
            while data := shell.read():
                ws.send(data)
        except Exception as e:
            log.debug("terminal output: %s", e)
        ws.close()
    threading.Thread(target=output, daemon=True, name="terminal").start()
    try:
        for raw in ws:
            m = json.loads(raw)
            if m.get("t") == "in":
                shell.write(str(m["d"])[:65536])
            elif m.get("t") == "size":
                shell.resize(max(2, min(int(m["r"]), 300)), max(10, min(int(m["c"]), 500)))
    finally:
        shell.close()


# ---------- screen ----------
class Screen:
    """Stands between the tray app, which is the only program that can see the desktop, and the server.
    The next picture is only taken after the last one was drawn, so a slow line gives fewer pictures, not a delay."""

    def __init__(self, ws, control: bool):
        self.ws, self.control = ws, control
        self.input: list[dict] = []
        self.lock = threading.Lock()
        self.drawn = threading.Event()
        self.drawn.set()
        self.monitor = 0
        self.over = threading.Event()
        self.last = time.time()

    def listen(self) -> None:
        try:
            for raw in self.ws:
                m = json.loads(raw)
                if m.get("t") == "drawn":
                    self.drawn.set()
                elif m.get("t") == "monitor":
                    self.monitor = max(0, min(int(m["n"]), 15))
                elif m.get("t") in ("mouse", "key", "text", "wheel") and self.control:
                    with self.lock:
                        # Only where the pointer ends up matters, not every step it took.
                        if m.get("a") == "move" and self.input and self.input[-1].get("a") == "move":
                            self.input.pop()
                        self.input = [*self.input, m][-500:]
        finally:
            self.over.set()
            self.drawn.set()

    def step(self, d: dict) -> dict:
        """One round of the tray app: hands in a picture (or none, when nothing changed), gets what to do next."""
        self.last = time.time()
        try:
            if d.get("state"):
                self.ws.send(json.dumps({"t": "state", "state": str(d["state"])[:20], "control": self.control, "monitors": int(d.get("monitors") or 1)}))
                if d["state"] != "accepted":
                    self.over.set()
                    self.ws.close()
            if d.get("image"):
                self.drawn.clear()
                self.ws.send(base64.b64decode(d["image"]))
                self.drawn.wait(3)
        except Exception as e:
            log.debug("screen: %s", e)
            self.over.set()
        with self.lock:
            todo, self.input = self.input, []
        return {"go": not self.over.is_set(), "input": todo, "monitor": self.monitor}


def screen(ws, local, payload: dict, control: bool) -> None:
    s = Screen(ws, control)
    local.screen = s
    local.outbox.append({"type": "remote_screen", "ask": payload.get("ask", True), "notice": payload.get("notice", "written"), "by": payload.get("by", ""), "reason": payload.get("reason", "")})

    def watch():  # the person signed out, or the tray app was closed
        while not s.over.wait(5):
            if time.time() - s.last > 60:
                s.over.set()
                ws.close()
    threading.Thread(target=watch, daemon=True, name="screen").start()
    try:
        s.listen()
    finally:
        s.over.set()
        if local.screen is s:
            local.screen = None


def run(agent, payload: dict) -> None:
    from websockets.exceptions import ConnectionClosed
    try:
        _session(agent, payload)
    except ConnectionClosed:
        pass  # the dashboard left: the usual end


def _session(agent, payload: dict) -> None:
    kind, id = payload["kind"], str(payload["session"])
    with agent.client.websocket(f"/remote/{id}") as ws:
        refuse = None
        if kind == "screen" and not agent.local.has_session and SYSTEM == "windows":
            from .service import start_session
            start_session()
            for _ in range(50):
                if agent.local.has_session:
                    break
                time.sleep(0.5)
        if kind == "terminal" and not agent.enforce:
            refuse = "This machine only observes and does not allow a terminal"
        elif kind == "screen" and not agent.local.has_session:
            refuse = "Nobody is signed in on this machine, so there is no screen to show"
        elif kind == "screen" and agent.local.screen:
            refuse = "Another screen session is open"
        if refuse:
            ws.send(json.dumps({"t": "refused", "reason": refuse}))
            return
        try:
            if kind == "terminal":
                agent.tell_user("remote_terminal", by=payload.get("by", ""), reason=payload.get("reason", ""))
                terminal(ws)
            else:
                screen(ws, agent.local, payload, agent.enforce)
        except RuntimeError as e:
            ws.send(json.dumps({"t": "refused", "reason": str(e)}))
