#!/bin/sh
# Launches the CrossLab Server & Dashboard desktop app on macOS or Linux.
# Examples:
#   ./desktop.sh                # open launcher window
#   ./desktop.sh --start        # auto-start server
#   ./desktop.sh --start --open # auto-start server and open dashboard window
#   ./desktop.sh --check        # show config and server status without GUI
cd "$(dirname "$0")" || exit 1

for p in server/.venv/bin/python python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
  if command -v "$p" >/dev/null 2>&1 || [ -x "$p" ]; then
    if "$p" -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
      exec "$p" desktop.py "$@"
    fi
  fi
done

echo "Error: Python 3.10+ with tkinter is needed to launch CrossLab Desktop." >&2
echo "  macOS:  brew install python-tk" >&2
echo "  Ubuntu: sudo apt install python3-tk" >&2
exit 1
