#!/bin/sh
set -eu
mode=$1
case "$mode" in quick|intermediate|preflight) ;; *) exit 2 ;; esac
mkdir -p reports
stage=setup
finish() {
  code=$?
  trap - EXIT
  if [ "$code" -ne 0 ]; then
    printf 'pyewit-stage=%s\n' "$stage" >&2
  fi
  stamp="reports/quality-$mode"
  printf '%s %s %s\n' "$(git rev-parse --verify HEAD 2>/dev/null || echo unknown)" "$stage" "$code" >"$stamp.$$.tmp"
  mv "$stamp.$$.tmp" "$stamp.txt"
  exit "$code"
}
trap finish EXIT
. ./scripts/env.sh
case "$1" in
  preflight) pyewit_env check ;;
  *) pyewit_env quick ;;
esac
export PYTHONDONTWRITEBYTECODE=1
quick() {
  stage=secrets
  scripts/secrets.sh staged
  stage=whitespace
  git diff --cached --check
  stage=format
  python3 scripts/packages.py
  stage=identity
  python3 -B scripts/identity.py --index
  stage=format
  unformatted=$(gofmt -l cmd internal scripts)
  test -z "$unformatted" || { echo "Run gofmt"; exit 1; }
  stage=modules
  go mod tidy -diff
  stage=vet
  go vet ./...
  stage=lint
  scripts/lint.sh >reports/lint.log 2>&1 || { code=$?; cat reports/lint.log; exit "$code"; }
  cat reports/lint.log
  if grep -Eiq 'warn(ing)?|level=error' reports/lint.log; then exit 1; fi
  stage=ruff
  ruff check --no-cache scripts tests
  ruff format --check --no-cache scripts tests
  stage=actionlint
  actionlint .github/workflows/*.yml
  stage=duplication
  python3 tests/metrics.py --quick
  stage=web
  pyewit_web_env
  (cd web && npm run check)
}

intermediate() {
  stage=outgoing
  scripts/secrets.sh outgoing "${1:-origin/develop/0.2.0}" "${2:-HEAD}"
  stage=identity
  python3 -B scripts/identity.py --commit "${2:-HEAD}"
  quick
  stage=go-test
  go test -count=1 ./...
  stage=architecture
  python3 tests/architecture.py
  stage=policy
  python3 -m unittest discover -s tests -p 'test_*.py'
  stage=build
  scripts/build.sh
  stage=process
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
    stage=snapshot
    scripts/secrets.sh current
    git diff --quiet && git diff --cached --quiet || { echo "Use a clean checkout"; exit 1; }
    test -z "$(git ls-files --others --exclude-standard)" || { echo "Untracked files"; exit 1; }
    git rev-parse HEAD > reports/commit.txt
    shift
    intermediate "$@"
    stage=browser
    (cd web && npm run lab && npm test && npm run coverage)
    stage=coverage
    python3 tests/postgres.py
    python3 tests/metrics.py
    stage=negative
    python3 tests/negative.py
    stage=merge
    python3 tests/merge_scan.py
    export PYEWIT_IMAGE_PREFIX="localhost/pyewit-test-$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
    export PYEWIT_VERSION=0.3.0
    stage=images
    scripts/images.sh --double
    python3 -m scripts.distribution check reports
    stage=compose
    python3 tests/compose.py
    python3 -m scripts.distribution check reports
    stage=scanners
    python3 scripts/scan.py
    python3 -m scripts.distribution check reports
    stage=reports
    python3 tests/reports.py
    if [ -n "${PYEWIT_IMAGE_OUTPUT:-}" ]; then
      stage=package
      python3 -m scripts.distribution pack "$PYEWIT_IMAGE_OUTPUT"
    fi
    ;;
esac
stage=complete
