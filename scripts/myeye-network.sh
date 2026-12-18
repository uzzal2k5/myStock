#!/usr/bin/env bash
# Makes sure myStock's network "mystock" exists, so myEye can start on its own (before myStock, or
# while myStock is down) and attach its probes to it. Never modifies or removes an existing network.
set -euo pipefail
engine="${CONTAINER_ENGINE:-}"
if [ -z "$engine" ]; then
  if command -v podman >/dev/null 2>&1; then engine=podman; else engine=docker; fi
fi
if ! "$engine" network inspect mystock >/dev/null 2>&1; then
  "$engine" network create mystock >/dev/null
  echo "created network mystock (myStock will join it when it starts)"
fi
