"""Carries out what the server asks for. Every function returns (exit code, output)."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import psutil

from .store import DATA, SYSTEM, run

MAX_OUTPUT = 60000


def _exec(cmd: list[str], timeout: int, env: dict | None = None) -> tuple[int, str]:
    kw = {"creationflags": 0x08000000} if SYSTEM == "windows" else {"start_new_session": True}
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env={**os.environ, **(env or {})}, **kw)
        try:
            code, note = p.wait(timeout), ""
        except subprocess.TimeoutExpired:
            # The script's children too, or a hung installer would live on.
            try:
                family = psutil.Process(p.pid).children(recursive=True)
            except psutil.Error:
                family = []
            for child in family:
                try:
                    child.kill()
                except psutil.Error:
                    pass
            p.kill()
            p.wait()
            code, note = -1, f"\nStopped: it ran longer than {timeout} seconds"
        size = out.seek(0, 2)
        out.seek(max(0, size - MAX_OUTPUT))
        return code, out.read().decode("utf-8", "replace") + note


def script(p: dict) -> tuple[int, str]:
    shell = p["shell"] if p["shell"] != "auto" else ("powershell" if SYSTEM == "windows" else "bash")
    ext = {"powershell": ".ps1", "bash": ".sh", "python": ".py"}[shell]
    folder = Path(tempfile.mkdtemp(prefix="job-", dir=DATA))
    try:
        f = folder / ("script" + ext)
        # Windows PowerShell 5 only reads UTF-8 correctly (Khmer text) when the file has a byte order mark.
        f.write_text(p["content"], encoding="utf-8-sig" if shell == "powershell" else "utf-8", newline=None if SYSTEM == "windows" else "\n")
        if shell == "powershell":
            exe = shutil.which("powershell") or shutil.which("pwsh")
            cmd = [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(f)] if exe else None
        elif shell == "bash":
            exe = shutil.which("bash") or shutil.which("sh")
            cmd = [exe, str(f)] if exe else None
        else:
            cmd = [sys.executable, str(f)]
        return _exec(cmd, p["timeout"]) if cmd else (127, f"{shell} is not installed on this machine")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def package(p: dict, client) -> tuple[int, str]:
    if p["platform"] != SYSTEM:
        return 1, f"This package is for {p['platform']}; this machine runs {SYSTEM}"
    folder = Path(tempfile.mkdtemp(prefix="pkg-", dir=DATA))
    try:
        f, args = folder / p["filename"], p["args"].split()
        client.download(f"/packages/{p['package_id']}", f, p["sha256"])
        cmd = {".msi": ["msiexec", "/i", str(f), "/qn", "/norestart", *args], ".exe": [str(f), *args], ".pkg": ["installer", "-pkg", str(f), "-target", "/"],
               ".deb": ["apt-get", "install", "-y", str(f)], ".rpm": ["dnf", "install", "-y", str(f)]}[f.suffix.lower()]
        code, out = _exec(cmd, p["timeout"], {"DEBIAN_FRONTEND": "noninteractive"})
        return (0, out + "\nA restart is needed to finish") if f.suffix.lower() == ".msi" and code == 3010 else (code, out)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _winget() -> str | None:
    """winget is a per-user app, so SYSTEM has to find it by its real path."""
    found = shutil.which("winget")
    if found:
        return found
    hits = sorted(Path(os.environ.get("ProgramFiles", "C:/Program Files"), "WindowsApps").glob("Microsoft.DesktopAppInstaller_*_x64__8wekyb3d8bbwe/winget.exe"))
    return str(hits[-1]) if hits else None


def _brew(args: list[str], timeout: int) -> tuple[int, str]:
    brew = next((b for b in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if Path(b).exists()), None)
    if not brew:
        return 127, "Homebrew is not installed"
    # Homebrew refuses to run as root; run it as the user who owns it.
    owner = Path(brew).owner()
    return _exec((["sudo", "-n", "-H", "-u", owner] if os.geteuid() == 0 else []) + [brew, *args], timeout)


def app(p: dict) -> tuple[int, str]:
    action, id, t = p["action"], p["id"], p["timeout"]
    if SYSTEM == "windows":
        exe = _winget()
        if not exe:
            return 127, "winget is not installed"
        agree = ["--accept-source-agreements"] + (["--accept-package-agreements"] if action != "uninstall" else [])
        return _exec([exe, action, "--id", id, "--exact", "--silent", "--disable-interactivity", *agree], t)
    if SYSTEM == "macos":
        return _brew([action, id], t)
    if shutil.which("apt-get"):
        if action != "uninstall":
            _exec(["apt-get", "update"], 600)
        verb = {"install": ["install"], "upgrade": ["install", "--only-upgrade"], "uninstall": ["remove"]}[action]
        return _exec(["apt-get", *verb, "-y", id], t, {"DEBIAN_FRONTEND": "noninteractive"})
    if shutil.which("dnf"):
        return _exec(["dnf", {"uninstall": "remove"}.get(action, action), "-y", id], t)
    return 127, "No supported package manager (apt, dnf)"


def os_update(p: dict) -> tuple[int, str]:
    if SYSTEM == "windows":
        exe = _winget()
        code, out = _exec([exe, "upgrade", "--all", "--silent", "--accept-source-agreements", "--accept-package-agreements", "--disable-interactivity"], p["timeout"]) if exe else (0, "winget is not installed\n")
        # The Windows Update COM API: security and quality updates, no extra modules needed.
        wu = ("$s=New-Object -ComObject Microsoft.Update.Session;$r=$s.CreateUpdateSearcher().Search('IsInstalled=0 and IsHidden=0 and Type=''Software''').Updates;"
              "if($r.Count -eq 0){'Windows is up to date';exit 0};$r|%{$_.AcceptEula();$_.Title};$d=$s.CreateUpdateDownloader();$d.Updates=$r;[void]$d.Download();"
              "$i=$s.CreateUpdateInstaller();$i.Updates=$r;$x=$i.Install();\"Result $($x.ResultCode), restart needed: $($x.RebootRequired)\";if($x.ResultCode -notin 2,3){exit 1}")
        code2, out2 = _exec(["powershell", "-NoProfile", "-NonInteractive", "-Command", wu], p["timeout"])
        return code or code2, out + "\n" + out2
    if SYSTEM == "macos":
        return _exec(["softwareupdate", "--install", "--all"], p["timeout"])
    env = {"DEBIAN_FRONTEND": "noninteractive"}
    if shutil.which("apt-get"):
        code, out = _exec(["apt-get", "update"], 600)
        code2, out2 = _exec(["apt-get", "upgrade", "-y"], p["timeout"], env)
        return code or code2, out + out2
    return _exec(["dnf", "upgrade", "-y"], p["timeout"])


def _sleep() -> None:
    if SYSTEM == "windows":
        run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "Add-Type -AssemblyName System.Windows.Forms; [void][System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"])
    else:
        run(["pmset", "sleepnow"] if SYSTEM == "macos" else ["systemctl", "suspend"])


def sleep(p: dict) -> tuple[int, str]:
    # A moment later, so that the result still reaches the server.
    threading.Timer(5, _sleep).start()
    return 0, "Goes to sleep in 5 seconds"


def power(kind: str, delay: int) -> tuple[int, str]:
    if SYSTEM == "windows":
        r = run(["shutdown", "/r" if kind == "restart" else "/s", "/t", str(delay)])
    else:
        r = run(["shutdown", "-r" if kind == "restart" else "-h", f"+{max(1, round(delay / 60))}" if delay else "now"])
    return r.returncode, (r.stdout + r.stderr).strip() or f"{kind} in {delay} seconds"


def wol(p: dict) -> tuple[int, str]:
    packet = b"\xff" * 6 + bytes.fromhex(p["mac"].replace(":", "").replace("-", "")) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(packet, (p["broadcast"], 9))
    return 0, f"Wake-on-LAN sent to {p['mac']}"
