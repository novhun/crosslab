#!/usr/bin/env python3
"""Builds the desktop installers of the CrossLab agent into dist/. They bring their own Python, so nothing has to be
installed on the computers first.

  python build.py                  what this computer can build
  python build.py windows mac-x64  only these
  python build.py --list

  target       file                     can be built on
  windows      .exe (64-bit)            Windows, macOS, Linux   needs NSIS: winget install NSIS.NSIS | brew install makensis | apt install nsis
  mac-arm64    .dmg (Apple silicon)     macOS
  mac-x64      .dmg (Intel)             macOS
  linux-x64    .deb and .tar.gz         macOS, Linux
  linux-arm64  .deb and .tar.gz         macOS, Linux
"""
import argparse
import gzip
import hashlib
import io
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK, DIST, PACK = ROOT / ".build", ROOT / "dist", ROOT / "packaging"
VERSION = (ROOT / "VERSION").read_text().strip()
# Python that runs from any folder, by the makers of uv. The checksums are the ones GitHub shows for this release.
PY, TAG = "3.12.16", "20261215"
URL = f"https://github.com/astral-sh/python-build-standalone/releases/download/{TAG}/cpython-{PY}+{TAG}-%s-install_only_stripped.tar.gz"
TARGETS = {
    "windows": ("x86_64-pc-windows-msvc", "x86_64-pc-windows-msvc", "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da"),
    "mac-arm64": ("aarch64-apple-darwin", "aarch64-apple-darwin", "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"),
    "mac-x64": ("x86_64-apple-darwin", "x86_64-apple-darwin", "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995"),
    "linux-x64": ("x86_64-unknown-linux-gnu", "x86_64-manylinux_2_28", "482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad"),
    "linux-arm64": ("aarch64-unknown-linux-gnu", "aarch64-manylinux_2_28", "377068f63325422b75679c9c1b3f9a73d5630ea545b289cfe4bc6b969dfd1c20"),
}
HOST = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
CAN = {"windows": ["windows"], "mac": list(TARGETS), "linux": ["windows", "linux-x64", "linux-arm64"]}[HOST]


def say(text: str) -> None:
    print(f"==> {text}", flush=True)


def makensis() -> str | None:
    known = [Path(os.environ.get(v, "C:/")) / "NSIS/makensis.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")]
    return shutil.which("makensis") or next((str(p) for p in known if p.exists()), None)


def tools() -> Path:
    """uv chooses libraries for other systems correctly, which pip does not; Pillow draws the icons."""
    home = WORK / "tools"
    bin = home / ("Scripts" if HOST == "windows" else "bin")
    exe = ".exe" if HOST == "windows" else ""
    if not (bin / f"uv{exe}").exists():
        say("Preparing the build tools")
        venv.create(home, with_pip=True, clear=True)
        subprocess.run([bin / f"python{exe}", "-m", "pip", "install", "-q", "--disable-pip-version-check", "uv", "Pillow"], check=True)
    return bin


def runtime(target: str) -> Path:
    triple, _, want = TARGETS[target]
    file = WORK / "downloads" / f"{PY}-{TAG}-{triple}.tar.gz"
    if not file.exists():
        say(f"Downloading Python {PY} for {target}")
        file.parent.mkdir(parents=True, exist_ok=True)
        part = file.with_suffix(".part")
        for attempt in range(6):  # goes on where a slow connection broke off
            have = part.stat().st_size if part.exists() else 0
            try:
                with urllib.request.urlopen(urllib.request.Request(URL % triple, headers={"Range": f"bytes={have}-"}), timeout=30) as r, open(part, "ab" if r.status == 206 else "wb") as f:
                    shutil.copyfileobj(r, f)
                    total = have * (r.status == 206) + int(r.headers["Content-Length"])
                if part.stat().st_size >= total:
                    break
            except OSError as e:
                if getattr(e, "code", 0) == 416:  # it was complete already
                    break
                print(f"    the connection broke off ({e}); trying again", flush=True)
        else:
            sys.exit("The download did not work. Check the internet connection and run this again; it continues where it stopped.")
        part.replace(file)
    if hashlib.sha256(file.read_bytes()).hexdigest() != want:
        file.unlink()
        sys.exit("The downloaded Python is damaged or was changed. Nothing was built; try again.")
    return file


def payload(target: str, bin: Path) -> Path:
    """Folder with everything the setup window needs: python/, crosslab-agent/, langs/, setup_app.py."""
    out = WORK / target
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    with tarfile.open(runtime(target)) as t:
        # share/ is not needed, and its terminal descriptions differ only in upper and lower case, which Macs cannot store.
        wanted = [m for m in t if not m.name.startswith("python/share/")]
        t.extractall(out, wanted, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(out, wanted)
    py = out / "python"
    lib = py / "Lib" if target == "windows" else py / "lib/python3.12"
    # Only for developing; without them the installer is a third smaller.
    for name in ("test", "idlelib", "ensurepip", "lib2to3", "pydoc_data", "turtledemo", "site-packages/pip"):
        shutil.rmtree(lib / name, ignore_errors=True)
    for p in [py / "include", py / "libs", *lib.glob("config-3.12*"), *lib.glob("site-packages/pip-*"), *(py / "Scripts").glob("pip*"), *(py / "bin").glob("pip*"), *(py / "bin").glob("idle*"), *(py / "bin").glob("pydoc*"), *(py / "bin").glob("2to3*")]:
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink(missing_ok=True)
    say(f"Adding the libraries for {target}")
    command = [bin / ("uv.exe" if HOST == "windows" else "uv"), "pip", "install", "-q", "--no-config", "--cache-dir", WORK / "uv-cache", "--python", bin / ("python.exe" if HOST == "windows" else "python"),
                    "--python-platform", TARGETS[target][1], "--python-version", "3.12", "--only-binary", ":all:", "--link-mode", "copy", "--target", lib / "site-packages", "-r", ROOT / "agent/requirements.txt"]
    for attempt in range(4):  # the internet may be gone for a moment
        if subprocess.run(command).returncode == 0:
            break
        time.sleep(5 * attempt)
    else:
        sys.exit(f"The libraries for {target} could not be added; the reason is above. Installers that were already built stay in dist/.")
    for p in lib.rglob("__pycache__"):
        shutil.rmtree(p, ignore_errors=True)
    # Built for another system, so it cannot simply be started here: see at least that what it needs is there.
    ending = "*.pyd" if target == "windows" else "*.so"
    need = {"windows": ["python.exe", "pythonw.exe", "DLLs/_tkinter.pyd", "Lib/site-packages/winpty/*.pyd"], "mac": ["bin/python3", "lib/python3.12/site-packages/AppKit"], "linux": ["bin/python3", "lib/python3.12/site-packages/Xlib"]}[target.split("-")[0]]
    missing = [n for n in need if not any(py.glob(n))] + [n for n in ("PIL", "psutil", "cryptography", "pystray", "mss", "httpx", "websockets", "scapy") if not (lib / "site-packages" / n).is_dir()]
    if missing or not any((lib / "site-packages/PIL").glob(ending)):
        sys.exit(f"Something is missing in the {target} installer: {', '.join(missing) or 'compiled Pillow'}")
    longest = max(len(str(p.relative_to(out))) for p in out.rglob("*"))
    if target == "windows" and longest > 170:  # Windows allows 260 with the temporary folder in front
        sys.exit(f"A file name in the Windows installer is too long ({longest})")
    names = sorted(p.name for p in (lib / "site-packages").glob("*.dist-info"))
    (py / "runtime-id").write_text(hashlib.sha256("\n".join([PY, TAG, target, *names]).encode()).hexdigest())

    shutil.copytree(ROOT / "agent/crosslab_agent", out / "crosslab-agent/crosslab_agent", ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("install.py", "requirements.txt"):
        shutil.copy(ROOT / "agent" / f, out / "crosslab-agent" / f)
    (out / "langs").mkdir()
    for f in (ROOT / "server/app/langs").glob("*/setup.json"):
        shutil.copy(f, out / "langs" / f"{f.parent.name}.json")
    shutil.copy(PACK / "setup_app.py", out)
    shutil.copy(ROOT / "server/app/mobile/logo.png", out / "logo.png")
    return out


def icon(bin: Path, kind: str) -> Path:
    file = WORK / f"icon.{kind}"
    code = ("import sys; from PIL import Image; i = Image.open(sys.argv[1]).convert('RGBA'); s = 1024 if sys.argv[3] == 'icns' else 256; "
            "i.thumbnail((s, s)); o = Image.new('RGBA', (s, s)); o.paste(i, ((s - i.width) // 2, (s - i.height) // 2)); o.save(sys.argv[2])")
    subprocess.run([bin / ("python.exe" if HOST == "windows" else "python"), "-c", code, ROOT / "web/src/images/logo-large.png", file, kind], check=True)
    return file


def build_windows(target: str, src: Path, bin: Path) -> list[Path]:
    out = DIST / f"CrossLab-Agent-{VERSION}-windows-x64.exe"
    subprocess.run([makensis(), "-V2", "-INPUTCHARSET", "UTF8", f"-DOUT={out}", f"-DICON={icon(bin, 'ico')}", f"-DVERSION={VERSION}", f"-DPAYLOAD={src}", str(PACK / "windows.nsi")], check=True)
    return [out]


def build_mac(target: str, src: Path, bin: Path) -> list[Path]:
    out = DIST / f"CrossLab-Agent-{VERSION}-macos-{target[4:]}.dmg"
    stage = WORK / f"{target}-dmg"
    shutil.rmtree(stage, ignore_errors=True)
    app = stage / "CrossLab Agent Setup.app/Contents"
    (app / "MacOS").mkdir(parents=True)
    src.rename(app / "Resources")
    shutil.copy(icon(bin, "icns"), app / "Resources/icon.icns")
    start = app / "MacOS/setup"
    start.write_text('#!/bin/sh\ncd "$(dirname "$0")/../Resources" || exit 1\nexport PYTHONDONTWRITEBYTECODE=1\nexec ./python/bin/python3 -E -s -B setup_app.py "$@"\n')
    start.chmod(0o755)
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "org.crosslab.agent.setup", "CFBundleName": "CrossLab Agent Setup", "CFBundleExecutable": "setup", "CFBundleIconFile": "icon", "CFBundlePackageType": "APPL",
                                                    "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION, "LSMinimumSystemVersion": "11.0", "NSHighResolutionCapable": True,
                                                    "LSArchitecturePriority": ["arm64" if target == "mac-arm64" else "x86_64"]}))
    # Without a paid Apple certificate this only proves that nothing was damaged. Set CROSSLAB_MAC_IDENTITY to use one.
    subprocess.run(["codesign", "--force", "--deep", "-s", os.environ.get("CROSSLAB_MAC_IDENTITY", "-"), app.parent], check=True, capture_output=True)
    out.unlink(missing_ok=True)
    subprocess.run(["hdiutil", "create", "-quiet", "-volname", "CrossLab Agent", "-srcfolder", stage, "-format", "UDZO", "-ov", out], check=True)
    shutil.rmtree(stage)
    return [out]


POSTINST = """#!/bin/sh
set -e
S=/usr/lib/crosslab-agent
if [ "$1" = configure ]; then
  if [ -f /opt/crosslab-agent/data/state.json ]; then
    PYTHONDONTWRITEBYTECODE=1 $S/python/bin/python3 -E -s -B $S/crosslab-agent/install.py --update --in-place --runtime $S/python
  else
    echo "CrossLab: now open \\"CrossLab Agent Setup\\" from the menu, or run: sudo crosslab-agent-setup"
  fi
fi
"""
PRERM = """#!/bin/sh
S=/usr/lib/crosslab-agent
if [ "$1" = remove ] && [ -d /opt/crosslab-agent/app ]; then
  cd / && PYTHONPATH=/opt/crosslab-agent/app CROSSLAB_AGENT_HOME=/opt/crosslab-agent PYTHONDONTWRITEBYTECODE=1 $S/python/bin/python3 -m crosslab_agent uninstall || true
fi
"""
POSTRM = """#!/bin/sh
if [ "$1" = remove ] || [ "$1" = purge ]; then rm -rf /usr/lib/crosslab-agent; fi
if [ "$1" = purge ]; then rm -rf /opt/crosslab-agent; fi
"""
WRAPPER = """#!/bin/sh
export PYTHONDONTWRITEBYTECODE=1
exec /usr/lib/crosslab-agent/python/bin/python3 -E -s -B /usr/lib/crosslab-agent/setup_app.py "$@"
"""
MENU = "[Desktop Entry]\nType=Application\nName=CrossLab Agent Setup\nExec=crosslab-agent-setup\nIcon=crosslab-agent\nCategories=System;\nTerminal=false\n"


def _tar(files: dict[str, bytes | Path], mode="w:gz", prefix="./") -> bytes:
    """Owned by root, whoever builds it. Folders come before what is in them, as dpkg wants it."""
    buf, folders = io.BytesIO(), set()
    raw = gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=9)
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as t:
        def folder(name):
            if name and name not in folders:
                folder(name.rpartition("/")[0])
                folders.add(name)
                i = tarfile.TarInfo(prefix + name)
                i.type, i.mode, i.mtime = tarfile.DIRTYPE, 0o755, NOW
                t.addfile(i)
        for name, what in files.items():
            folder(name.rpartition("/")[0])
            i = tarfile.TarInfo(prefix + name)
            i.mtime = NOW
            if isinstance(what, Path) and what.is_symlink():
                i.type, i.linkname = tarfile.SYMTYPE, os.readlink(what)
                t.addfile(i)
                continue
            data = what.read_bytes() if isinstance(what, Path) else what
            i.size, i.mode = len(data), 0o755 if (what.stat().st_mode & 0o100 if isinstance(what, Path) else data.startswith(b"#!")) else 0o644
            t.addfile(i, io.BytesIO(data))
    raw.close()
    return buf.getvalue()


NOW = int(time.time())


def build_linux(target: str, src: Path, bin: Path) -> list[Path]:
    arch = {"linux-x64": "amd64", "linux-arm64": "arm64"}[target]
    tree = {str(p.relative_to(src)).replace(os.sep, "/"): p for p in sorted(src.rglob("*")) if p.is_symlink() or p.is_file()}
    data = {**{f"usr/lib/crosslab-agent/{k}": v for k, v in tree.items()}, "usr/lib/crosslab-agent/in-place": b"", "usr/bin/crosslab-agent-setup": WRAPPER.encode(),
            "usr/share/applications/crosslab-agent-setup.desktop": MENU.encode(), "usr/share/icons/hicolor/96x96/apps/crosslab-agent.png": src / "logo.png"}
    size = sum(len(v) if isinstance(v, bytes) else v.lstat().st_size for v in data.values()) // 1024
    control = (f"Package: crosslab-agent\nVersion: {VERSION}\nArchitecture: {arch}\nMaintainer: CrossLab <crosslab@localhost>\nInstalled-Size: {size}\nSection: admin\nPriority: optional\n"
               "Depends: libc6 (>= 2.28), iptables\nRecommends: pkexec | policykit-1, fontconfig-config, libxcb-render0, libxcb-randr0, libxcb-shm0, libxcb-xfixes0, xdotool, xprintidle, zenity, libnotify-bin, libpcap0.8t64 | libpcap0.8, fonts-noto-core\nDescription: CrossLab agent\n Connects this computer to the CrossLab server of your organisation.\n")
    deb = DIST / f"CrossLab-Agent-{VERSION}-linux-{arch}.deb"
    parts = {"debian-binary": b"2.0\n", "control.tar.gz": _tar({"control": control.encode(), "postinst": POSTINST.encode(), "prerm": PRERM.encode(), "postrm": POSTRM.encode()}), "data.tar.gz": _tar(data)}
    with open(deb, "wb") as f:  # a .deb is an "ar" archive of these three
        f.write(b"!<arch>\n")
        for name, body in parts.items():
            f.write(f"{name:<16}{NOW:<12}{0:<6}{0:<6}{'100644':<8}{len(body):<10}`\n".encode() + body + b"\n" * (len(body) % 2))
    # Fedora, openSUSE, Arch and others: unpack, then sudo ./setup
    tgz = DIST / f"CrossLab-Agent-{VERSION}-linux-{arch}.tar.gz"
    run = '#!/bin/sh\ncd "$(dirname "$0")" || exit 1\nexport PYTHONDONTWRITEBYTECODE=1\nexec ./python/bin/python3 -E -s -B setup_app.py "$@"\n'
    tgz.write_bytes(_tar({**tree, "setup": run.encode()}, prefix="crosslab-agent-setup/"))
    return [deb, tgz]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("target", nargs="*", help="which ones; 'all' or nothing: all this computer can build")
    p.add_argument("--list", action="store_true", help="show what this computer can build")
    p.add_argument("--clean", action="store_true", help="remove downloads and work files afterwards")
    a = p.parse_args()
    if a.list:
        return print("\n".join(CAN))
    chosen = CAN if a.target in ([], ["all"]) else a.target
    for t in chosen:
        if t not in TARGETS:
            sys.exit(f"Unknown target {t}. Choose from: {', '.join(TARGETS)}")
        if t not in CAN:
            sys.exit(f"{t} cannot be built on this system, only: {', '.join(CAN)}")
    if "windows" in chosen and not makensis():
        hint = {"windows": "winget install NSIS.NSIS", "mac": "brew install makensis", "linux": "sudo apt install nsis"}[HOST]
        if a.target and a.target != ["all"] or chosen == ["windows"]:
            sys.exit(f"The .exe needs NSIS. Install it with:  {hint}")
        say(f"Skipping the .exe, which needs NSIS:  {hint}")
        chosen = [t for t in chosen if t != "windows"]
    WORK.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    free = shutil.disk_usage(ROOT).free // 2 ** 20
    if free < 1200:
        sys.exit(f"Only {free} MB are free on this disk; building needs about 1200 MB")
    bin, made = tools(), []
    for t in chosen:
        src = payload(t, bin)
        say(f"Packing {t}")
        made += {"windows": build_windows, "mac": build_mac, "linux": build_linux}[t.split("-")[0]](t, src, bin)
        shutil.rmtree(WORK / t, ignore_errors=True)
    if a.clean:
        shutil.rmtree(WORK)
    for f in made:  # the dashboard should not offer an older version of the same installer next to it
        for old in DIST.glob(f.name.replace(VERSION, "*")):
            if old != f:
                old.unlink()
    # One list for all files in dist, also those built on another computer.
    files = sorted(f for f in DIST.glob("CrossLab-Agent-*") if f.is_file())
    (DIST / "SHA256SUMS.txt").write_text("".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in files))
    print()
    for f in made:
        print(f"  {f.relative_to(ROOT)}  {f.stat().st_size / 2 ** 20:.0f} MB")


if __name__ == "__main__":
    main()
