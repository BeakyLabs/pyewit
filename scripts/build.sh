#!/bin/sh
set -eu
. ./scripts/env.sh
pyewit_env quick
pyewit_web_env
(cd web && npm run build)
mkdir -p bin
for role in platform gateway runner sandboxmanager; do
  CGO_ENABLED=0 GOOS=linux go build -trimpath -buildvcs=false -o "bin/$role" "./cmd/$role"
done
python3 -B scripts/identity.py
