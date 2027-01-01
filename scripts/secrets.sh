#!/bin/sh
set -eu
. ./scripts/env.sh
pyewit_env secrets
mkdir -p reports
scan() {
  gitleaks "$@" --config .gitleaks.toml --redact=100 --ignore-gitleaks-allow --no-banner \
    --report-format json --report-path "reports/gitleaks-$mode.json"
}
# Show merge resolutions without pruning traversal of any parent.
scan_commits() {
  scan git --log-opts="$1 --diff-merges=first-parent"
}
mode=$1
case "$mode" in
  staged) scan git --pre-commit --staged ;;
  outgoing)
    base=${2:-origin/develop/0.2.0}
    tip=${3:-HEAD}
    git rev-parse --verify "$base^{commit}" >/dev/null
    git rev-parse --verify "$tip^{commit}" >/dev/null
    scan_commits "$base..$tip" ;;
  current)
    tree=$(mktemp -d)
    trap 'rm -rf "$tree"' EXIT
    git checkout-index --all --prefix="$tree/"
    scan dir "$tree" ;;
  history)
    if [ "$(git rev-parse --is-shallow-repository)" != false ]; then
      echo "Full history required. Refusing a shallow checkout." >&2
      exit 1
    fi
    head=$(git rev-parse --verify HEAD)
    count=$(git rev-list --all --count)
    {
      printf 'head=%s\nreachable=%s\nshallow=false\n' "$head" "$count"
      git for-each-ref --format='%(objectname) %(refname)'
    } >reports/gitleaks-history-scope.txt
    scan_commits --all ;;
  *) exit 2 ;;
esac
