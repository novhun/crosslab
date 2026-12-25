"""Registers the watchdog with the operating system and the tray app with every user's sign-in."""
from __future__ import annotations

import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .store import DATA, HOME, PUBLIC, SYSTEM, run

LABEL = "org.crosslab.agent"
UNIT = Path("/etc/systemd/system/crosslab-agent.service")
OPENRC = Path("/etc/init.d/crosslab-agent")
CRON = Path("/etc/cron.d/crosslab-agent")
AUTOSTART = Path("/etc/xdg/autostart/crosslab-session.desktop")
DAEMON = Path(f"/Library/LaunchDaemons/{LABEL}.plist")
SESSION_AGENT = Path(f"/Library/LaunchAgents/{LABEL}.session.plist")
RUN_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"

TASK = r"""
$ErrorActionPreference='Stop'
$a = New-ScheduledTaskAction -Execute $env:CL_PY -Argument '-m crosslab_agent watchdog' -WorkingDirectory $env:CL_APP
# The second trigger starts it again within a minute if someone ends the task.
$t = @((New-ScheduledTaskTrigger -AtStartup), (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)))
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
$p = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -RunLevel Highest
Register-ScheduledTask -TaskName 'CrossLab Agent' -Action $a -Trigger $t -Settings $s -Principal $p -Force | Out-Null
Start-ScheduledTask -TaskName 'CrossLab Agent'"""


def _check(r) -> None:
    if r.returncode:
        raise SystemExit(f"{r.args[0]} failed: {(r.stderr or r.stdout).strip()[:500]}")


def protect() -> None:
    """Only administrators may change the agent; keys are not readable by others at all."""
    PUBLIC.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)
    if SYSTEM == "windows":
        # Well-known SIDs, because the group names are translated: SYSTEM, Administrators, Users.
        _check(run(["icacls", str(HOME), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-32-545:(OI)(CI)RX"]))
        _check(run(["icacls", str(DATA), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"]))
    else:
        os.chmod(HOME, 0o755)
        os.chmod(DATA, 0o700)
        os.chmod(PUBLIC, 0o755)


def _linux_service(env: dict) -> None:
    if Path("/run/systemd/system").exists():
        UNIT.write_text("[Unit]\nDescription=CrossLab agent watchdog\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\n"
                        + "".join(f'Environment="{k}={v}"\n' for k, v in env.items())
                        # KillMode=process: killing the watchdog must not take the agent down with it.
                        + f'ExecStart="{sys.executable}" -m crosslab_agent watchdog\nRestart=always\nRestartSec=2\nKillMode=process\n\n[Install]\nWantedBy=multi-user.target\n')
        _check(run(["systemctl", "daemon-reload"]))
        _check(run(["systemctl", "enable", "--now", "crosslab-agent"]))
    elif shutil.which("rc-update"):  # Alpine, Gentoo
        OPENRC.write_text("#!/sbin/openrc-run\ndescription='CrossLab agent watchdog'\nsupervisor=supervise-daemon\nrespawn_delay=2\nrespawn_max=0\n"
                          + "".join(f"export {k}='{v}'\n" for k, v in env.items())
                          + f"command='{sys.executable}'\ncommand_args='-m crosslab_agent watchdog'\ndirectory='{HOME}'\ndepend() {{ need localmount; after net firewall; }}\n")
        OPENRC.chmod(0o755)
        _check(run(["rc-update", "add", "crosslab-agent", "default"]))
        _check(run(["rc-service", "crosslab-agent", "restart"]))
    else:
        # No service manager we know: cron starts it at boot and looks after it; a second watchdog ends by itself.
        line = " ".join(f"{k}='{v}'" for k, v in env.items()) + f" '{sys.executable}' -m crosslab_agent watchdog >/dev/null 2>&1"
        if CRON.parent.exists():
            CRON.write_text(f"@reboot root {line}\n* * * * * root {line}\n")
        else:
            print("No service manager was found: the agent runs now, but does not start by itself after a reboot", file=sys.stderr)
        from .watchdog import spawn
        spawn("watchdog")


def install() -> None:
    env = {"PYTHONPATH": str(HOME / "app"), "CROSSLAB_AGENT_HOME": str(HOME), "PYTHONDONTWRITEBYTECODE": "1"}
    if SYSTEM == "linux":
        _linux_service(env)
        AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART.write_text(f'[Desktop Entry]\nType=Application\nName=CrossLab\nExec=env PYTHONPATH="{HOME}/app" CROSSLAB_AGENT_HOME="{HOME}" "{sys.executable}" -m crosslab_agent session\nX-GNOME-Autostart-enabled=true\n')
    elif SYSTEM == "macos":
        base = {"EnvironmentVariables": env, "RunAtLoad": True, "KeepAlive": True}
        DAEMON.write_bytes(plistlib.dumps({**base, "Label": LABEL, "ProgramArguments": [sys.executable, "-m", "crosslab_agent", "watchdog"], "AbandonProcessGroup": True}))
        SESSION_AGENT.write_bytes(plistlib.dumps({**base, "Label": f"{LABEL}.session", "LimitLoadToSessionType": "Aqua", "ProgramArguments": [sys.executable, "-m", "crosslab_agent", "session"]}))
        run(["launchctl", "bootout", f"system/{LABEL}"])
        _check(run(["launchctl", "bootstrap", "system", str(DAEMON)]))
        uid = os.stat("/dev/console").st_uid
        if uid:
            run(["launchctl", "bootout", f"gui/{uid}/{LABEL}.session"])  # or it would keep the path of an older version
            for _ in range(10):  # stopping takes a moment
                if run(["launchctl", "bootstrap", f"gui/{uid}", str(SESSION_AGENT)]).returncode == 0:
                    break
                time.sleep(0.5)
    else:
        import winreg
        _check(run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", TASK], env={**os.environ, "CL_PY": sys.executable, "CL_APP": str(HOME / "app")}))
        # "-m" finds the package through the working directory for the task; the Run key has none, so it gets a launcher file.
        launcher = HOME / "app" / "session.pyw"
        launcher.write_text("import os, sys\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\nfrom crosslab_agent.session import main\nsys.exit(main())\n")
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "CrossLab", 0, winreg.REG_SZ, f'"{pythonw}" "{launcher}"')
        # The agent starts the tray app itself, as the signed-in user, as soon as it sees that none is running.


SESSION_TASK = r"""
$a = New-ScheduledTaskAction -Execute $env:CL_PYW -Argument ('"' + $env:CL_FILE + '"')
# The Users group as principal: it runs on the desktop of whoever is signed in, without administrator rights.
$p = New-ScheduledTaskPrincipal -GroupId 'S-1-5-32-545' -RunLevel Limited
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName 'CrossLab Session' -Action $a -Principal $p -Settings $s -Force | Out-Null
Start-ScheduledTask -TaskName 'CrossLab Session'"""


def start_session() -> None:
    """Brings the tray app back on the desktop of the person who is signed in to the operating system."""
    if SYSTEM == "windows":
        run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", SESSION_TASK], env={**os.environ, "CL_PYW": str(Path(sys.executable).with_name("pythonw.exe")), "CL_FILE": str(HOME / "app" / "session.pyw")})
    elif SYSTEM == "macos":
        uid = os.stat("/dev/console").st_uid
        if uid and SESSION_AGENT.exists():
            run(["launchctl", "kickstart", f"gui/{uid}/{LABEL}.session"])


def uninstall() -> None:
    from . import network
    if SYSTEM == "linux":
        if UNIT.exists():
            run(["systemctl", "disable", "--now", "crosslab-agent"])
            UNIT.unlink()
            run(["systemctl", "daemon-reload"])
        if OPENRC.exists():
            run(["rc-service", "crosslab-agent", "stop"])
            run(["rc-update", "del", "crosslab-agent", "default"])
            OPENRC.unlink()
        CRON.unlink(missing_ok=True)
        AUTOSTART.unlink(missing_ok=True)
    elif SYSTEM == "macos":
        uid = os.stat("/dev/console").st_uid
        run(["launchctl", "bootout", f"gui/{uid}/{LABEL}.session"])
        run(["launchctl", "bootout", f"system/{LABEL}"])
        DAEMON.unlink(missing_ok=True)
        SESSION_AGENT.unlink(missing_ok=True)
    else:
        import winreg
        run(["powershell", "-NoProfile", "-Command", "Stop-ScheduledTask 'CrossLab Agent'; Unregister-ScheduledTask 'CrossLab Agent' -Confirm:$false; Unregister-ScheduledTask 'CrossLab Session' -Confirm:$false"])
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, "CrossLab")
        except OSError:
            pass
    stop_processes()
    # Leave the machine as it was: network open, websites reachable.
    if network.is_isolated():
        network.release()
    network.write_hosts([], None)


def pause() -> None:
    """Before installing over an older version: its watchdog would put the old files back. install() starts everything again."""
    if SYSTEM == "windows":
        run(["powershell", "-NoProfile", "-Command", "Disable-ScheduledTask 'CrossLab Agent'; Stop-ScheduledTask 'CrossLab Agent'"])
    elif SYSTEM == "macos":
        run(["launchctl", "bootout", f"system/{LABEL}"])
    elif UNIT.exists():
        run(["systemctl", "stop", "crosslab-agent"])
    elif OPENRC.exists():
        run(["rc-service", "crosslab-agent", "stop"])
    CRON.unlink(missing_ok=True)
    stop_processes()
    _stop_tray()


def _stop_tray() -> None:
    """The tray app of everyone who is signed in: Windows does not let its files be replaced while it runs."""
    try:
        import psutil
    except ImportError:  # the installer without libraries of its own only replaces .py files
        return
    ours = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    for p in psutil.process_iter(["pid", "cmdline"]):
        line = " ".join(p.info["cmdline"] or [])
        if p.info["pid"] in ours or not ("crosslab_agent session" in line or "crosslab_agent window" in line or str(HOME / "app" / "session.pyw") in line):
            continue
        try:
            p.kill()
            p.wait(5)
        except (psutil.Error, OSError):
            pass


def _ours(role: str) -> list[int]:
    """Every process of this installation with that role, also those nobody keeps a record of. Without psutil: the installer may not have it."""
    if SYSTEM == "windows":
        out = run(["powershell", "-NoProfile", "-Command", f"Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -match '-m crosslab_agent {role}\\s*$' }} | ForEach-Object {{ $_.ProcessId }}"]).stdout
        found = [int(x) for x in out.split() if x.isdigit()]
    elif SYSTEM == "macos":
        found = [int(line.split(None, 1)[0]) for line in run(["ps", "-axwwEo", "pid=,command="]).stdout.splitlines()
                 if re.search(rf"-m crosslab_agent {role}( |$)", line) and re.search(rf"CROSSLAB_AGENT_HOME={re.escape(str(HOME))}( \w+=|\s*$)", line)]
    else:
        found = []
        for p in Path("/proc").glob("[0-9]*"):
            try:
                # The same namespace, or on a Docker host this would end the agents inside containers.
                if ((p / "cmdline").read_bytes().rstrip(b"\0").endswith(f"-m\0crosslab_agent\0{role}".encode()) and os.readlink(p / "ns/mnt") == os.readlink("/proc/self/ns/mnt")
                        and f"CROSSLAB_AGENT_HOME={HOME}".encode() in (p / "environ").read_bytes().split(b"\0")):
                    found.append(int(p.name))
            except OSError:
                pass
    return [p for p in found if p != os.getpid()]


def _stop_rest() -> None:
    """A forgotten watchdog keeps the files of its own version in memory and would put them back over the new ones."""
    import signal
    for role in ("watchdog", "run"):
        for sig in ("SIGTERM", "SIGKILL"):
            pids = _ours(role)
            for pid in pids:
                if SYSTEM == "windows":
                    run(["taskkill", "/F", "/PID", str(pid)])
                    continue
                try:
                    os.kill(pid, getattr(signal, sig))
                except OSError:
                    pass
            end = time.time() + 12
            while pids and time.time() < end and _ours(role):
                time.sleep(0.5)


def stop_processes() -> None:
    _stop_recorded()
    _stop_rest()


def _stop_recorded() -> None:
    from .watchdog import ALIVE, SELF_ALIVE, alive, pid_running
    import signal
    import time
    for path in (SELF_ALIVE, ALIVE):  # the watchdog first, or it would start the agent again
        pid, age = alive(path)
        if age < 60 and pid_running(pid):
            if SYSTEM == "windows":  # os.kill may not end a program of SYSTEM, taskkill may
                run(["taskkill", "/F", "/PID", str(pid)])
            else:
                os.kill(pid, signal.SIGTERM)
            for _ in range(40):
                if not pid_running(pid):
                    break
                time.sleep(0.25)
