# Deployment guide

## Prerequisites
- A working Harmony Hub running Melodious, configured using the upstream setup guide.
- Docker Engine/Compose v2 or a compatible NAS container manager.
- A trusted LAN and a fixed hub IP (e.g. DHCP reservation).
- Docker host connectivity to hub TCP 8080 (HTTP API) and 8088 (HBus).

## Compose on Linux, NAS or Raspberry Pi
Copy the repository's compose.yaml and .env.example into a dedicated directory; rename the latter .env. Set HUB_HOST to the hub's IP (no scheme or port). Use a compatible amd64/arm64 host. Use BIND_ADDRESS=127.0.0.1 for a host-local proxy; use the actual host LAN IP only on a trusted LAN. For direct LAN access leave PUBLIC_ORIGIN empty; add your DNS hostname to ALLOWED_HOSTS if using one.

Run:
```sh
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose logs --tail=100 web-gateway
```

On Synology/QNAP use the platform's Compose/project import if supported, or create a container with the same image, environment variables and port mapping. In Portainer import compose.yaml as a Stack and set the environment variables using its Stack environment editor. UI names vary by version. On Unraid use equivalent container settings or a Compose plugin. Avoid host networking unless necessary; the gateway needs outbound access to the hub, not privileged mode.

## HTTPS reverse proxy
Example Caddy configuration, assuming Caddy runs on the Docker host and a certificate can be obtained for the DNS name:
```caddy
remote.example.test {
    reverse_proxy 127.0.0.1:8090
}
```
Use your real hostname and certificate strategy; for private DNS use a trusted internal certificate or a suitable DNS challenge. Set PUBLIC_ORIGIN to the exact HTTPS origin. If Caddy is itself a container, attach both services to a private Docker network and proxy to web-gateway:8090 instead. Proxy the entire root, preserve Host and support WebSocket upgrades. Subpath hosting is unsupported. Restrict access by network/VPN or suitable proxy authentication; HTTPS alone is not authentication. Do not configure public port forwarding.

## iPhone and iPad
Open the gateway URL in Safari and use Share → Add to Home Screen (wording varies by iOS). No native app installation is required. Test activity switching, short taps, holds and two devices in parallel. Android and desktop browsers can open the same URL; browser shortcut support varies.

## Configuration
HUB_ID is normally discovered; custom hub HTTP/HBus ports and hub authentication are documented upstream. For HTTP password authentication prefer HUB_HTTP_PASSWORD_FILE with a mounted local secret. Never commit passwords or .env. Keep default admission and hold settings unless there is a measured reason to tune them.

## Update and rollback
Record your current GATEWAY_IMAGE and digest before updating. Change the image tag in .env to a published version, then:
```sh
docker compose pull
docker compose up -d
docker compose ps
```
Check /healthz, /readyz and the remote from a real browser. To roll back, restore the previously recorded version/digest and repeat the commands. Pinning a version or digest avoids unexpected updates. No automatic updates are installed on your Docker host by the build workflow.

## Troubleshooting
| Symptom | Check |
|---|---|
| /healthz fails | Container logs, port conflict, restart status |
| /readyz returns 503 | Hub IP, network reachability, ports 8080/8088, auth |
| Browser cannot connect | Host binding, firewall, proxy Host and PUBLIC_ORIGIN |
| WebSocket disconnected | Proxy upgrade support, browser network and gateway logs |
| Pairing/setup unavailable | Use the hub's own UI; gateway intentionally disables some setup functions |
| UI returns 503 | Asset compatibility or staging failure; roll back and report image tag and upstream SHA |

When reporting issues include image tag/digest, architecture, Melodious version, browser/version and sanitized logs. Never include credentials, private URLs or hub identifiers.

Technical reference: [upstream gateway guide](https://github.com/schlambos/harmony-hub-control/blob/main/web-gateway/README.md).
