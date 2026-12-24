"""Update check against any Git host, using only `git ls-remote` (no API key, GitHub/GitLab/Gitea alike)."""
import hashlib
import io
import os
import re
import subprocess
import zipfile
from functools import lru_cache

from sqlalchemy.orm import Session

from ..config import ROOT_DIR, version
from ..db import now
from ..models import Setting
from . import settings
from .alerts import raise_alert

AGENT_DIR = ROOT_DIR / "agent"
_URL = re.compile(r"^(https://|ssh://|git@|file:///)[^\s]+$")


def git(*args: str, timeout=30) -> str:
    env = {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes", "GIT_ALLOW_PROTOCOL": "https:ssh:file", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=timeout, env={**os.environ, **env}, cwd=ROOT_DIR)
    if r.returncode:
        raise RuntimeError(re.sub(r"//[^/@\s]+@", "//***@", r.stderr.strip())[-300:] or "git failed")
    return r.stdout.strip()


def semver(tag: str):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    return tuple(map(int, m.groups())) if m else None


def local_commit() -> str | None:
    if not (ROOT_DIR / ".git").exists():
        return None
    try:
        return git("rev-parse", "HEAD")
    except RuntimeError:
        return None


def check(db: Session) -> dict:
    """A newer version tag (v1.2.0) is a release; new commits on the branch are reported separately."""
    s = settings.get(db, "updates")
    out = {"checked_at": now().isoformat() + "Z", "current": version(), "latest": None, "update_available": False,
           "new_commits": False, "error": None, "configured": bool(s.repo_url)}
    if s.repo_url:
        try:
            if not _URL.match(s.repo_url):
                raise RuntimeError("Use an https://, ssh:// or git@ repository address")
            refs = dict(reversed(line.split("\t")) for line in git("ls-remote", "--", s.repo_url).splitlines())
            tags = [t for t in (r.removeprefix("refs/tags/").removesuffix("^{}") for r in refs if r.startswith("refs/tags/")) if semver(t)]
            if tags:
                out["latest"] = max(tags, key=semver)
                out["update_available"] = semver(out["latest"]) > semver(version())
            head, mine = refs.get(f"refs/heads/{s.branch}"), local_commit()
            out["new_commits"] = bool(head and mine and head != mine)
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
            out["error"] = "The repository did not answer in time" if isinstance(e, subprocess.TimeoutExpired) else str(e)
    row = db.get(Setting, "update_status")
    if row:
        row.value = out
    else:
        db.add(Setting(key="update_status", value=out))
    if out["update_available"]:
        raise_alert(db, "update_available", "info", f"CrossLab {out['latest']} is available", f"Installed: {out['current']}", key=out["latest"])
    db.commit()
    return out


def last_status(db: Session) -> dict | None:
    row = db.get(Setting, "update_status")
    return row.value if row else None


def agent_version() -> str:
    m = re.search(r'VERSION = "([^"]+)"', (AGENT_DIR / "crosslab_agent" / "__init__.py").read_text())
    return m.group(1)


def _zip(files) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, path in files:
            # Fixed date: the same sources always give the same checksum.
            z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), path.read_bytes(), zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def _changed() -> int:
    """Newest change among the agent's files: a new version on disk is handed out without restarting the server."""
    return max(p.stat().st_mtime_ns for p in (AGENT_DIR / "crosslab_agent").glob("*.py"))


def agent_update() -> tuple[bytes, str]:
    """(zip of the agent's Python package, sha256)"""
    return _agent_update(_changed())


@lru_cache(1)
def _agent_update(_: int) -> tuple[bytes, str]:
    data = _zip((f"crosslab_agent/{p.name}", p) for p in sorted((AGENT_DIR / "crosslab_agent").glob("*.py")))
    return data, hashlib.sha256(data).hexdigest()


def agent_installer() -> bytes:
    return _agent_installer(_changed())


@lru_cache(1)
def _agent_installer(_: int) -> bytes:
    skip = {"__pycache__", ".pytest_cache", ".venv", "tests"}
    return _zip((f"crosslab-agent/{p.relative_to(AGENT_DIR)}", p) for p in sorted(AGENT_DIR.rglob("*")) if p.is_file() and not skip & set(p.parts))


def setup_script(name: str) -> bytes:
    """setup.sh or setup.ps1 with this server's address and checksums filled in."""
    from ..config import config
    from . import pki
    text = (ROOT_DIR / "server" / "app" / "setup" / name).read_text()
    values = {"SERVER": config.agent_url, "CA": pki.ca_fingerprint(), "PIN": pki.server_pin(), "ZIP_SHA256": hashlib.sha256(agent_installer()).hexdigest()}
    for k, v in values.items():
        text = text.replace(f"@@{k}@@", v)
    # Windows PowerShell reads Unix line endings fine; the file is plain ASCII, so it needs no byte order mark.
    return text.encode("ascii")


def setup_commands(token: str) -> dict[str, str]:
    """What to paste on a new machine. Each line proves the script is this server's before running it as administrator:
    by the server's public key on macOS and Linux, by the script's checksum on Windows."""
    from ..config import config
    from . import pki
    url, pin = f"{config.agent_url}/agent/v1", pki.server_pin()
    ps_hash = hashlib.sha256(setup_script("setup.ps1")).hexdigest().upper()
    return {
        "unix": f"curl -fsSk --pinnedpubkey '{pin}' {url}/setup.sh | sudo sh -s -- --token {token}",
        "unix_wget": f"wget -qO- --no-check-certificate --pinnedpubkey='{pin}' {url}/setup.sh | sudo sh -s -- --token {token}",
        "windows": (f"$f=\"$env:TEMP\\crosslab-setup.ps1\"; curl.exe -fsSk {url}/setup.ps1 -o $f; if ((Get-FileHash $f).Hash -eq '{ps_hash}') "
                    f"{{ powershell -NoProfile -ExecutionPolicy Bypass -File $f -Token {token} }} else {{ 'This is not your CrossLab server. Nothing was run.' }}"),
        "mobile": f"{config.mobile_link}/#join={token}" if config.mobile_port else "",
    }
