# Melodious Web Gateway — container distribution

[![Build](https://github.com/DonPablo1010/melodious-web-gateway/actions/workflows/build.yml/badge.svg)](https://github.com/DonPablo1010/melodious-web-gateway/actions/workflows/build.yml)
[![Release](https://img.shields.io/github/v/release/DonPablo1010/melodious-web-gateway)](https://github.com/DonPablo1010/melodious-web-gateway/releases/latest)
[![Docker](https://img.shields.io/badge/GHCR-Container-blue?logo=docker)](https://github.com/DonPablo1010/melodious-web-gateway/pkgs/container/melodious-web-gateway)
![AMD64](https://img.shields.io/badge/arch-amd64-blue)
![ARM64](https://img.shields.io/badge/arch-arm64-blue)


A community-maintained deployment companion for [Melodious](https://github.com/schlambos/harmony-hub-control). The optional browser gateway was originally contributed by [DonPablo1010](https://github.com/DonPablo1010) in [PR #320](https://github.com/schlambos/harmony-hub-control/pull/320), with subsequent contributions from upstream maintainers and contributors.

The source of truth is upstream, not this repository. This repository contains deployment instructions, Compose examples and image build automation; it does not maintain a parallel application codebase.

## What it does

Run the original Melodious browser remote on a separate Docker host. Multiple browsers share one HBus connection and cached configuration instead of opening independent hub connections. Supports modern browser access on phones, tablets and computers; no native app is required. The gateway is optional and does not replace hub setup or native apps. Device pairing and other unsupported setup operations still use the hub's own UI.

## Quick start

Requires an already configured Melodious Harmony Hub and Docker with Compose v2. The Docker host must reach TCP ports 8080 and 8088 on the hub. The gateway listens on 8090.

1. Clone this deployment repository:

   ```bash
   git clone https://github.com/DonPablo1010/melodious-web-gateway.git
   cd melodious-web-gateway
   ```
2. Copy `.env.example` to `.env` and enter your actual hub IP:
   ```sh
   cp .env.example .env
   ```
3. For a reverse proxy on the Docker host, keep `BIND_ADDRESS=127.0.0.1` and set `PUBLIC_ORIGIN` to your actual HTTPS origin. For a trusted LAN-only setup, set `BIND_ADDRESS` to your Docker host LAN IP and clear `PUBLIC_ORIGIN`.
4. Start:
   ```sh
   docker compose pull
   docker compose up -d
   docker compose ps
   ```
5. For loopback access on the host:
   ```sh
   curl -fsS http://127.0.0.1:8090/healthz
   curl -fsS http://127.0.0.1:8090/readyz
   ```
   Replace the IP if binding to the LAN address. Open the HTTPS proxy URL or the LAN IP and port in your browser.

The gateway has no built-in login. Never expose port 8090 directly to the public internet. Origin validation is not authentication.

See [Deployment guide](docs/DEPLOYMENT.md) for reverse proxy setup, iPhone Home Screen, NAS, updating, rollback and troubleshooting.

## Images

[Container package](https://github.com/users/DonPablo1010/packages/container/package/melodious-web-gateway)

Stable images carry the version of the upstream Melodious release they are built from: upstream `v2.6.0` becomes `2.6.0`. Use the image whose version matches the Melodious version on your hub. When the same upstream release is rebuilt, for example on a newer base image with security fixes, `2.6.0` moves to the rebuilt image; the upstream code is unchanged. The deployment example uses `latest`, the newest stable release, which moves to each new Melodious release: if your hub stays on an older Melodious version, set `GATEWAY_IMAGE` to the matching version instead (for Melodious 2.5: `0.1.0`). For reproducible deployments, pin a digest; the GitHub release of each version lists it. Target platforms: linux/amd64 and linux/arm64. Emulated tests are not equivalent to native ARM hardware validation.

| Tag | Policy |
|---|---|
| `2.6.0`, … | Stable release built from upstream release tag `v2.6.0`; moves only to a rebuild of the same upstream release |
| `2.6` | Newest stable release of upstream 2.6.x |
| `latest` | Newest stable release |
| `edge` | Most recent tested build of upstream `main`, i.e. the next Melodious release in development; may need a hub running that pre-release |
| `0.1.0`, `0.1.0-test.1`, `0.1.0-test.2` | Earlier releases built from upstream `main` between Melodious 2.5 and 2.6 (the gateway is not part of any 2.5.x release); `0.1.0` was tested with a hub running Melodious 2.5; unchanged |
| `sha-…-base-…-run-…` | Unique traceable build identifier; never moved, also for earlier builds of a rebuilt release |

Every tag points to one multi-platform OCI index. It lists the linux/amd64 and linux/arm64 images and, for each, an attestation manifest with SLSA provenance and an SPDX SBOM. Images published before this was added (`0.1.0`, `latest` at `0.1.0`, and earlier edge builds) have no attestations; `0.1.0-test.1` and `0.1.0-test.2` carry minimal provenance only. GHCR shows those platform and attestation manifests as separate *untagged* versions: they belong to the tagged image and must not be deleted individually. Inspect them with `docker buildx imagetools inspect ghcr.io/donpablo1010/melodious-web-gateway:<tag>` (add `--format '{{json .Provenance}}'` or `'{{json .SBOM}}'`).

Distribution versions describe container releases, not the Melodious firmware version. See [Maintenance](docs/MAINTENANCE.md).

## Credits and licensing

The original Web Gateway was contributed by [DonPablo1010](https://github.com/DonPablo1010) to the [Melodious project](https://github.com/schlambos/harmony-hub-control).

This repository provides an independently maintained Docker distribution of the Melodious Web Gateway, including automated builds, versioned container images and deployment documentation.

Thanks to schlambos and all upstream contributors for their work on Melodious.

The original license and attribution notices are retained. See the upstream [LICENSE](https://github.com/schlambos/harmony-hub-control/blob/main/LICENSE) and [PROVENANCE.md](https://github.com/schlambos/harmony-hub-control/blob/main/web-gateway/PROVENANCE.md).
