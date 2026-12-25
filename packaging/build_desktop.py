#!/usr/bin/env python3
"""Builds the standalone CrossLab Desktop Launcher app into dist/.

Outputs (matching the host OS):
  windows      dist/CrossLab-Desktop-<VERSION>-windows-x64.exe
  macOS        dist/CrossLab-Desktop-<VERSION>-macos-<arm64|x64>.dmg
  linux        dist/CrossLab-Desktop-<VERSION>-linux-<amd64|arm64>.tar.gz

Requires PyInstaller and Pillow:
  python -m pip install pyinstaller pillow
  python packaging/build_desktop.py --clean
"""
from __future__ import annotations

import argparse
import io
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
WORK = ROOT / ".build/desktop"
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
APP_NAME = "CrossLab Desktop"
BIN_NAME = "crosslab-desktop"
HOST = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")


def say(text: str) -> None:
    print(f"==> {text}", flush=True)


def machine_arch() -> str:
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "x64" if HOST != "linux" else "amd64"
    if m in ("arm64", "aarch64"):
        return "arm64"
    return m


def make_icon(kind: str) -> Path:
    from PIL import Image

    src = ROOT / "web/src/images/logo-large.png"
    out = WORK / f"desktop-icon.{kind}"
    out.parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(src).convert("RGBA")
    size = 1024 if kind == "icns" else 256
    img.thumbnail((size, size))
    canvas = Image.new("RGBA", (size, size))
    canvas.paste(img, ((size - img.width) // 2, (size - img.height) // 2))
    canvas.save(out)
    return out


def add_data_arg(src: Path, dest: str) -> str:
    sep = ";" if HOST == "windows" else ":"
    return f"{src}{sep}{dest}"


def run_pyinstaller(extra_args: list[str], name: str, onefile: bool, icon_path: Path | None) -> Path:
    pyinstaller_dist = WORK / "pyinstaller-dist"
    pyinstaller_build = WORK / "pyinstaller-build"
    spec_dir = WORK / "spec"
    for d in (pyinstaller_dist, pyinstaller_build, spec_dir):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onefile" if onefile else "--onedir",
        "--name",
        name,
        "--distpath",
        str(pyinstaller_dist),
        "--workpath",
        str(pyinstaller_build),
        "--specpath",
        str(spec_dir),
        "--add-data",
        add_data_arg(ROOT / "VERSION", "."),
        "--add-data",
        add_data_arg(ROOT / "server/app/mobile/logo.png", "server/app/mobile"),
        "--hidden-import",
        "PIL._tkinter_finder",
    ]
    if icon_path:
        cmd += ["--icon", str(icon_path)]
    cmd += extra_args
    cmd.append(str(ROOT / "desktop.py"))

    say(f"Running PyInstaller for {HOST} ({machine_arch()})")
    subprocess.run(cmd, cwd=ROOT, check=True)
    return pyinstaller_dist


def build_windows() -> Path:
    icon = make_icon("ico")
    built_dir = run_pyinstaller([], BIN_NAME, onefile=True, icon_path=icon)
    src = built_dir / f"{BIN_NAME}.exe"
    out = DIST / f"CrossLab-Desktop-{VERSION}-windows-{machine_arch()}.exe"
    shutil.copy2(src, out)
    return out


def build_macos() -> Path:
    icon = make_icon("icns")
    extra = [
        "--osx-bundle-identifier",
        "org.crosslab.desktop",
    ]
    built_dir = run_pyinstaller(extra, APP_NAME, onefile=False, icon_path=icon)
    app_bundle = built_dir / f"{APP_NAME}.app"
    if not app_bundle.exists():
        raise RuntimeError(f"Expected app bundle not found: {app_bundle}")

    identity = os.environ.get("CROSSLAB_MAC_IDENTITY") or "-"
    say(f"Signing {app_bundle.name} with identity '{identity}'")
    subprocess.run(["codesign", "--force", "--deep", "-s", identity, str(app_bundle)], check=True)

    stage = WORK / "dmg-stage"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    shutil.copytree(app_bundle, stage / app_bundle.name, symlinks=True)
    (stage / "Applications").symlink_to("/Applications")

    out = DIST / f"CrossLab-Desktop-{VERSION}-macos-{machine_arch()}.dmg"
    out.unlink(missing_ok=True)
    say(f"Creating {out.name}")
    subprocess.run(
        ["hdiutil", "create", "-quiet", "-volname", APP_NAME, "-srcfolder", str(stage), "-format", "UDZO", "-ov", str(out)],
        check=True,
    )
    shutil.rmtree(stage, ignore_errors=True)
    return out


def build_linux() -> Path:
    built_dir = run_pyinstaller([], BIN_NAME, onefile=True, icon_path=None)
    binary = built_dir / BIN_NAME
    if not binary.exists():
        raise RuntimeError(f"Expected binary not found: {binary}")

    desktop_entry = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        f"Exec={BIN_NAME}\n"
        "Icon=crosslab-desktop\n"
        "Categories=Network;System;\n"
        "Terminal=false\n"
    ).encode("utf-8")

    out = DIST / f"CrossLab-Desktop-{VERSION}-linux-{machine_arch()}.tar.gz"
    prefix = f"crosslab-desktop-{VERSION}"
    now = int(time.time())
    say(f"Packing {out.name}")
    with tarfile.open(out, "w:gz") as tf:
        def add_bytes(rel: str, data: bytes, mode: int = 0o644) -> None:
            info = tarfile.TarInfo(f"{prefix}/{rel}")
            info.size = len(data)
            info.mode = mode
            info.mtime = now
            tf.addfile(info, io.BytesIO(data))

        add_bytes(BIN_NAME, binary.read_bytes(), mode=0o755)
        add_bytes("crosslab-desktop.desktop", desktop_entry, mode=0o644)
        add_bytes("crosslab-desktop.png", (ROOT / "server/app/mobile/logo.png").read_bytes(), mode=0o644)
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--clean", action="store_true", help="remove temporary build files afterwards")
    args = p.parse_args()

    try:
        import PyInstaller  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError as e:
        sys.exit(f"Missing build dependency ({e.name}). Install with:\n  python -m pip install pyinstaller pillow")

    WORK.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)

    artifact = {"windows": build_windows, "mac": build_macos, "linux": build_linux}[HOST]()
    if args.clean:
        shutil.rmtree(WORK, ignore_errors=True)

    size_mb = artifact.stat().st_size / (1024 * 1024)
    print(f"\n  {artifact.relative_to(ROOT)}  {size_mb:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
