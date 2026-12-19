#!/usr/bin/env bash
# Fills the myEye entries of .env (only empty ones): random secrets, the container engine socket and
# the in-container user that can use it. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env

rand() { python3 -c "import secrets; print(secrets.token_urlsafe(32))"; }
fernet() { python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"; }
# Portable in-place edit (GNU and BSD sed differ on -i).
edit_env() { python3 - "$@" <<'PY'
import re, sys
key, value, only_if = sys.argv[1], sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else None)
text = open(".env").read()
pattern = re.compile(rf"^{re.escape(key)}=(.*)$", re.M)
m = pattern.search(text)
if m is None:
    text += ("" if text.endswith("\n") else "\n") + f"{key}={value}\n"
elif (only_if is None and m.group(1) == "") or (only_if is not None and m.group(1) == only_if):
    text = text[:m.start()] + f"{key}={value}" + text[m.end():]
open(".env", "w").write(text)
PY
}
set_if_empty() { edit_env "$1" "$2"; }

for k in MYEYE_DB_PASSWORD MYEYE_SECRET_KEY MYEYE_WEBHOOK_TOKEN MYEYE_PG_MONITOR_PASSWORD GRAFANA_ADMIN_PASSWORD MYEYE_PGWEB_PASSWORD; do
  set_if_empty "$k" "$(rand)"
done
set_if_empty MYEYE_ENCRYPTION_KEY "$(fernet)"
set_if_empty MYEYE_ADMIN_USERNAME admin
set_if_empty MYEYE_PGWEB_USER admin
set_if_empty MYEYE_ADMIN_PASSWORD "$(python3 -c "import secrets; print('Ey-' + secrets.token_urlsafe(18) + '9!')")"

engine="${CONTAINER_ENGINE:-}"
if [ -z "$engine" ]; then
  if command -v podman >/dev/null 2>&1; then engine=podman; else engine=docker; fi
fi
if [ "$engine" = "podman" ]; then
  socket="$(podman info --format '{{.Host.RemoteSocket.Path}}' 2>/dev/null || true)"
  socket="${socket#unix://}"
  rootless="$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null || echo true)"
  set_if_empty MYEYE_HOST_SOCKET "${socket:-/run/podman/podman.sock}"
  set_if_empty MYEYE_CONTAINER_USER "$([ "$rootless" = "true" ] && echo 0 || echo 10001)"
  set_if_empty MYEYE_SELF_CONTAINER_PREFIX myeye_
  if [ -n "$socket" ] && [ ! -S "$socket" ]; then
    echo "Podman API socket $socket is not running. Start it with:"
    echo "  systemctl --user enable --now podman.socket   (rootless)  or  sudo systemctl enable --now podman.socket"
  fi
else
  set_if_empty MYEYE_HOST_SOCKET /var/run/docker.sock
  set_if_empty MYEYE_CONTAINER_USER 0
  # Docker Compose names containers mystock-<service>-1.
  edit_env MYEYE_CONTAINER_PREFIX mystock- mystock_
  edit_env MYEYE_CONTAINER_SUFFIX -1 _1
  edit_env MYEYE_SELF_CONTAINER_PREFIX myeye- myeye_
  # cAdvisor reads container metadata from containerd; some Docker installs run their own.
  if [ ! -S /run/containerd/containerd.sock ] && [ -S /var/run/docker/containerd/containerd.sock ]; then
    set_if_empty MYEYE_CONTAINERD_SOCKET /var/run/docker/containerd/containerd.sock
  fi
fi
echo "myEye settings written to .env (admin user: $(grep -E '^MYEYE_ADMIN_USERNAME=' .env | cut -d= -f2))"
