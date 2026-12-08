#!/usr/bin/env bash
set -euo pipefail
image=$1
platform=$2
id=$(docker run -d --platform "$platform" --network none -e HUB_HOST=127.0.0.1 "$image")
trap 'docker logs "$id"; docker rm -f "$id" >/dev/null' EXIT
for i in {1..40}; do
  if docker exec "$id" python -c 'import urllib.request as u; assert u.urlopen("http://127.0.0.1:8090/healthz",timeout=2).status == 200; assert u.urlopen("http://127.0.0.1:8090/",timeout=2).status == 200'; then exit 0; fi
  sleep 2
done
exit 1
