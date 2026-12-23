#!/usr/bin/env bash
# Runs a built image and fails unless it works: both entry points start, it does not run as root,
# the server starts with its default command (`--auth passthrough`, which needs only GROCY_URL) on
# a read-only filesystem and without any capability, answers its health check, and refuses an MCP
# request without a Grocy API key. The gate runs this on every pull request, and the Container
# image workflow runs it again before it publishes.
#
# Usage: smoke-image.sh <image>
set -euo pipefail

image="$1"

docker run --rm --entrypoint grocy-mcp "$image" --help > /dev/null
docker run --rm --entrypoint grocy "$image" --help > /dev/null
test "$(docker run --rm --entrypoint id "$image" -u)" != "0"

docker run -d --name smoke --read-only --cap-drop ALL -p 8000:8000 \
  -e GROCY_URL=http://grocy.invalid "$image"
health=000
for _ in $(seq 1 20); do
  health="$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8000/healthz || true)"
  [ "$health" = "200" ] && break
  sleep 1
done
unauthenticated="$(curl -s -o /dev/null -w '%{http_code}' -X POST http://localhost:8000/mcp \
  -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' || true)"
docker logs smoke
docker rm -f smoke > /dev/null
echo "GET /healthz answered HTTP $health; POST /mcp without a key answered HTTP $unauthenticated"
[ "$health" = "200" ] && [ "$unauthenticated" = "401" ]
