#!/bin/sh
set -eu
: "${PYEWIT_IMAGE_PREFIX:?set a dedicated local image prefix}"
: "${PYEWIT_VERSION:?set an exact development version}"
exec python3 -B -m scripts.images "$@"
