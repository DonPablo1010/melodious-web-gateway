#!/usr/bin/env bash
# Publish the images tested by the build job.
#
# 1. edge: stop if edge already has this upstream commit and base digest.
#    stable: stop if the version tag exists (checked again before tagging).
# 2. Build linux/amd64 + linux/arm64 from the test builds' cache, with SLSA
#    provenance (mode=max) and an SPDX SBOM, and push the index by digest.
# 3. Check the pushed index: both platforms, one attestation manifest with
#    provenance and SBOM per platform, and per platform the same filesystem
#    layers, labels and runtime config as the tested gateway-check:<arch>.
# 4. Only then tag it: the unique build tag plus edge, or the stable version
#    X.Y.Z-rN plus the floating tags it is the highest for (X.Y.Z, X.Y,
#    latest; see scripts/stable-tags.py).
#
# Nothing else is tagged: platform and attestation manifests are reachable only
# through the index and appear as untagged versions in GHCR. They are part of
# the image and must never be deleted on their own.
set -euo pipefail
: "${IMAGE:?}" "${CHANNEL:?}" "${SHA:?}" "${BASE:?}" "${GITHUB_RUN_ID:?}" "${GITHUB_RUN_ATTEMPT:?}"
[[ "$CHANNEL" == edge || "$CHANNEL" == stable ]]
archs=(amd64 arm64)
here=$(dirname "$0")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

raw() { docker buildx imagetools inspect --raw "$1"; }
digest_of() { raw "$1" | sha256sum | awk '{print "sha256:" $1}'; }
fail() { echo "::error::$*"; exit 1; }
# Digest of the linux/<arch> manifest in an index document (stdin).
platform_digest() {
  jq -r --arg a "$1" '[.manifests[] | select(.platform.os == "linux" and .platform.architecture == $a) | .digest] | if length == 1 then .[0] else "" end'
}
runtime_config() { jq -cS '{Entrypoint, Cmd, User, Env, WorkingDir, ExposedPorts, Labels}'; }

stable_tag_absent() {
  # Never reuse a stable tag. A failed lookup other than a missing manifest is
  # a hard error, not permission to overwrite.
  local out
  if out=$(docker manifest inspect "$IMAGE:$VERSION" 2>&1); then
    fail "Stable tag $VERSION already exists"
  elif ! grep -Eqi 'manifest unknown|no such manifest' <<< "$out"; then
    echo "$out"; exit 1
  fi
}

if [[ "$CHANNEL" == edge ]]; then
  if edge=$(raw "$IMAGE:edge" 2> "$work/edge.err"); then
    d=$(platform_digest amd64 <<< "$edge")
    [[ "$d" =~ ^sha256:[0-9a-f]{64}$ ]] || fail "edge has no single linux/amd64 manifest"
    old=$(docker buildx imagetools inspect "$IMAGE@$d" --format '{{json .Image}}' |
      jq -r '[.config.Labels["org.opencontainers.image.revision"], .config.Labels["io.melodious.base"]] | join(" ")')
    if [[ "$old" == "$SHA $BASE" ]]; then
      echo "Edge already matches upstream and base digest; nothing published."
      echo "published=false" >> "${GITHUB_OUTPUT:-/dev/null}"
      exit 0
    fi
    # Upstream revision edge had before; the follow-up job reports what changed.
    echo "previous_revision=${old%% *}" >> "${GITHUB_OUTPUT:-/dev/null}"
  elif ! grep -Eqi 'not found|manifest unknown' "$work/edge.err"; then
    cat "$work/edge.err"; exit 1
  fi
else
  [[ "${VERSION:-}" =~ ^[0-9]+\.[0-9]+\.[0-9]+-r[0-9]+$ ]] || fail "Stable needs VERSION=X.Y.Z-rN, got '${VERSION:-}'"
  [[ "${VERSION%-r*}" == "${UPSTREAM_VERSION:-}" ]] || fail "VERSION $VERSION does not match upstream ${UPSTREAM_VERSION:-}"
  stable_tag_absent
fi

unique="sha-${SHA:0:12}-base-${BASE##*sha256:}"
unique="${unique:0:48}-run-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"

"$here/build-image.sh" publish "$work/metadata.json"
digest=$(jq -r '."containerimage.digest"' "$work/metadata.json")
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || fail "No index digest in build metadata"
ref="$IMAGE@$digest"
echo "Pushed untagged index $ref"

raw "$ref" > "$work/index.json"
[[ "$(digest_of "$ref")" == "$digest" ]] || fail "Registry returned other content for $ref"
jq -e '.mediaType == "application/vnd.oci.image.index.v1+json"' "$work/index.json" > /dev/null || fail "$ref is not an OCI index"
platforms=$(jq -r '[.manifests[] | select(.platform.os != "unknown") | "\(.platform.os)/\(.platform.architecture)"] | sort | join(",")' "$work/index.json")
[[ "$platforms" == linux/amd64,linux/arm64 ]] || fail "Unexpected platforms: $platforms"

for arch in "${archs[@]}"; do
  pd=$(platform_digest "$arch" < "$work/index.json")
  att=$(jq -r --arg d "$pd" '[.manifests[] | select(.annotations["vnd.docker.reference.type"] == "attestation-manifest" and .annotations["vnd.docker.reference.digest"] == $d) | .digest] | if length == 1 then .[0] else "" end' "$work/index.json")
  [[ "$att" =~ ^sha256:[0-9a-f]{64}$ ]] || fail "linux/$arch has no attestation manifest"
  predicates=$(raw "$IMAGE@$att" | jq -r '[.layers[].annotations["in-toto.io/predicate-type"]] | join(" ")')
  [[ "$predicates" == *https://slsa.dev/provenance/* ]] || fail "linux/$arch has no provenance ($predicates)"
  [[ "$predicates" == *https://spdx.dev/Document* ]] || fail "linux/$arch has no SBOM ($predicates)"

  docker buildx imagetools inspect "$IMAGE@$pd" --format '{{json .Image}}' > "$work/remote-$arch.json"
  docker image inspect "gateway-check:$arch" --format '{{json .}}' > "$work/local-$arch.json"
  [[ "$(jq -c '.rootfs.diff_ids' "$work/remote-$arch.json")" == "$(jq -c '.RootFS.Layers' "$work/local-$arch.json")" ]] ||
    fail "linux/$arch layers differ from the tested image"
  [[ "$(jq '.config' "$work/remote-$arch.json" | runtime_config)" == "$(jq '.Config' "$work/local-$arch.json" | runtime_config)" ]] ||
    fail "linux/$arch config differs from the tested image"
  echo "linux/$arch $pd: tested layers and config, attestation $att ($predicates)"
done

tags=("$IMAGE:$unique")
if [[ "$CHANNEL" == stable ]]; then
  stable_tag_absent
  tags+=("$IMAGE:$VERSION")
  for t in $(python3 "$here/stable-tags.py" floating "$VERSION"); do tags+=("$IMAGE:$t"); done
else
  tags+=("$IMAGE:edge")
fi
args=()
for t in "${tags[@]}"; do args+=(-t "$t"); done
# A single index source is copied byte for byte, so every tag gets $digest.
docker buildx imagetools create "${args[@]}" "$ref"
for t in "${tags[@]}"; do
  [[ "$(digest_of "$t")" == "$digest" ]] || fail "$t does not point to $digest"
done

docker buildx imagetools inspect "$ref"
short_tags=()
for t in "${tags[@]}"; do short_tags+=("${t##*:}"); done
printf 'published=true\ndigest=%s\ntags=%s\n' "$digest" "${short_tags[*]}" >> "${GITHUB_OUTPUT:-/dev/null}"
# shellcheck disable=SC2016 # backticks are Markdown
{
  printf '\n### Published\n\n- Index: `%s`\n- Platforms: %s, each with provenance and SBOM\n' "$digest" "$platforms"
  for t in "${tags[@]}"; do printf -- '- Tag: `%s`\n' "${t##*:}"; done
} >> "${GITHUB_STEP_SUMMARY:-/dev/null}"
