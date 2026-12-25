#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

usage() {
  cat <<'EOF'
CrossLab version & release helper.

Usage:
  ./version.sh show
  ./version.sh check
  ./version.sh notes <version>
  ./version.sh <patch|minor|major|X.Y.Z> [options]

Options (for bumping a new version):
  --note, -m <text>   Add a change/feature bullet to the new version in CHANGELOG.md (repeatable)
  --next <text>       Add an upcoming feature bullet under ## [Unreleased] for the next version (repeatable)
  --date <YYYY-MM-DD> Override release date (default: today)
  --title <text>      Custom git commit message (default: chore(release): v<NEW>)
  --no-git-log        Skip auto-collecting git commits since the last tag/version change
  --commit            Stage and commit updated version and doc files
  --tag               Create annotated git tag v<NEW> (implies --commit)
  --push              Push current branch and tag v<NEW> to origin to trigger GitHub Actions (implies --commit --tag)
  --allow-dirty       Allow --commit/--tag/--push when other uncommitted files exist
  --dry-run           Preview all updates without modifying files or git state
  -h, --help          Show this help message

Examples:
  ./version.sh show
  ./version.sh check
  ./version.sh minor --note "Add auto-release GitHub Action" --next "macOS notarization" --dry-run
  ./version.sh patch --note "Fix agent reconnect delay" --push
  ./version.sh 2.0.0 --note "Major dashboard redesign" --tag
EOF
}

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required" >&2
  exit 1
fi

run_py() {
  python3 - "$ROOT_DIR" "$@" <<'PY'
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(sys.argv[1])
CMD = sys.argv[2]
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
PLACEHOLDER = "_Add upcoming features or fixes here before running `./version.sh`._"


def read_text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def write_text(rel: str, text: str) -> None:
    (ROOT / rel).write_text(text, encoding="utf-8")


def get_versions() -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    version_file = ROOT / "VERSION"
    out["VERSION"] = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else None

    init_file = ROOT / "agent/crosslab_agent/__init__.py"
    if init_file.exists():
        m = re.search(r'^VERSION\s*=\s*"([^"]+)"', init_file.read_text(encoding="utf-8"), re.MULTILINE)
        out["agent/crosslab_agent/__init__.py"] = m.group(1) if m else None

    pkg_file = ROOT / "web/package.json"
    if pkg_file.exists():
        data = json.loads(pkg_file.read_text(encoding="utf-8"))
        out["web/package.json"] = data.get("version")

    lock_file = ROOT / "web/package-lock.json"
    if lock_file.exists():
        data = json.loads(lock_file.read_text(encoding="utf-8"))
        top = data.get("version")
        root_pkg = data.get("packages", {}).get("", {}).get("version")
        out["web/package-lock.json"] = top if top == root_pkg else f"{top} (packages['']: {root_pkg})"

    checklist_file = ROOT / "CHECKLIST.md"
    if checklist_file.exists():
        m = re.search(r"^# CrossLab (\d+\.\d+\.\d+)\b", checklist_file.read_text(encoding="utf-8"), re.MULTILINE)
        out["CHECKLIST.md"] = m.group(1) if m else None

    readme_file = ROOT / "README.md"
    if readme_file.exists():
        hits = sorted(set(re.findall(r"CrossLab-Agent-(\d+\.\d+\.\d+)-", readme_file.read_text(encoding="utf-8"))))
        out["README.md"] = ", ".join(hits) if hits else None

    return out


def git_out(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        return ""
    return r.stdout.strip()


def latest_tag() -> str:
    tags = [t for t in git_out("tag", "--list", "v*", "--sort=-v:refname").splitlines() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    return tags[0] if tags else ""


def extract_section(changelog: str, heading: str) -> str:
    pattern = re.compile(rf"^## \[{re.escape(heading)}\][^\n]*\n(.*?)(?=^## \[|\Z)", re.MULTILINE | re.DOTALL)
    m = pattern.search(changelog)
    return m.group(1).strip() if m else ""


def clean_bullets(text: str) -> list[str]:
    items: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line in (f"- {PLACEHOLDER}", PLACEHOLDER):
            continue
        if line.startswith("- ") or line.startswith("* "):
            line = line[2:].strip()
        if line and line not in items:
            items.append(line)
    return items


def collect_git_commits(tag: str) -> list[str]:
    if not (ROOT / ".git").exists():
        return []
    if tag:
        log = git_out("log", f"{tag}..HEAD", "--no-merges", "--pretty=format:%s")
    else:
        last_ver_commit = git_out("log", "-n", "1", "--pretty=format:%H", "--", "VERSION")
        if last_ver_commit:
            log = git_out("log", f"{last_ver_commit}..HEAD", "--no-merges", "--pretty=format:%s")
        else:
            log = git_out("log", "-n", "15", "--no-merges", "--pretty=format:%s")
    skip_prefixes = ("chore(release):", "release:")
    commits: list[str] = []
    for line in log.splitlines():
        s = line.strip()
        if not s or s.lower().startswith(skip_prefixes):
            continue
        if s not in commits:
            commits.append(s)
    return commits


def bump_version(current: str, spec: str) -> str:
    m = SEMVER_RE.match(current)
    if not m:
        raise SystemExit(f"Error: current VERSION '{current}' is not valid X.Y.Z semver")
    major, minor, patch = map(int, m.groups())
    if spec == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if spec == "minor":
        return f"{major}.{minor + 1}.0"
    if spec == "major":
        return f"{major + 1}.0.0"
    clean = spec[1:] if spec.startswith("v") else spec
    if not SEMVER_RE.match(clean):
        raise SystemExit(f"Error: invalid version target '{spec}'. Use patch, minor, major, or X.Y.Z")
    if tuple(map(int, clean.split("."))) <= (major, minor, patch):
        raise SystemExit(f"Error: new version '{clean}' must be greater than current version '{current}'")
    return clean


def update_json_version(rel: str, new_ver: str, is_lock: bool = False) -> tuple[bool, str]:
    path = ROOT / rel
    if not path.exists():
        return False, "missing"
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    old = data.get("version")
    data["version"] = new_ver
    changed = old != new_ver
    if is_lock and isinstance(data.get("packages"), dict) and isinstance(data["packages"].get(""), dict):
        old_root = data["packages"][""].get("version")
        if old_root != new_ver:
            data["packages"][""]["version"] = new_ver
            changed = True
    if not changed:
        return False, f"{old} (unchanged)"
    updated = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    return True, updated


def cmd_show() -> None:
    versions = get_versions()
    current = versions.get("VERSION") or "(missing)"
    tag = latest_tag() or "(none)"
    print(f"Current VERSION: {current}")
    print(f"Latest git tag:  {tag}")
    print("\nTracked files:")
    for name, ver in versions.items():
        status = "OK" if ver == current else "DIFF"
        print(f"  [{status}] {name:<35} {ver or '(not found)'}")
    changelog_path = ROOT / "CHANGELOG.md"
    if changelog_path.exists():
        unreleased = clean_bullets(extract_section(changelog_path.read_text(encoding="utf-8"), "Unreleased"))
        print(f"\nUnreleased notes in CHANGELOG.md: {len(unreleased)}")
        for item in unreleased:
            print(f"  - {item}")


def cmd_check() -> None:
    strict = os.environ.get("CROSSLAB_CHECK_STRICT", "1") == "1"
    versions = get_versions()
    current = versions.get("VERSION") or ""
    if not SEMVER_RE.match(current):
        raise SystemExit(f"Error: VERSION '{current}' is not valid X.Y.Z semver")

    required = ["agent/crosslab_agent/__init__.py", "web/package.json"]
    if strict:
        required += ["web/package-lock.json", "CHECKLIST.md", "README.md"]

    errors = []
    warnings = []
    for name, ver in versions.items():
        if name == "VERSION":
            continue
        if ver != current:
            msg = f"{name} has '{ver}' (expected '{current}')"
            if name in required:
                errors.append(msg)
            else:
                warnings.append(msg)

    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"OK: CrossLab version {current} is in sync across checked files.")


def cmd_notes() -> None:
    ver = sys.argv[3].lstrip("v")
    changelog_path = ROOT / "CHANGELOG.md"
    if not changelog_path.exists():
        return
    section = extract_section(changelog_path.read_text(encoding="utf-8"), ver)
    if section:
        print(section)


def cmd_bump() -> None:
    spec = sys.argv[3]
    rel_date = os.environ.get("REL_DATE") or date.today().isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", rel_date):
        raise SystemExit(f"Error: --date '{rel_date}' must be YYYY-MM-DD")
    dry_run = os.environ.get("DRY_RUN") == "1"
    include_git = os.environ.get("NO_GIT_LOG") != "1"
    notes = json.loads(os.environ.get("NOTES_JSON", "[]"))
    next_items = json.loads(os.environ.get("NEXT_JSON", "[]"))

    current = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    new_ver = bump_version(current, spec)
    tag = latest_tag()

    # Check if tag already exists locally
    if (ROOT / ".git").exists():
        existing = git_out("tag", "--list", f"v{new_ver}")
        if existing:
            raise SystemExit(f"Error: git tag v{new_ver} already exists")

    planned: dict[str, str] = {}
    summary: list[str] = []

    planned["VERSION"] = f"{new_ver}\n"
    summary.append(f"VERSION: {current} -> {new_ver}")

    init_rel = "agent/crosslab_agent/__init__.py"
    if (ROOT / init_rel).exists():
        text = read_text(init_rel)
        new_text, count = re.subn(r'^(VERSION\s*=\s*")[^"]+(")', rf"\g<1>{new_ver}\g<2>", text, count=1, flags=re.MULTILINE)
        if count != 1:
            raise SystemExit(f"Error: could not update VERSION in {init_rel}")
        planned[init_rel] = new_text
        summary.append(f"{init_rel}: updated to {new_ver}")

    for pkg_rel, is_lock in (("web/package.json", False), ("web/package-lock.json", True)):
        changed, payload = update_json_version(pkg_rel, new_ver, is_lock=is_lock)
        if changed:
            planned[pkg_rel] = payload
            summary.append(f"{pkg_rel}: updated to {new_ver}")

    checklist_rel = "CHECKLIST.md"
    if (ROOT / checklist_rel).exists():
        text = read_text(checklist_rel)
        new_text, count = re.subn(r"^(# CrossLab )\d+\.\d+\.\d+\b", rf"\g<1>{new_ver}", text, count=1, flags=re.MULTILINE)
        if count:
            planned[checklist_rel] = new_text
            summary.append(f"{checklist_rel}: header updated to {new_ver}")

    readme_rel = "README.md"
    if (ROOT / readme_rel).exists():
        text = read_text(readme_rel)
        new_text, count = re.subn(r"(CrossLab-Agent-)\d+\.\d+\.\d+(-)", rf"\g<1>{new_ver}\g<2>", text)
        if count:
            planned[readme_rel] = new_text
            summary.append(f"{readme_rel}: {count} installer filename(s) updated to {new_ver}")

    # Build CHANGELOG.md update
    changelog_rel = "CHANGELOG.md"
    changelog_path = ROOT / changelog_rel
    if changelog_path.exists():
        cl_text = changelog_path.read_text(encoding="utf-8")
    else:
        cl_text = (
            "# Changelog\n\n"
            "All notable changes to CrossLab are documented in this file.\n"
            "Versions follow [Semantic Versioning](https://semver.org/) (`MAJOR.MINOR.PATCH`).\n\n"
            "## [Unreleased]\n\n"
            f"- {PLACEHOLDER}\n"
        )

    unreleased_existing = clean_bullets(extract_section(cl_text, "Unreleased"))
    release_items: list[str] = []
    for item in [*unreleased_existing, *[n.strip() for n in notes if n.strip()]]:
        if item and item not in release_items:
            release_items.append(item)
    if include_git:
        for c in collect_git_commits(tag):
            if c not in release_items:
                release_items.append(c)
    if not release_items:
        release_items.append(f"Release CrossLab {new_ver}.")

    new_unreleased_items: list[str] = []
    for item in next_items:
        s = item.strip()
        if s and s not in new_unreleased_items:
            new_unreleased_items.append(s)

    unreleased_block = "\n".join(f"- {item}" for item in new_unreleased_items) if new_unreleased_items else f"- {PLACEHOLDER}"
    release_block = "\n".join(f"- {item}" for item in release_items)

    new_head = (
        f"## [Unreleased]\n\n{unreleased_block}\n\n"
        f"## [{new_ver}] - {rel_date}\n\n{release_block}\n\n"
    )
    unreleased_re = re.compile(r"^## \[Unreleased\][^\n]*\n.*?(?=^## \[|\Z)", re.MULTILINE | re.DOTALL)
    if unreleased_re.search(cl_text):
        new_cl = unreleased_re.sub(new_head, cl_text, count=1)
    else:
        first_ver = re.search(r"^## \[", cl_text, re.MULTILINE)
        if first_ver:
            pos = first_ver.start()
            new_cl = cl_text[:pos] + new_head + cl_text[pos:]
        else:
            new_cl = cl_text.rstrip() + "\n\n" + new_head

    planned[changelog_rel] = new_cl
    summary.append(f"{changelog_rel}: added [{new_ver}] ({len(release_items)} item(s)) and refreshed [Unreleased]")

    print(f"Version bump: {current} -> {new_ver} ({rel_date})")
    for line in summary:
        print(f"  - {line}")
    print("\n--- CHANGELOG.md preview ---")
    print(f"## [Unreleased]\n\n{unreleased_block}\n\n## [{new_ver}] - {rel_date}\n\n{release_block}")
    print("----------------------------")

    if dry_run:
        print("\nDry run: no files were modified.")
    else:
        for rel, content in planned.items():
            write_text(rel, content)
        print(f"\nUpdated {len(planned)} file(s) to {new_ver}.")

    # Export metadata for bash git actions
    meta_file = os.environ.get("META_FILE")
    if meta_file:
        meta = {
            "old_version": current,
            "new_version": new_ver,
            "tag": f"v{new_ver}",
            "files": list(planned.keys()),
            "release_notes": release_block,
        }
        Path(meta_file).write_text(json.dumps(meta), encoding="utf-8")


if CMD == "show":
    cmd_show()
elif CMD == "check":
    cmd_check()
elif CMD == "notes":
    cmd_notes()
elif CMD == "bump":
    cmd_bump()
else:
    raise SystemExit(f"Unknown internal command: {CMD}")
PY
}

if [[ $# -eq 0 ]]; then
  run_py show
  exit 0
fi

case "$1" in
  -h|--help|help)
    usage
    exit 0
    ;;
  show)
    run_py show
    exit 0
    ;;
  check)
    CROSSLAB_CHECK_STRICT="${CROSSLAB_CHECK_STRICT:-1}" run_py check
    exit 0
    ;;
  notes)
    if [[ $# -lt 2 ]]; then
      echo "Error: notes requires a version (e.g. ./version.sh notes 1.11.0)" >&2
      exit 1
    fi
    run_py notes "$2"
    exit 0
    ;;
esac

TARGET="$1"
shift

NOTES_LIST=()
NEXT_LIST=()
REL_DATE=""
COMMIT_TITLE=""
NO_GIT_LOG=0
DO_COMMIT=0
DO_TAG=0
DO_PUSH=0
ALLOW_DIRTY=0
DRY_RUN=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --note|-m)
      [[ $# -ge 2 ]] || { echo "Error: $1 requires a value" >&2; exit 1; }
      NOTES_LIST+=("$2")
      shift 2
      ;;
    --next)
      [[ $# -ge 2 ]] || { echo "Error: --next requires a value" >&2; exit 1; }
      NEXT_LIST+=("$2")
      shift 2
      ;;
    --date)
      [[ $# -ge 2 ]] || { echo "Error: --date requires YYYY-MM-DD" >&2; exit 1; }
      REL_DATE="$2"
      shift 2
      ;;
    --title)
      [[ $# -ge 2 ]] || { echo "Error: --title requires a value" >&2; exit 1; }
      COMMIT_TITLE="$2"
      shift 2
      ;;
    --no-git-log)
      NO_GIT_LOG=1
      shift
      ;;
    --commit)
      DO_COMMIT=1
      shift
      ;;
    --tag)
      DO_COMMIT=1
      DO_TAG=1
      shift
      ;;
    --push)
      DO_COMMIT=1
      DO_TAG=1
      DO_PUSH=1
      shift
      ;;
    --allow-dirty)
      ALLOW_DIRTY=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: unknown option '$1'" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# Serialize repeatable note/next arrays safely via Python (Bash 3.2 friendly)
NOTES_JSON="$(
  python3 -c 'import json, sys; print(json.dumps(sys.argv[1:]))' ${NOTES_LIST[@]+"${NOTES_LIST[@]}"}
)"
NEXT_JSON="$(
  python3 -c 'import json, sys; print(json.dumps(sys.argv[1:]))' ${NEXT_LIST[@]+"${NEXT_LIST[@]}"}
)"

if [[ "$DO_COMMIT" -eq 1 && "$ALLOW_DIRTY" -eq 0 && "$DRY_RUN" -eq 0 ]]; then
  if [[ -n "$(git status --porcelain -- . ':(exclude)VERSION' ':(exclude)agent/crosslab_agent/__init__.py' ':(exclude)web/package.json' ':(exclude)web/package-lock.json' ':(exclude)CHECKLIST.md' ':(exclude)README.md' ':(exclude)CHANGELOG.md')" ]]; then
    echo "Error: working tree has other uncommitted changes. Commit/stash them or pass --allow-dirty." >&2
    exit 1
  fi
fi

META_FILE="$(mktemp)"
trap 'rm -f "$META_FILE"' EXIT

NOTES_JSON="$NOTES_JSON" \
NEXT_JSON="$NEXT_JSON" \
REL_DATE="$REL_DATE" \
NO_GIT_LOG="$NO_GIT_LOG" \
DRY_RUN="$DRY_RUN" \
META_FILE="$META_FILE" \
run_py bump "$TARGET"

NEW_VERSION="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["new_version"])' "$META_FILE")"
TAG_NAME="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["tag"])' "$META_FILE")"
COMMIT_MSG="${COMMIT_TITLE:-chore(release): ${TAG_NAME}}"

if [[ "$DO_COMMIT" -eq 1 ]]; then
  BRANCH="$(git rev-parse --abbrev-ref HEAD)"
  FILES_TO_ADD=()
  while IFS= read -r f; do
    [[ -n "$f" ]] && FILES_TO_ADD+=("$f")
  done < <(python3 -c 'import json, sys; print("\n".join(json.load(open(sys.argv[1]))["files"]))' "$META_FILE")

  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo ""
    echo "Dry run git steps:"
    echo "  git add -- ${FILES_TO_ADD[*]}"
    echo "  git commit -m \"$COMMIT_MSG\""
    if [[ "$DO_TAG" -eq 1 ]]; then
      echo "  git tag -a $TAG_NAME -m \"CrossLab $TAG_NAME\""
    fi
    if [[ "$DO_PUSH" -eq 1 ]]; then
      echo "  git push origin $BRANCH $TAG_NAME"
    fi
    exit 0
  fi

  git add -- "${FILES_TO_ADD[@]}"
  git commit -m "$COMMIT_MSG"

  if [[ "$DO_TAG" -eq 1 ]]; then
    TAG_MSG_FILE="$(mktemp)"
    python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); print(f"CrossLab {d[\"tag\"]}\n\n{d[\"release_notes\"]}")' "$META_FILE" > "$TAG_MSG_FILE"
    git tag -a "$TAG_NAME" -F "$TAG_MSG_FILE"
    rm -f "$TAG_MSG_FILE"
    echo "Created tag: $TAG_NAME"
  fi

  if [[ "$DO_PUSH" -eq 1 ]]; then
    git push origin "$BRANCH" "$TAG_NAME"
    echo "Pushed $BRANCH and $TAG_NAME to origin. GitHub Actions will auto-build and publish the release."
  elif [[ "$DO_TAG" -eq 1 ]]; then
    echo "Next step to publish via GitHub Actions:"
    echo "  git push origin $BRANCH $TAG_NAME"
  fi
elif [[ "$DRY_RUN" -eq 0 ]]; then
  echo ""
  echo "Next steps to publish via GitHub Actions:"
  echo "  git add VERSION agent/crosslab_agent/__init__.py web/package.json web/package-lock.json CHECKLIST.md README.md CHANGELOG.md"
  echo "  git commit -m \"$COMMIT_MSG\""
  echo "  git tag -a $TAG_NAME -m \"CrossLab $TAG_NAME\""
  echo "  git push origin HEAD $TAG_NAME"
fi
