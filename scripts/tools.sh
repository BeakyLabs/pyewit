#!/bin/sh
# Install into an explicit tools directory. No root privileges required.
set -eu
dest=${1:?pass an absolute installation directory}
case "$dest" in /*) ;; *) echo "Use an absolute directory"; exit 1 ;; esac
mkdir -p "$dest"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
arch=$(go env GOARCH)
test "$(go env GOOS)" = linux
test "$(go env GOVERSION)" = go1.27.5
while read -r platform name project tag asset digest; do
  test "$arch" = "$platform" || continue
  curl -fsSL --retry 3 "https://github.com/$project/releases/download/$tag/$asset" -o "$work/$asset"
  echo "$digest  $work/$asset" | sha256sum -c -
  case "$asset" in
    *.tar.gz)
      mkdir "$work/$name.d"
      tar -xzf "$work/$asset" -C "$work/$name.d"
      install -m 755 "$(find "$work/$name.d" -name "$name" -type f)" "$dest/$name" ;;
    *) install -m 755 "$work/$asset" "$dest/$name" ;;
  esac
done < scripts/tools.lock
GOBIN="$dest" go install golang.org/x/vuln/cmd/govulncheck@v1.11.0
for tool in golangci-lint gitleaks opengrep osv-scanner trivy govulncheck ruff actionlint; do
  test -x "$dest/$tool"
done
