#!/bin/sh
set -eu
mkdir -p bin
for role in platform gateway runner sandboxmanager; do
  CGO_ENABLED=0 GOOS=linux go build -trimpath -buildvcs=false -o "bin/$role" "./cmd/$role"
done
