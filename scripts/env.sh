#!/bin/sh
# Sourced by quality and secret checks. Never install from a hook.
forgia_env() {
  command -v python3 >/dev/null || {
    echo 'Install Python 3.11+ and run scripts/setup.sh' >&2
    exit 1
  }
  tools=$(python3 -I scripts/toolchain.py "$1") || exit 1
  cache="$HOME/.cache/forgia/${tools##*/}"
  export PATH="$tools/bin:$tools/go/bin:$PATH"
  export GOROOT="$tools/go" GOPATH="$cache/gopath" GOCACHE="$cache/build"
  export GOMODCACHE="$GOPATH/pkg/mod" GOLANGCI_LINT_CACHE="$cache/lint"
  export GOENV=off GOWORK=off GOTOOLCHAIN=local GOFLAGS=''
  export GOPROXY=off GONOPROXY=none GOVCS='*:off'
}

forgia_web_env() {
  web_bin=$(python3 -I scripts/web.py check) || exit 1
  export JITI_FS_CACHE=false
  export PATH="$web_bin:$PATH"
}
