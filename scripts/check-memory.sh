#!/usr/bin/env bash
# Warns when the container engine has too little memory for the stack. On macOS/Windows Podman
# runs containers in a VM ("podman machine") that defaults to 2 GiB; the kernel then kills the
# biggest container (usually Elasticsearch, "exited with code 137").
#   MIN_ENGINE_MEMORY_MB  myStock alone (default 6144); add ~2048 when myEye runs too.
#   STRICT_MEMORY_CHECK=1 fail instead of warn.
set -uo pipefail
cd "$(dirname "$0")/.."

need_mb="${MIN_ENGINE_MEMORY_MB:-6144}"
engine="${CONTAINER_ENGINE:-}"
if [ -z "$engine" ]; then
  if command -v podman >/dev/null 2>&1; then engine=podman; else engine=docker; fi
fi

case "$engine" in
  podman) bytes="$(podman info --format '{{.Host.MemTotal}}' 2>/dev/null)" ;;
  docker) bytes="$(docker info --format '{{.MemTotal}}' 2>/dev/null)" ;;
  *) bytes="" ;;
esac
case "$bytes" in ''|*[!0-9]*) echo "check-memory: could not read $engine memory, skipping"; exit 0 ;; esac

have_mb=$((bytes / 1024 / 1024))
if [ "$have_mb" -ge "$need_mb" ]; then
  echo "check-memory: $engine has ${have_mb} MiB (need ${need_mb} MiB) - ok"
  exit 0
fi

echo "WARNING: $engine has only ${have_mb} MiB of memory; the stack needs about ${need_mb} MiB." >&2
echo "         Elasticsearch or another container may be killed (exit code 137)." >&2
if [ "$engine" = podman ] && podman machine list --format '{{.Name}}' 2>/dev/null | grep -q .; then
  echo "         Give the Podman VM more memory (value in MiB), then start again:" >&2
  echo "           podman machine stop && podman machine set --memory 8192 && podman machine start" >&2
elif [ "$engine" = docker ]; then
  echo "         Raise the memory limit in Docker Desktop: Settings > Resources > Memory." >&2
else
  echo "         Free memory on this host or lower ES_HEAP / ES_MEM_LIMIT in .env." >&2
fi
[ "${STRICT_MEMORY_CHECK:-0}" = 1 ] && exit 1
exit 0
