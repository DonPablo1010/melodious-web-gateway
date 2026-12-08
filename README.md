# Melodious Web Gateway — container distribution

A community-maintained deployment companion for [Melodious](https://github.com/schlambos/harmony-hub-control). The optional browser gateway was originally contributed by [DonPablo1010](https://github.com/DonPablo1010) in [PR #320](https://github.com/schlambos/harmony-hub-control/pull/320), with subsequent contributions from upstream maintainers and contributors.

The source of truth is upstream, not this repository. This repository contains deployment instructions, Compose examples and image build automation; it does not maintain a parallel application codebase.

## What it does

Run the original Melodious browser remote on a separate Docker host. Multiple browsers share one HBus connection and cached configuration instead of opening independent hub connections. Supports modern browser access on phones, tablets and computers; no native app is required. The gateway is optional and does not replace hub setup or native apps. Device pairing and other unsupported setup operations still use the hub's own UI.

## Quick start

Requires an already configured Melodious Harmony Hub and Docker with Compose v2. The Docker host must reach TCP ports 8080 and 8088 on the hub. The gateway listens on 8090.

1. Clone this deployment repository after it is published.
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

The example initially references the existing evaluation tag `0.1.0-test.2`. New tags are available only after successful publication. Target platforms: linux/amd64 and linux/arm64. Emulated tests are not equivalent to native ARM hardware validation.

| Tag | Policy |
|---|---|
| `0.1.0-test.2` | Existing evaluation image; unchanged |
| `1.0.0`, later versions | Explicitly approved stable distribution release; never deliberately overwritten |
| `latest` | Latest manually released stable version |
| `edge` | Most recent tested upstream/base combination published by the workflow |
| `sha-…-base-…-run-…` | Unique traceable build identifier |

Distribution versions describe container releases, not the Melodious firmware version. See [Maintenance](docs/MAINTENANCE.md).

## Credits and licensing

The original Web Gateway was contributed by [DonPablo1010](https://github.com/DonPablo1010) to the [Melodious project](https://github.com/schlambos/harmony-hub-control).

This repository provides an independently maintained Docker distribution of the Melodious Web Gateway, including automated builds, versioned container images and deployment documentation.

Thanks to schlambos and all upstream contributors for their work on Melodious.

The original license and attribution notices are retained. See the upstream [LICENSE](https://github.com/schlambos/harmony-hub-control/blob/main/LICENSE) and [PROVENANCE.md](https://github.com/schlambos/harmony-hub-control/blob/main/web-gateway/PROVENANCE.md).
