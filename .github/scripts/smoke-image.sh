#!/usr/bin/env bash
# Runs a built image and fails unless it works: both entry points start, it does not run as root,
# and the server answers over HTTP. The gate runs this on every pull request, and the Container
# image workflow runs it again before it publishes.
#
# Usage: smoke-image.sh <image>
set -euo pipefail

image="$1"

docker run --rm --entrypoint grocy-mcp "$image" --help > /dev/null
docker run --rm --entrypoint grocy "$image" --help > /dev/null
test "$(docker run --rm --entrypoint id "$image" -u)" != "0"

docker run -d --name smoke -p 8000:8000 "$image"
status=000
for _ in $(seq 1 20); do
  status="$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8000/mcp || true)"
  [ "$status" != "000" ] && break
  sleep 1
done
docker logs smoke
docker rm -f smoke > /dev/null
echo "GET /mcp answered HTTP $status"
# A bare GET is not a valid MCP request, but any HTTP answer means the server is up.
[ "$status" != "000" ]
