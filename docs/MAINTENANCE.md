# Build and maintenance

## Automation
The workflow checks upstream main daily at 04:17 UTC and can also run manually. It resolves the exact upstream commit and current python:3.15-slim multi-platform digest before building. Every run uses the upstream Dockerfile and pinned Python dependencies, runs the upstream Python tests, builds amd64 and arm64, and checks both containers' HTTP health and UI startup without access to a real hub. ARM64 runs through emulation. The workflow records installed Debian and Python packages, checks PyPI for newer published releases and queries APT for available upgrades. Results appear in the run summary and a 30-day report artifact.

The schedule intentionally rebuilds even without a source change, so changes in the base image are picked up. APT candidates and PyPI releases are reported, not silently installed: the upstream Dockerfile has no apt install step, and Python requirements are pinned. Propose upstream dependency updates, regenerate upstream pins, run tests, then build from that updated commit. A newer PyPI release is not necessarily compatible with Python 3.15 or both architectures. GitHub Actions updates are proposed weekly by Dependabot.

## Enable publication
Configure the existing GHCR package's Actions access for this repository if required. Set repository Actions variable PUBLISH_ENABLED=true to allow publication; leave unset for verification-only. Set AUTO_EDGE=true to automatically publish successful scheduled builds when upstream commit or base digest differs from the current edge. Stable releases are always manual.

Run Gateway build and dependency watch via Actions → Run workflow. For stable select stable and a new version (e.g. 0.1.1); optionally select the exact upstream commit already tested on edge. Stable versions should be tested on actual hardware first. The workflow checks for a pre-existing stable tag and fails rather than intentionally replacing it; avoid publishing the same package manually in parallel with automation. latest is updated only on a successful stable publication. Existing evaluation tags are untouched.

OCI labels record source URL, revision, image version and base image digest. Unique build tags contain source/base abbreviations and run IDs; inspect the labels for full values. GHCR access and visibility must be verified after the first publication. The workflow uses the repository token, not a personal token. If the existing package denies access, grant this repository access in package settings rather than creating an unrelated package.

## Limitations
No automatic upstream PR creation or APT/PyPI pin modification is performed. The watcher reports package candidates daily, and the actual stable builds remain pinned. APT security fixes require a refreshed base or a reviewed upstream Dockerfile change; they are not guaranteed to arrive immediately. The two architecture smoke tests do not replace the full browser suite or native ARM tests. Review upstream's license and provenance notices; preserve all included notices.

## Optional upstream README proposal
In the existing “The apps” list, propose one compact line rather than recreating the section deliberately removed earlier:

- **Web Gateway (optional)** — a Docker-hosted browser remote for phones, tablets and computers, sharing one HBus connection to the hub. [Gateway guide](web-gateway/README.md) · [Community container deployment](https://github.com/DonPablo1010/melodious-web-gateway) (original gateway contributor: [@DonPablo1010](https://github.com/DonPablo1010)).

Only submit after the deployment URL exists and the image has been tested. No change to application code.
