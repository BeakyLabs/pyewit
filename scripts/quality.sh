#!/bin/sh
set -eu
. ./scripts/env.sh
case "$1" in
  preflight) forgia_env check ;;
  *) forgia_env quick ;;
esac
mkdir -p reports
export PYTHONDONTWRITEBYTECODE=1
quick() {
  scripts/secrets.sh staged
  git diff --cached --check
  unformatted=$(gofmt -l cmd internal scripts)
  test -z "$unformatted" || { echo "Run gofmt"; exit 1; }
  go mod tidy -diff
  go vet ./...
  golangci-lint run --timeout=5m >reports/lint.log 2>&1 || { cat reports/lint.log; exit 1; }
  cat reports/lint.log
  if grep -Eiq 'warn(ing)?|level=error' reports/lint.log; then exit 1; fi
  ruff check --no-cache scripts tests
  ruff format --check --no-cache scripts tests
  actionlint .github/workflows/*.yml
  python3 tests/metrics.py --quick
}

intermediate() {
  scripts/secrets.sh outgoing "${1:-origin/develop/0.2.0}" "${2:-HEAD}"
  quick
  go test -count=1 ./...
  python3 tests/architecture.py
  python3 -m unittest discover -s tests -p 'test_*.py'
  scripts/build.sh
  python3 tests/process.py
}

case "${1:-}" in
  quick) quick ;;
  intermediate) shift; intermediate "$@" ;;
  preflight)
    if [ -e reports/commit.txt ]; then
      archive=$(mktemp -d .quality-XXXXXXXX)
      mv reports "$archive/"
      mkdir reports
    fi
    scripts/secrets.sh current
    git diff --quiet && git diff --cached --quiet || { echo "Use a clean checkout"; exit 1; }
    test -z "$(git ls-files --others --exclude-standard)" || { echo "Untracked files"; exit 1; }
    git rev-parse HEAD > reports/commit.txt
    shift
    intermediate "$@"
    python3 tests/metrics.py
    python3 tests/negative.py
    python3 tests/merge_scan.py
    export FORGIA_IMAGE_PREFIX="localhost/forgia-test-$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
    export FORGIA_VERSION=0.3.0
    scripts/images.sh
    python3 tests/compose.py
    python3 scripts/scan.py
    python3 tests/reports.py
    ;;
  *) echo "usage: scripts/quality.sh quick|intermediate|preflight [base]"; exit 2 ;;
esac
