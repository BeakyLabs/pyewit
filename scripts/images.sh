#!/bin/sh
set -eu
: "${FORGIA_IMAGE_PREFIX:?set a dedicated local image prefix}"
: "${FORGIA_VERSION:?set an exact development version}"
scripts/build.sh
revision=$(git rev-parse HEAD)
epoch=$(git log -1 --format=%ct)
python3 - <<'PY'
import tarfile
for role, path in {
    "platform": "run/keys",
    "gateway": "var/lib/forgia/gateway",
    "runner": "var/lib/forgia/runner",
    "sandboxmanager": "var/lib/forgia/sandboxes",
}.items():
    with tarfile.open(f"bin/{role}.tar", "w") as archive:
        directory = tarfile.TarInfo(path)
        directory.type = tarfile.DIRTYPE
        directory.mode = 0o700
        directory.uid = directory.gid = 65532
        archive.addfile(directory)
PY
find web/dist -exec touch -d "@$epoch" {} +
for role in platform gateway runner sandboxmanager; do
  case "$role" in
    platform) image=forgia ;;
    sandboxmanager) image=forgia-sandbox-manager ;;
    *) image="forgia-$role" ;;
  esac
  touch -d "@$epoch" "bin/$role" "bin/$role.tar"
  # COPY cache keys ignore source mtimes. Also normalize directories created by BuildKit.
  docker buildx build --no-cache --output type=docker,rewrite-timestamp=true \
    --provenance=false --build-arg SOURCE_DATE_EPOCH="$epoch" \
    --build-arg REVISION="$revision" --build-arg VERSION="0.3.0-dev.$revision" \
    --build-arg IMAGE="$image" --build-arg ROLE="$role" -t "$FORGIA_IMAGE_PREFIX/$image:$FORGIA_VERSION" .
done
