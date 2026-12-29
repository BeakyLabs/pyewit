#!/bin/sh
set -eu
. ./scripts/env.sh
forgia_env check
forgia_web_env
go mod verify
go list -deps ./... >/dev/null
python3 -I scripts/hooks.py check
printf 'Verified toolchain: %s\nUser cache: %s\n' "$tools" "$cache"
printf '%s, %s, %s\n' "$(git --version)" "$(python3 --version)" "$(go version)"
if ! git rev-parse --verify --quiet '@{upstream}' >/dev/null; then
  echo 'No upstream yet. Publish Branch or git push -u origin <current-branch> once.'
fi
if ! git rev-parse --verify --quiet 'origin/develop/0.2.0^{commit}' >/dev/null; then
  echo 'First push requires origin/develop/0.2.0. Fetch the previous development branch before publishing.' >&2
fi
echo 'Ready for local checks. Full preflight also requires Docker Compose and network access.'
