#!/bin/sh
# CrossLab agent installer for macOS and Linux. Made by the server for the command on the dashboard:
#   curl ... setup.sh | sudo sh -s -- --token XXXX [--no-enforce]
# Everything is inside main, so a download that was cut short runs nothing.
set -eu

SERVER='@@SERVER@@'
CA='@@CA@@'
PIN='@@PIN@@'
ZIP_SHA256='@@ZIP_SHA256@@'
PY_VERSION=3.12.10

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nCrossLab: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

# The agent needs Python 3.9 or newer that can make virtual environments.
good_python() {
  "$1" -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1
}

find_python() {
  for p in /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
           python3.14 python3.13 python3.12 python3.11 python3.10 python3.9 python3; do
    # On a Mac without developer tools this one is only a stub that opens a dialog.
    if [ "$(uname)" = Darwin ] && [ "$p" = python3 ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
    p=$(command -v "$p" 2>/dev/null) || continue
    if good_python "$p"; then echo "$p"; return 0; fi
  done
  return 1
}

fetch() { # url file: from the CrossLab server, accepted only with its own key
  if have curl; then curl -fsSk --pinnedpubkey "$PIN" "$1" -o "$2"
  else wget -q --no-check-certificate --pinnedpubkey="$PIN" "$1" -O "$2"; fi
}

checksum() { if have sha256sum; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

install_python_macos() {
  pkg="$TMP/python.pkg"
  curl -fsS "https://www.python.org/ftp/python/$PY_VERSION/python-$PY_VERSION-macos11.pkg" -o "$pkg" || die "Python could not be downloaded from python.org"
  pkgutil --check-signature "$pkg" | grep -q 'Python Software Foundation (BMM5U3QVKW)' || die "The Python installer is not signed by the Python Software Foundation; nothing was installed"
  installer -pkg "$pkg" -target / >/dev/null
}

install_packages_linux() { # Python, plus the firewall tool that cutting a machine off needs
  if have apt-get; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq && apt-get install -y -qq --no-install-recommends python3 python3-venv python3-tk iptables >/dev/null
  elif have dnf; then dnf install -y -q python3 python3-tkinter iptables-nft >/dev/null
  elif have yum; then yum install -y -q python3 python3-tkinter iptables >/dev/null
  elif have zypper; then 
    # The plain python3 of openSUSE Leap 15 is too old; newer ones are packages of their own, named by version.
    zypper -nq install iptables >/dev/null
    for v in 313 312 311; do zypper -nq install "python$v" "python$v-tk" >/dev/null 2>&1 && break; done
  elif have pacman; then pacman -Sy --noconfirm --needed python tk iptables >/dev/null
  elif have apk; then apk add -q python3 py3-pip python3-tkinter iptables
  else die "No known package manager here. Install Python 3.9 or newer, then run this again."; fi
}

main() {
  TOKEN='' EXTRA=''
  while [ $# -gt 0 ]; do
    case "$1" in
      --token) [ $# -ge 2 ] || die "--token needs a value"; TOKEN=$2; shift 2 ;;
      --no-enforce|--no-service) EXTRA="$EXTRA $1"; shift ;;
      *) die "Unknown option $1" ;;
    esac
  done
  [ -n "$TOKEN" ] || die "The --token is missing. Copy the whole line from the dashboard."
  [ "$(id -u)" = 0 ] || die "Run this with sudo"
  TMP=$(mktemp -d)
  trap 'rm -rf "$TMP"' EXIT

  if ! PY=$(find_python) || { [ "$(uname)" = Linux ] && ! have iptables; }; then
    say "Installing what is missing (Python)"
    if [ "$(uname)" = Darwin ]; then install_python_macos; else install_packages_linux; fi
    PY=$(find_python) || die "This system has no Python 3.9 or newer. Install one, then run this again."
  fi
  say "Downloading the agent"
  fetch "$SERVER/agent/v1/installer.zip" "$TMP/agent.zip" || die "The download failed, or this is not your CrossLab server"
  [ "$(checksum "$TMP/agent.zip")" = "$ZIP_SHA256" ] || die "The download is damaged or was changed. Make a new command on the dashboard."
  "$PY" -m zipfile -e "$TMP/agent.zip" "$TMP"
  say "Installing"
  # shellcheck disable=SC2086
  "$PY" "$TMP/crosslab-agent/install.py" --server "$SERVER" --token "$TOKEN" --ca "$CA" $EXTRA
}

main "$@"
