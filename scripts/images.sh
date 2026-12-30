#!/bin/sh
set -eu
: "${FORGIA_IMAGE_PREFIX:?set a dedicated local image prefix}"
: "${FORGIA_VERSION:?set an exact development version}"
scripts/build.sh
revision=$(git rev-parse HEAD)
epoch=$(git log -1 --format=%ct)
python3 - <<'PY'
import tarfile
with tarfile.open("bin/storage.tar", "w") as archive:
    directory = tarfile.TarInfo("run/keys")
    directory.type = tarfile.DIRTYPE
    directory.mode = 0o700
    directory.uid = directory.gid = 65532
    archive.addfile(directory)
PY
find bin/platform bin/gateway bin/runner bin/sandboxmanager bin/storage.tar web/dist -exec touch -d "@$epoch" {} +
for role in platform gateway runner sandboxmanager; do
  case "$role" in
    platform) image=forgia ;;
    sandboxmanager) image=forgia-sandbox-manager ;;
    *) image="forgia-$role" ;;
  esac
  docker build --provenance=false --build-arg SOURCE_DATE_EPOCH="$epoch" \
    --build-arg REVISION="$revision" --build-arg VERSION="0.3.0-dev.$revision" \
    --build-arg IMAGE="$image" --build-arg ROLE="$role" -t "$FORGIA_IMAGE_PREFIX/$image:$FORGIA_VERSION" .
done
