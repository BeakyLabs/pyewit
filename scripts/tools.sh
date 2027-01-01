#!/bin/sh
# Explicit installer shared by development setup and CI.
set -eu
[ "$#" -eq 0 ] || { echo "Use scripts/setup.sh for the user-local toolchain." >&2; exit 2; }
command -v python3 >/dev/null || { echo "Install Python 3.11+ and retry scripts/setup.sh" >&2; exit 1; }
python3 -I scripts/toolchain.py install
. ./scripts/env.sh
pyewit_env quick
GOPROXY=https://proxy.golang.org go mod download
go mod verify
python3 -I scripts/web.py install
