#!/usr/bin/env bash
#
# Build and tag the MediaHub Docker image.
#
# The version is read from mediactl/__init__.py (the single source of truth,
# also used by hatch for the Python package), so there is exactly one number to
# bump per release. The image is tagged:
#   mediahub:<semver>   the release you're pointing at (e.g. mediahub:0.2.3)
#   mediahub:latest     moving pointer to the newest build
#   mediahub:<git-sha>  exact commit, for reproducibility (optional; --no-sha to skip)
#
# Usage:
#   scripts/build-image.sh            # build + tag (semver, latest, sha)
#   scripts/build-image.sh --no-sha   # skip the git-sha tag
#
set -euo pipefail

cd "$(dirname "$0")/.."   # app root (where the Dockerfile lives)

NO_SHA=0
for arg in "$@"; do
  case "$arg" in
    --no-sha) NO_SHA=1 ;;
    -h|--help) grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown flag: $arg (see --help)" >&2; exit 2 ;;
  esac
done

# --- Resolve the version (single source of truth) --------------------------
VERSION="$(python -c 'import mediactl; print(mediactl.__version__)' 2>/dev/null \
          || .venv/bin/python -c 'import mediactl; print(mediactl.__version__)')"
if [ -z "${VERSION}" ]; then
  echo "error: could not read mediactl.__version__ (is the package importable?)" >&2
  exit 1
fi

IMAGE="nas.family.lan:5009/mediahub"
TAGS=("${IMAGE}:${VERSION}" "${IMAGE}:latest")
if [ "${NO_SHA}" -eq 0 ]; then
  SHA="$(git rev-parse --short HEAD 2>/dev/null || echo "")"
  if [ -n "${SHA}" ]; then TAGS+=("${IMAGE}:${SHA}"); fi
fi

echo "==> version : ${VERSION}"
echo "==> image   : ${IMAGE}"
echo "==> tags    : ${TAGS[*]}"

# --- Build -----------------------------------------------------------------
BUILD_ARGS=()
for tag in "${TAGS[@]}"; do
  BUILD_ARGS+=(--tag "$tag")
done
BUILD_ARGS+=(.)

docker build "${BUILD_ARGS[@]}"

echo "==> done (local image; not pushed)"
