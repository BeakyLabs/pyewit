#!/bin/sh
set -eu
: "${FORGIA_IMAGE_PREFIX:?set a dedicated local image prefix}"
: "${FORGIA_VERSION:?set an exact development version}"
exec python3 -B -m scripts.images "$@"
