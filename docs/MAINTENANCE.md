# Build and maintenance

## Automation
The workflow checks upstream main daily at 04:17 UTC and can also run manually. It resolves the exact upstream commit and current python:3.15-slim multi-platform digest before building. Every run uses the upstream Dockerfile and pinned Python dependencies, runs the upstream Python tests, builds amd64 and arm64, and checks both containers' HTTP health and UI startup without access to a real hub. ARM64 runs through emulation. The workflow records installed Debian and Python packages, checks PyPI for newer published releases and queries APT for available upgrades. Results appear in the run summary and a 30-day report artifact.

The schedule intentionally rebuilds even without a source change, so changes in the base image are picked up. APT candidates and PyPI releases are reported, not silently installed: the upstream Dockerfile has no apt install step, and Python requirements are pinned. Propose upstream dependency updates, regenerate upstream pins, run tests, then build from that updated commit. A newer PyPI release is not necessarily compatible with Python 3.15 or both architectures. GitHub Actions updates are proposed weekly by Dependabot.

## Enable publication
Configure the existing GHCR package's Actions access for this repository if required. Set repository Actions variable PUBLISH_ENABLED=true to allow publication; leave unset for verification-only. Set AUTO_EDGE=true to automatically publish successful scheduled builds when upstream commit or base digest differs from the current edge. Stable releases are always manual.

Run Gateway build and dependency watch via Actions → Run workflow. For stable select stable and a new version (e.g. 0.1.1); optionally select the exact upstream commit already tested on edge. Stable versions should be tested on actual hardware first. The workflow checks for a pre-existing stable tag and fails rather than intentionally replacing it; avoid publishing the same package manually in parallel with automation. latest is updated only on a successful stable publication. Existing evaluation tags are untouched.

### What a publication pushes
After the tests, the workflow rebuilds both platforms in one multi-platform build that reuses the tested builds' cache, adds SLSA provenance (`mode=max`) and an SPDX SBOM, and pushes the resulting index *by digest*, without a tag. It then checks the pushed index: exactly linux/amd64 and linux/arm64, one attestation manifest with provenance and SBOM per platform, and per platform the same filesystem layers, labels and runtime configuration as the tested image. Only then are the tags set, all to that same index digest: the unique build tag plus `edge`, or the version plus `latest`. No per-architecture tags are pushed. A scheduled edge build whose upstream commit and base digest already match `edge` publishes nothing. If a check fails, nothing is tagged and the pushed index stays behind untagged; the cleanup workflow removes it once it is old enough.

Builds published up to and including `0.1.0` were pushed per architecture under temporary `…-amd64` and `…-arm64` tags and carry neither provenance nor SBOM. Those tags point to the platform manifests of their unique-tag index (and so of `0.1.0`, `latest` or `edge`); GHCR cannot remove a tag without deleting the manifest, so they stay. The evaluation tags `0.1.0-test.1` and `0.1.0-test.2` are indexes with provenance; their platform and attestation manifests are the untagged versions in the package list.

### Cleanup of orphaned manifests
GHCR lists every manifest as a package version, so a multi-platform image with attestations is five versions of which only the index is tagged. Deleting "untagged versions" therefore deletes parts of tagged images. The `GHCR manifest cleanup` workflow (`scripts/ghcr-prune.py`) instead deletes only versions that are untagged, older than the minimum age (default 7 days), and not reachable from any tag: it follows every index to its platform and attestation manifests and every manifest to its OCI referrers (any manifest whose `subject` points to it). Every manifest is read from the registry and checked against its digest; any error, or more orphans than the limit (default 25), stops the run before anything is deleted. Before deleting it recomputes the plan from a fresh listing, and afterwards checks that every referenced version still exists. Tagged versions, including old unique build tags, are never deleted.

It runs weekly as a dry run and writes its plan, with the reason each version is kept, to the run summary and a report artifact. To delete, either run it manually with *Delete the orphans found* checked, or set the repository variable `GHCR_CLEANUP=true` for the weekly run. Deletion needs the repository to have the **Admin** role under the package's *Manage Actions access*; otherwise store a token with `read:packages` and `delete:packages` as secret `GHCR_CLEANUP_TOKEN`. Deleted versions can be restored from the package settings for 30 days.

OCI labels record source URL, revision, image version and base image digest. Unique build tags contain source/base abbreviations and run IDs; inspect the labels for full values. GHCR access and visibility must be verified after the first publication. The workflow uses the repository token, not a personal token. If the existing package denies access, grant this repository access in package settings rather than creating an unrelated package.

## Limitations
No automatic upstream PR creation or APT/PyPI pin modification is performed. The watcher reports package candidates daily, and the actual stable builds remain pinned. APT security fixes require a refreshed base or a reviewed upstream Dockerfile change; they are not guaranteed to arrive immediately. The two architecture smoke tests do not replace the full browser suite or native ARM tests. Review upstream's license and provenance notices; preserve all included notices.

## Optional upstream README proposal
In the existing “The apps” list, propose one compact line rather than recreating the section deliberately removed earlier:

- **Web Gateway (optional)** — a Docker-hosted browser remote for phones, tablets and computers, sharing one HBus connection to the hub. [Gateway guide](web-gateway/README.md) · [Community container deployment](https://github.com/DonPablo1010/melodious-web-gateway) (original gateway contributor: [@DonPablo1010](https://github.com/DonPablo1010)).

Only submit after the deployment URL exists and the image has been tested. No change to application code.
