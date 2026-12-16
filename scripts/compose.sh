#!/usr/bin/env bash
# Runs "compose" with whichever container engine is available.
#   CONTAINER_ENGINE=podman|docker  force one (default: podman if installed, else docker)
# Podman: uses podman-compose if installed, otherwise the built-in `podman compose`.
set -euo pipefail
cd "$(dirname "$0")/.."

engine="${CONTAINER_ENGINE:-}"
if [ -z "$engine" ]; then
  if command -v podman >/dev/null 2>&1; then engine=podman; else engine=docker; fi
fi

case "$engine" in
  podman)
    if command -v podman-compose >/dev/null 2>&1; then
      exec podman-compose "$@"
    fi
    exec podman compose "$@"
    ;;
  docker)
    exec docker compose "$@"
    ;;
  *)
    echo "Unsupported CONTAINER_ENGINE: $engine (use podman or docker)" >&2
    exit 1
    ;;
esac
