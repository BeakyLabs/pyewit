#!/bin/sh
set -eu
: "${FORGIA_IMAGE_PREFIX:?set a dedicated local image prefix}"
: "${FORGIA_VERSION:?set an exact development version}"
scripts/build.sh
for role in platform gateway runner sandboxmanager; do
  case "$role" in
    platform) image=forgia ;;
    sandboxmanager) image=forgia-sandbox-manager ;;
    *) image="forgia-$role" ;;
  esac
  docker build --build-arg ROLE="$role" -t "$FORGIA_IMAGE_PREFIX/$image:$FORGIA_VERSION" .
done
