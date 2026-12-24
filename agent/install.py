#!/usr/bin/env python3
"""Installs the CrossLab agent. Works on Windows, macOS and Linux; needs Python 3.10 or newer.

  sudo python3 install.py --server https://192.168.1.10:8443 --token XXXX --ca YYYY

Copy the exact line from the dashboard: Machines > Add machines."""
import argparse
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", required=True)
    p.add_argument("--token", required=True)
    p.add_argument("--ca", required=True)
    p.add_argument("--no-enforce", action="store_true", help="observe only: never block, close, isolate, install or shut down")
    p.add_argument("--no-service", action="store_true", help="only set up the files; start it yourself with: python -m crosslab_agent watchdog")
    p.add_argument("--home", type=Path, help="install folder (default: the system location)")
    a = p.parse_args()
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is needed")

    sys.path.insert(0, str(HERE))
    if a.home:
        os.environ["CROSSLAB_AGENT_HOME"] = str(a.home.resolve())
    from crosslab_agent.store import HOME, SYSTEM, is_admin
    if not a.no_service and not is_admin():
        sys.exit("Run this as administrator (sudo on macOS and Linux)")
    print(f"Installing to {HOME}")
    HOME.mkdir(parents=True, exist_ok=True)

    env_dir = HOME / "venv"
    if not env_dir.exists():
        venv.create(env_dir, with_pip=True)
    py = env_dir / ("Scripts/python.exe" if SYSTEM == "windows" else "bin/python")
    subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(HERE / "requirements.txt")], check=True)

    app = HOME / "app" / "crosslab_agent"
    shutil.rmtree(app, ignore_errors=True)
    shutil.copytree(HERE / "crosslab_agent", app, ignore=shutil.ignore_patterns("__pycache__"))
    # Copies from an older install must not count as the good version.
    for old in ("good.zip", "update.pending"):
        (HOME / "data" / old).unlink(missing_ok=True)

    env = {**os.environ, "PYTHONPATH": str(HOME / "app"), "CROSSLAB_AGENT_HOME": str(HOME), "PYTHONDONTWRITEBYTECODE": "1"}
    agent = [str(py), "-m", "crosslab_agent"]
    done = subprocess.run([*agent, "enroll", "--server", a.server, "--token", a.token, "--ca", a.ca, *(["--no-enforce"] if a.no_enforce else [])], env=env, cwd=HOME)
    if done.returncode == 0 and not a.no_service:
        done = subprocess.run([*agent, "install"], env=env, cwd=HOME)
    sys.exit(done.returncode)


if __name__ == "__main__":
    main()
