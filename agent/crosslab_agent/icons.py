"""The programs' own icons, as 64 x 64 PNG files. The server asks only for those it does not have yet from any machine."""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import subprocess
from pathlib import Path

from .store import SYSTEM

log = logging.getLogger("agent.icons")
SIZE = 64


def _png(img) -> bytes | None:
    from PIL import Image
    img = img.convert("RGBA")
    if not img.getchannel("A").getbbox():
        return None  # completely empty
    img.thumbnail((SIZE, SIZE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


# ---------- macOS ----------
def _macos(paths: dict[str, str]) -> dict[str, bytes]:
    from PIL import Image
    try:
        import Quartz  # noqa: F401  (teaches AppKit about the CGImage type)
        import AppKit  # finds every icon, also those inside compiled asset catalogs
    except ImportError:
        AppKit = None
    out = {}
    for name, path in paths.items():
        try:
            if AppKit:
                image = AppKit.NSWorkspace.sharedWorkspace().iconForFile_(path)
                data = AppKit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
                reps = [r for r in image.representations() if r.pixelsWide() >= SIZE]
                if reps:  # the smallest one that is large enough, instead of the 32 pixel default
                    cg = min(reps, key=lambda r: r.pixelsWide()).CGImageForProposedRect_context_hints_(None, None, None)
                    data = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(cg[0] if isinstance(cg, tuple) else cg)
                img = Image.open(io.BytesIO(bytes(data.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}))))
            else:
                import plistlib
                icon = plistlib.loads((Path(path) / "Contents/Info.plist").read_bytes()).get("CFBundleIconFile", "")
                img = Image.open(Path(path) / "Contents/Resources" / (icon if icon.endswith(".icns") else icon + ".icns"))
            png = _png(img)
            if png:
                out[name] = png
        except Exception as e:
            log.debug("%s: %s", name, e)
    return out


# ---------- Windows ----------
WIN = r"""
$ErrorActionPreference='SilentlyContinue'
Add-Type -AssemblyName System.Drawing
Add-Type -Namespace CL -Name U -MemberDefinition '[DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern uint PrivateExtractIconsW(string f,int i,int w,int h,System.IntPtr[] p,uint[] d,uint n,uint l);[DllImport("user32.dll")] public static extern bool DestroyIcon(System.IntPtr h);'
$out=@{}
foreach($x in ([Console]::In.ReadToEnd() | ConvertFrom-Json)){
  $h=New-Object System.IntPtr[] 1; $d=New-Object uint32[] 1
  if([CL.U]::PrivateExtractIconsW($x.path,$x.index,64,64,$h,$d,1,0) -ge 1 -and $h[0] -ne [IntPtr]::Zero){
    $b=[System.Drawing.Icon]::FromHandle($h[0]).ToBitmap(); $m=New-Object IO.MemoryStream
    $b.Save($m,[System.Drawing.Imaging.ImageFormat]::Png); $out[$x.name]=[Convert]::ToBase64String($m.ToArray()); [void][CL.U]::DestroyIcon($h[0]) } }
$out | ConvertTo-Json -Compress"""


def split_windows(value: str) -> tuple[str, int]:
    r"""DisplayIcon looks like "C:\Program Files\App\app.exe",0 with or without quotes and number."""
    m = re.match(r'^\s*"?(.+?)"?\s*(?:,\s*(-?\d+))?\s*$', value or "")
    return (os.path.expandvars(m[1]), int(m[2] or 0)) if m else ("", 0)


def _windows(paths: dict[str, str]) -> dict[str, bytes]:
    from PIL import Image
    wanted = []
    for name, value in paths.items():
        path, index = split_windows(value)
        # A path on another computer would make this one sign in there.
        if path and not path.startswith(("\\\\", "//")) and os.path.isfile(path):
            wanted.append({"name": name, "path": path, "index": index})
    if not wanted:
        return {}
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", WIN], input=json.dumps(wanted), capture_output=True, text=True, timeout=120, creationflags=0x08000000)
    out = {}
    for name, data in (json.loads(r.stdout or "{}") or {}).items():
        png = _png(Image.open(io.BytesIO(base64.b64decode(data))))
        if png:
            out[name] = png
    return out


# ---------- Linux ----------
SHARES = [Path(p) for p in ("/usr/share", "/usr/local/share", "/var/lib/flatpak/exports/share", "/var/lib/snapd/desktop")]


def desktop_icons(shares=None) -> dict[str, str]:
    """{program or package name, lower case: icon name} from the menu entries."""
    out = {}
    for share in shares or SHARES:
        for f in sorted((share / "applications").glob("*.desktop")):
            try:
                entry = f.read_text(errors="replace").split("\n[", 2)[0]
            except OSError:
                continue
            v = dict(re.findall(r"^(Name|Exec|Icon)=(.*)$", entry, re.M))
            if not v.get("Icon"):
                continue
            command = next((w for w in v.get("Exec", "").replace('"', "").split() if "=" not in w and w != "env"), "")
            for key in (v.get("Name", ""), os.path.basename(command), f.stem, f.stem.rsplit(".", 1)[-1], v["Icon"]):
                out.setdefault(key.strip().lower(), v["Icon"])
    return out


def _icon_file(icon: str, shares=None) -> Path | None:
    if icon.startswith("/"):
        return Path(icon) if icon.lower().endswith(".png") and os.path.isfile(icon) else None
    for share in shares or SHARES:
        for size in ("64x64", "128x128", "256x256", "96x96", "48x48", "512x512", "32x32"):
            for theme in ("hicolor", "Humanity", "Adwaita", "gnome"):
                f = share / "icons" / theme / size / "apps" / f"{icon}.png"
                if f.is_file():
                    return f
    f = Path("/usr/share/pixmaps") / f"{icon}.png"
    return f if f.is_file() else None


def _linux(paths: dict[str, str]) -> dict[str, bytes]:
    from PIL import Image
    known, out = desktop_icons(), {}
    for name in paths:
        icon = known.get(re.sub(r" \(Snap\)$", "", name).lower()) or known.get(re.sub(r"-(stable|bin|desktop|browser)$", "", name.lower()))
        f = _icon_file(icon) if icon else None
        try:
            png = _png(Image.open(f)) if f else None
            if png:
                out[name] = png
        except Exception as e:
            log.debug("%s: %s", name, e)
    return out


def collect(paths: dict[str, str]) -> dict[str, bytes]:
    """{program name: PNG} for the names it can find. paths: what the inventory knows about where each one is."""
    return {"windows": _windows, "macos": _macos, "linux": _linux}[SYSTEM](paths)
