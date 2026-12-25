#!/bin/sh
# Builds the desktop installers on macOS or Linux. Same options as build.py:  ./build.sh  |  ./build.sh windows  |  ./build.sh all
cd "$(dirname "$0")" || exit 1
for p in python3 python3.14 python3.13 python3.12 python3.11 python3.10 server/.venv/bin/python; do
  if "$p" -c 'import sys, venv; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then exec "$p" build.py "$@"; fi
done
echo "Python 3.10 or newer is needed" >&2
exit 1
