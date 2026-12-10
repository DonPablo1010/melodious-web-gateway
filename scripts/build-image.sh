#!/usr/bin/env bash
# One place for the build arguments, so the published image is built exactly
# like the one that was tested.
#
#   build-image.sh test <arch>          uncached single-platform build, loaded
#                                       locally as gateway-check:<arch>
#   build-image.sh publish <metadata>   multi-platform build with provenance and
#                                       SBOM, pushed by digest only (no tag);
#                                       reuses the cache of the test builds
#
# Needs SOURCE_URL, SHA, BASE and IMAGE; VERSION and UPSTREAM_VERSION are optional.
set -euo pipefail
: "${SOURCE_URL:?}" "${SHA:?}" "${BASE:?}" "${IMAGE:?}"
common=(
  -f upstream/web-gateway/Dockerfile
  --build-arg "PYTHON_IMAGE=$BASE"
  --build-arg "SOURCE_URL=$SOURCE_URL"
  --build-arg "VCS_REF=$SHA"
  --build-arg "IMAGE_VERSION=${VERSION:-sha-$SHA}"
  --label "io.melodious.base=$BASE"
)
# Stable builds from an upstream release tag record that upstream version.
if [[ -n "${UPSTREAM_VERSION:-}" ]]; then
  common+=(--label "io.melodious.upstream-version=$UPSTREAM_VERSION")
fi
case ${1:-} in
  test)
    docker buildx build "${common[@]}" --platform "linux/$2" --pull --no-cache \
      --provenance=false --sbom=false --load -t "gateway-check:$2" upstream
    ;;
  publish)
    # push-by-digest: nothing is tagged until scripts/publish-image.sh has
    # checked the pushed index. An index left untagged by a failed check is
    # an orphan for the cleanup workflow.
    docker buildx build "${common[@]}" --platform linux/amd64,linux/arm64 \
      --provenance=mode=max --sbom=true --metadata-file "$2" \
      --output "type=image,name=$IMAGE,push-by-digest=true,name-canonical=true,push=true,oci-mediatypes=true" \
      upstream
    ;;
  *)
    echo "usage: $0 test <arch> | publish <metadata-file>" >&2
    exit 2
    ;;
esac
