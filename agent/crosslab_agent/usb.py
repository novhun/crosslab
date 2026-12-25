"""USB storage: find it, block what is not registered, and log files written to it."""
from __future__ import annotations

import os
import plistlib
import time
from pathlib import Path

import psutil

from .inventory import as_list, clean
from .store import SYSTEM, powershell, run

SYS = Path("/sys")


# Every lister returns [{"id", "serial", "name", "mounts"}]; id is what block() and unblock() need.
def _linux() -> list[dict]:
    out = {}
    mounts = {p.device: p.mountpoint for p in psutil.disk_partitions(all=False)}
    for d in (SYS / "block").glob("sd*"):
        node = d.resolve()
        usb = next((p for p in node.parents if (p / "idVendor").exists()), None)
        if not usb:
            continue
        read = lambda f: clean((usb / f).read_text(errors="replace")) if (usb / f).exists() else None
        e = out.setdefault(str(usb), {"id": str(usb), "serial": read("serial") or "", "name": " ".join(filter(None, (read("manufacturer"), read("product")))) or "USB storage", "mounts": []})
        e["mounts"] += [m for dev, m in mounts.items() if dev.startswith(f"/dev/{d.name}")]
    return list(out.values())


def parse_ioreg(tree: list[dict]) -> list[dict]:
    """USB devices from `ioreg -a -r -c IOUSBHostDevice -l` that have a disk somewhere below them."""
    out = {}

    def disks_below(n):
        for c in n.get("IORegistryEntryChildren", []):
            # A nested USB device (behind a hub) is reported on its own.
            if "USB Product Name" in c and "idVendor" in c:
                walk(c)
                continue
            if c.get("Whole") and c.get("BSD Name"):
                yield c["BSD Name"]
            yield from disks_below(c)

    def walk(n):
        for disk in list(disks_below(n)):
            out[disk] = {"id": disk, "serial": clean(n.get("USB Serial Number") or n.get("kUSBSerialNumberString")) or "", "name": n.get("USB Product Name") or n.get("kUSBProductString") or "USB storage", "mounts": []}

    for node in tree:
        walk(node)
    return list(out.values())


def _macos() -> list[dict]:
    raw = run(["ioreg", "-a", "-r", "-c", "IOUSBHostDevice", "-l"], 20).stdout
    if not raw.strip():
        return []
    found = parse_ioreg(plistlib.loads(raw.encode()))
    if found:
        parts = psutil.disk_partitions(all=False)
        for d in found:
            d["mounts"] = [p.mountpoint for p in parts if p.device.startswith(f"/dev/{d['id']}s") or p.device == f"/dev/{d['id']}"]
            # APFS volumes live on a synthesized disk, so ask diskutil which physical disk they belong to.
            for p in parts:
                if p.fstype == "apfs" and p.mountpoint.startswith("/Volumes/"):
                    info = plistlib.loads(run(["diskutil", "info", "-plist", p.mountpoint], 20).stdout.encode() or b"<plist><dict/></plist>")
                    if any(str(s.get("APFSPhysicalStore", "")).startswith(d["id"] + "s") for s in info.get("APFSPhysicalStores", [])):
                        d["mounts"].append(p.mountpoint)
    return found


# Flash drives are USBSTOR devices. Faster external disks (UAS) show up as SCSI, so they are found by bus type.
WIN = r"""
$ErrorActionPreference='SilentlyContinue'
$a = @(Get-PnpDevice -PresentOnly -Class DiskDrive | Where-Object { $_.InstanceId -like 'USBSTOR\*' } | ForEach-Object {
  $sn = ($_.InstanceId -split '\\')[-1] -replace '&\d+$',''
  $disk = Get-CimInstance Win32_DiskDrive | Where-Object PNPDeviceID -eq $_.InstanceId
  $m = @($disk | Get-CimAssociatedInstance -ResultClassName Win32_DiskPartition | Get-CimAssociatedInstance -ResultClassName Win32_LogicalDisk | ForEach-Object { $_.DeviceID + '\' })
  @{ id="pnp:$($_.InstanceId)"; serial=$sn; name="$($_.FriendlyName)"; mounts=$m } })
$b = @(Get-Disk | Where-Object { $_.BusType -eq 'USB' -and $_.Path -notlike '*usbstor*' } | ForEach-Object {
  $m = @(Get-Partition -DiskNumber $_.Number | Where-Object DriveLetter | ForEach-Object { "$($_.DriveLetter):\" })
  @{ id="disk:$($_.Number)"; serial="$($_.SerialNumber)".Trim(); name="$($_.FriendlyName)"; mounts=$m } })
ConvertTo-Json @($a + $b) -Depth 4 -Compress"""


def windows_signs() -> tuple:
    """Costs nothing to read and changes when a drive comes or goes: the drive letters, and what Windows lists under
    its two drivers for USB storage."""
    import ctypes
    import winreg
    out = [ctypes.windll.kernel32.GetLogicalDrives()]
    for driver in ("USBSTOR", "UASPStor"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Services\{driver}\Enum") as k:
                out.append(tuple(winreg.EnumValue(k, i)[:2] for i in range(winreg.QueryInfoKey(k)[1])))
        except OSError:
            out.append(())
    return tuple(out)


class WindowsLister:
    """The full list takes PowerShell seconds, on a slow machine minutes. So it is only made when something changed,
    and every ten minutes to be sure."""

    def __init__(self, signs=windows_signs, ask=lambda: powershell(WIN, 120)):
        self.signs, self.ask = signs, ask
        self.seen, self.next, self.fails, self.last = None, 0.0, 0, []

    def __call__(self) -> list[dict]:
        signs, now = self.signs(), time.time()
        if signs == self.seen and now < self.next:
            return self.last
        found = self.ask()
        if found is None:  # too slow or failed: what was known still counts, and an empty answer would mean "all unplugged"
            self.fails += 1
            self.seen, self.next = signs, time.time() + min(600, 30 * 2 ** self.fails)
            return self.last
        self.last = [{**d, "mounts": as_list(d.get("mounts"))} for d in as_list(found)]
        self.seen, self.next, self.fails = signs, time.time() + 600, 0
        return self.last


list_usb = {"linux": lambda: _linux, "macos": lambda: _macos, "windows": WindowsLister}[SYSTEM]()


def block(d: dict) -> bool:
    if SYSTEM == "linux":
        for m in d["mounts"]:
            run(["umount", "-l", m])
        (Path(d["id"]) / "authorized").write_text("0")
        return (Path(d["id"]) / "authorized").read_text().strip() == "0"
    if SYSTEM == "macos":
        run(["diskutil", "unmountDisk", "force", d["id"]])
        return run(["diskutil", "eject", d["id"]]).returncode == 0
    kind, _, target = d["id"].partition(":")
    if kind == "pnp":
        return run(["pnputil", "/disable-device", target]).returncode in (0, 3010)
    return run(["powershell", "-NoProfile", "-Command", f"Set-Disk -Number {int(target)} -IsOffline $true -ErrorAction Stop"]).returncode == 0


def unblock(d: dict) -> None:
    """After a drive is registered while plugged in. On macOS it was ejected, so it has to be plugged in again."""
    if SYSTEM == "linux" and (Path(d["id"]) / "authorized").exists():
        (Path(d["id"]) / "authorized").write_text("1")
    elif SYSTEM == "windows":
        kind, _, target = d["id"].partition(":")
        if kind == "pnp":
            run(["pnputil", "/enable-device", target])
        else:
            run(["powershell", "-NoProfile", "-Command", f"Set-Disk -Number {int(target)} -IsOffline $false"])


class UsbGuard:
    def __init__(self, emit, enforce: bool, lister=list_usb, blocker=block, unblocker=unblock):
        self.emit, self.enforce, self.list, self.block, self.unblock = emit, enforce, lister, blocker, unblocker
        self.present: dict[str, dict] = {}
        self.blocked: dict[str, dict] = {}

    def step(self, policy: dict) -> list[str]:
        """Returns the mount points of allowed drives."""
        allowed = set(policy.get("usb_serials", []))
        whitelist = policy.get("usb_whitelist", False)
        now = {d["id"]: d for d in self.list()}
        for id, d in list(self.blocked.items()):
            if not whitelist or (d["serial"] and d["serial"] in allowed):
                self.unblock(d)
                del self.blocked[id]
                self.present.pop(id, None)
        for id, d in now.items():
            ok = not whitelist or (d["serial"] and d["serial"] in allowed)
            event = {"kind": "usb", "serial": d["serial"], "name": d["name"]}
            if ok:
                if id not in self.present:
                    self.emit({**event, "action": "allowed"})
            # Still mounted means the block did not hold, or the drive was plugged in again: block again.
            elif id not in self.blocked or (self.enforce and d["mounts"]):
                first = id not in self.blocked
                try:
                    done = self.enforce and self.block(d)
                except OSError:
                    done = False
                if first:
                    self.emit({**event, "action": "blocked" if done else "block_failed"})
                self.blocked[id] = d
        for id in list(self.present):
            if id not in now and id not in self.blocked:
                d = self.present[id]
                self.emit({"kind": "usb", "serial": d["serial"], "name": d["name"], "action": "removed"})
        if SYSTEM == "macos":  # an ejected drive that was unplugged must count as new next time
            self.blocked = {i: d for i, d in self.blocked.items() if i in now}
        self.present = {i: d for i, d in now.items() if i not in self.blocked}
        return [m for d in self.present.values() for m in d["mounts"]]


class FileWatcher:
    """Compares folder listings, which works on every file system a USB drive may have."""
    LIMIT = 50000

    def __init__(self, emit, serial_of=lambda mount: ""):
        self.emit, self.serial_of = emit, serial_of
        self.known: dict[str, dict[str, tuple]] = {}
        self.growing: dict[str, dict[str, tuple]] = {}

    def _scan(self, mount: str) -> dict[str, tuple]:
        out = {}
        for folder, dirs, files in os.walk(mount):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "System Volume Information"]
            for f in files:
                if f.startswith("._"):
                    continue
                try:
                    s = os.stat(os.path.join(folder, f))
                    out[os.path.relpath(os.path.join(folder, f), mount)] = (s.st_size, int(s.st_mtime))
                except OSError:
                    pass
            if len(out) > self.LIMIT:
                break
        return out

    def step(self, mounts: list[str]) -> None:
        for m in list(self.known):
            if m not in mounts:
                del self.known[m]
                self.growing.pop(m, None)
        for m in mounts:
            files = self._scan(m)
            if m not in self.known:
                self.known[m], self.growing[m] = files, {}
                continue
            for f, sig in files.items():
                if self.known[m].get(f) == sig:
                    continue
                # Report once the size has stopped changing, so a big copy is logged once with its real size.
                if self.growing[m].get(f) == sig:
                    self.emit({"kind": "file", "channel": "usb", "target": self.serial_of(m) or m, "filename": f, "size": sig[0]})
                    self.known[m][f] = sig
                    del self.growing[m][f]
                else:
                    self.growing[m][f] = sig
            self.known[m] = {f: s for f, s in self.known[m].items() if f in files}
