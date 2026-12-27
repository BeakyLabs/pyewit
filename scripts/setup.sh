#!/bin/sh
set -eu
[ -f scripts/tools.lock ] || { echo "Run scripts/setup.sh from the repository root" >&2; exit 1; }
command -v python3 >/dev/null || { echo "Install Python 3.11+ first" >&2; exit 1; }
case "$*" in
  '') python3 -I scripts/hooks.py inspect
      scripts/tools.sh
      python3 -I scripts/hooks.py enable
      exec scripts/doctor.sh ;;
  --remove) exec python3 -I scripts/hooks.py remove ;;
  *) echo "Usage: scripts/setup.sh [--remove]" >&2; exit 2 ;;
esac
