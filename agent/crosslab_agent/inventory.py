"""Hardware, installed software and health readings. Anything that cannot be read is None, never a guess."""
from __future__ import annotations

import json
import os
import platform
import plistlib
import re
import threading
import time
from pathlib import Path

import psutil

from .store import SYSTEM, is_admin, powershell, run

JUNK = {"", "none", "unknown", "0", "default string", "to be filled by o.e.m.", "not specified", "system serial number", "no module installed"}


def clean(v) -> str | None:
    v = str(v or "").strip()
    return None if v.lower() in JUNK else v


def as_list(v) -> list:
    return v if isinstance(v, list) else [v] if v else []


def _read(path) -> str | None:
    try:
        return clean(Path(path).read_text(errors="replace"))
    except OSError:
        return None


def os_version() -> str:
    if SYSTEM == "macos":
        return platform.mac_ver()[0]
    if SYSTEM == "windows":
        return f"{platform.release()} ({platform.version()})"
    m = re.search(r'^PRETTY_NAME="?(.*?)"?$', _read("/etc/os-release") or "", re.M)
    return m[1] if m else platform.release()


# ---------- hardware ----------
WIN_HW = r"""
$ErrorActionPreference='SilentlyContinue'
@{ cpu=(Get-CimInstance Win32_Processor | Select-Object -First 1).Name
   serial=(Get-CimInstance Win32_BIOS).SerialNumber
   board=(Get-CimInstance Win32_BaseBoard).SerialNumber
   model=(Get-CimInstance Win32_ComputerSystem).Model
   ram_modules=@(Get-CimInstance Win32_PhysicalMemory | ForEach-Object { @{ size=[long]$_.Capacity; serial="$($_.SerialNumber)"; model="$($_.Manufacturer) $($_.PartNumber)"; slot="$($_.DeviceLocator)" } })
   disks=@(Get-CimInstance Win32_DiskDrive | Where-Object { $_.InterfaceType -ne 'USB' } | ForEach-Object { @{ size=[long]$_.Size; serial="$($_.SerialNumber)"; model="$($_.Model)" } })
} | ConvertTo-Json -Depth 4 -Compress"""


def _windows_hw() -> dict:
    return powershell(WIN_HW, 90) or {}


def _profiler(kind: str) -> list:
    try:
        return json.loads(run(["system_profiler", kind, "-json"], 60).stdout).get(kind, [])
    except ValueError:
        return []


def _macos_hw() -> dict:
    hw = (_profiler("SPHardwareDataType") or [{}])[0]
    disks = []
    for kind in ("SPNVMeDataType", "SPSerialATADataType"):
        for ctrl in _profiler(kind):
            for d in ctrl.get("_items", []):
                disks.append({"model": d.get("device_model") or d.get("_name"), "serial": d.get("device_serial"), "size": d.get("size_in_bytes")})
    return {"cpu": hw.get("chip_type") or hw.get("cpu_type"), "serial": hw.get("serial_number"), "model": hw.get("machine_model"), "disks": disks}


def parse_dmidecode(text: str) -> list[dict]:
    out = []
    for block in text.split("Memory Device")[1:]:
        f = dict(m.groups() for m in re.finditer(r"^\s*([\w ]+): (.*)$", block, re.M))
        m = re.match(r"(\d+) ([MGT])B", f.get("Size", ""))
        if m:
            out.append({"size": int(m[1]) * 1024 ** {"M": 2, "G": 3, "T": 4}[m[2]], "serial": f.get("Serial Number"), "slot": f.get("Locator"),
                        "model": f"{f.get('Manufacturer', '')} {f.get('Part Number', '').strip()}".strip()})
    return out


def _linux_hw() -> dict:
    cpu = next((line.split(":", 1)[1].strip() for line in (_read("/proc/cpuinfo") or "").splitlines() if line.startswith("model name")), None)
    disks = []
    for d in Path("/sys/block").glob("*"):
        if not d.name.startswith(("sd", "nvme", "vd", "mmcblk")) or "/usb" in str(d.resolve()):
            continue
        serial = _read(d / "device/serial")
        if not serial and is_admin():
            m = re.search(r"ID_SERIAL_SHORT=(.+)", _try(["udevadm", "info", "--query=property", f"--name={d.name}"]))
            serial = m[1] if m else None
        disks.append({"model": _read(d / "device/model") or d.name, "serial": serial, "size": int(_read(d / "size") or 0) * 512})
    dmi = Path("/sys/class/dmi/id")
    return {"cpu": cpu or platform.processor(), "serial": _read(dmi / "product_serial"), "board": _read(dmi / "board_serial"), "model": _read(dmi / "product_name"),
            "disks": disks, "ram_modules": parse_dmidecode(_try(["dmidecode", "-t", "17"])) if is_admin() else []}


def _try(cmd: list[str], timeout=30) -> str:
    try:
        return run(cmd, timeout).stdout
    except (OSError, ValueError):
        return ""


def hardware() -> dict:
    hw = {"windows": _windows_hw, "macos": _macos_hw, "linux": _linux_hw}[SYSTEM]()
    for k in ("cpu", "serial", "board", "model"):
        hw[k] = clean(hw.get(k))
    for k in ("disks", "ram_modules"):
        hw[k] = [{**m, "serial": clean(m.get("serial")), "model": clean(m.get("model"))} for m in as_list(hw.get(k))]
    hw["ram_total"] = psutil.virtual_memory().total
    hw["cores"] = psutil.cpu_count()
    hw["arch"] = platform.machine()
    return hw


# ---------- software ----------
def _windows_sw() -> list[dict]:
    import winreg
    out = []
    roots = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")]
    # The agent runs as SYSTEM, so per-user installs (many games) sit in every loaded user hive.
    i = 0
    while True:
        try:
            sid = winreg.EnumKey(winreg.HKEY_USERS, i)
        except OSError:
            break
        i += 1
        if not sid.endswith("_Classes"):
            roots.append((winreg.HKEY_USERS, sid + r"\Software\Microsoft\Windows\CurrentVersion\Uninstall"))
    for root, path in roots:
        try:
            with winreg.OpenKey(root, path) as key:
                for n in range(winreg.QueryInfoKey(key)[0]):
                    with winreg.OpenKey(key, winreg.EnumKey(key, n)) as sub:
                        def val(name):
                            try:
                                return winreg.QueryValueEx(sub, name)[0]
                            except OSError:
                                return ""
                        if val("DisplayName") and not val("SystemComponent"):
                            out.append({"name": str(val("DisplayName")).strip(), "version": str(val("DisplayVersion")), "publisher": str(val("Publisher")), "icon": str(val("DisplayIcon"))})
        except OSError:
            continue
    return out


def _macos_sw() -> list[dict]:
    out = []
    folders = [Path("/Applications"), *Path("/Applications").glob("*/"), *Path("/Users").glob("*/Applications")]
    for folder in folders:
        if folder.suffix == ".app":
            continue
        try:
            for app in folder.glob("*.app"):
                try:
                    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
                except (OSError, ValueError, plistlib.InvalidFileException):
                    info = {}
                out.append({"name": app.stem, "version": str(info.get("CFBundleShortVersionString", "")), "publisher": ".".join(str(info.get("CFBundleIdentifier", "")).split(".")[:2]), "icon": str(app)})
        except OSError:
            continue
    return out


def _linux_sw() -> list[dict]:
    text = _try(["dpkg-query", "-W", "-f=${db:Status-Status}\t${Package}\t${Version}\t${Maintainer}\n"])
    rows = [line.split("\t")[1:] for line in text.splitlines() if line.startswith("installed\t")]
    if not rows:
        rows = [line.split("\t") for line in _try(["rpm", "-qa", "--qf", "%{NAME}\t%{VERSION}\t%{VENDOR}\n"]).splitlines()]
    if not rows:
        rows = [[*line.split(" ", 1), "Arch"] for line in _try(["pacman", "-Q"]).splitlines() if " " in line]
    if not rows:  # apk: name-1.2.3-r0
        rows = [[m[1], m[2], "Alpine"] for m in re.finditer(r"^(.+)-(\d[^-]*-r\d+)$", _try(["apk", "info", "-v"]), re.M)]
    rows += [["%s (Snap)" % p[0], p[1], p[4]] for p in (line.split() for line in _try(["snap", "list"]).splitlines()[1:]) if len(p) >= 5]
    rows += [[*line.split("\t"), "Flathub"] for line in _try(["flatpak", "list", "--app", "--columns=name,version"]).splitlines()]
    return [{"name": r[0], "version": r[1], "publisher": r[2]} for r in rows if len(r) >= 3]


def software() -> list[dict]:
    """[{"name", "version", "publisher", "icon"}]; icon says where the program's icon is and stays on this machine."""
    return {"windows": _windows_sw, "macos": _macos_sw, "linux": _linux_sw}[SYSTEM]()


# ---------- health ----------
def disks() -> list[dict]:
    out, seen = [], set()
    for p in psutil.disk_partitions(all=False):
        opts = p.opts.split(",")
        if "cdrom" in opts or "removable" in opts or not p.fstype or p.device in seen or p.mountpoint.startswith(("/snap", "/boot", "/Volumes")):
            continue
        # On macOS the user's data is on its own volume; the others are parts of the system in the same container.
        if SYSTEM == "macos" and p.mountpoint != "/System/Volumes/Data":
            continue
        if SYSTEM != "macos" and ("ro" in opts or not os.path.isdir(p.mountpoint)):
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue
        seen.add(p.device)
        # used/total, not psutil's percent: APFS volumes share space, so free is what counts.
        out.append({"mount": "/" if SYSTEM == "macos" else p.mountpoint, "total": u.total, "free": u.free, "percent": round(100 * (1 - u.free / u.total), 1)})
    return out


def temperature() -> float | None:
    if SYSTEM == "linux":
        t = psutil.sensors_temperatures()
        best = next((t[k] for k in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz") if t.get(k)), [])
        return max((x.current for x in best), default=None)
    if SYSTEM == "windows":
        v = as_list(powershell("@(Get-CimInstance -Namespace root/wmi MSAcpi_ThermalZoneTemperature -ErrorAction SilentlyContinue | ForEach-Object { $_.CurrentTemperature }) | ConvertTo-Json"))
        return round(max(v) / 10 - 273.15, 1) if v else None
    return None  # macOS offers no supported way to read it


def battery_health() -> float | None:
    """Full charge now as a percentage of the design capacity."""
    full = design = None
    if SYSTEM == "macos":
        try:
            b = plistlib.loads(run(["ioreg", "-a", "-r", "-c", "AppleSmartBattery"], 15).stdout.encode())[0]
            b = {**b.get("BatteryData", {}), **b}  # newer macOS versions moved the capacities into BatteryData
            full = b.get("AppleRawMaxCapacity") or b.get("FullChargeCapacity") or b.get("NominalChargeCapacity")
            design = b.get("DesignCapacity")
        except (ValueError, IndexError, plistlib.InvalidFileException):
            return None
    elif SYSTEM == "linux":
        for b in Path("/sys/class/power_supply").glob("BAT*"):
            for kind in ("energy", "charge"):
                f, d = _read(b / f"{kind}_full"), _read(b / f"{kind}_full_design")
                if f and d:
                    full, design = float(f), float(d)
    else:
        b = powershell("@{f=(Get-CimInstance -Namespace root/wmi BatteryFullChargedCapacity -ErrorAction SilentlyContinue | Select-Object -First 1).FullChargedCapacity;"
                       "d=(Get-CimInstance -Namespace root/wmi BatteryStaticData -ErrorAction SilentlyContinue | Select-Object -First 1).DesignedCapacity} | ConvertTo-Json") or {}
        full, design = b.get("f"), b.get("d")
    return min(100.0, round(100 * full / design, 1)) if full and design else None


class Metrics:
    """Slow readings (battery, temperature on Windows) are refreshed every ten minutes, in the background: on a busy
    machine they take minutes, and the heartbeat must not wait for them."""

    def __init__(self):
        psutil.cpu_percent()
        self.base = self._net()
        self.slow, self.slow_at = {"battery_health": None, "win_temp": None}, 0.0

    @staticmethod
    def _net() -> tuple[int, int]:
        nics = [v for k, v in psutil.net_io_counters(pernic=True).items() if not k.lower().startswith(("lo", "loopback", "utun", "docker", "br-", "veth", "tun", "tap", "wg"))]
        return sum(n.bytes_sent for n in nics), sum(n.bytes_recv for n in nics)

    def _read_slow(self) -> None:
        self.slow = {"battery_health": battery_health(), "win_temp": temperature() if SYSTEM == "windows" else None}

    def read(self) -> tuple[dict, tuple[int, int]]:
        """(metrics, net counters). Call delivered(counters) once the server has them, so traffic during an outage is not lost."""
        if time.time() - self.slow_at > 600:
            self.slow_at = time.time()
            threading.Thread(target=self._read_slow, daemon=True, name="slow metrics").start()
        net = self._net()
        b = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        return {"cpu": psutil.cpu_percent(), "mem": psutil.virtual_memory().percent, "disks": disks(), "temp": self.slow["win_temp"] if SYSTEM == "windows" else temperature(),
                "battery_health": self.slow["battery_health"], "battery_pct": round(b.percent) if b else None, "uptime": int(time.time() - psutil.boot_time()),
                "sent": max(0, net[0] - self.base[0]), "recv": max(0, net[1] - self.base[1])}, net

    def delivered(self, net: tuple[int, int]) -> None:
        self.base = net
