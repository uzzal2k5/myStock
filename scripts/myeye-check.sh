#!/usr/bin/env bash
# Validates the myEye configuration with the official tools (in containers, no local install):
# promtool (rules, rule unit tests, config), amtool (Alertmanager, with and without fallback),
# loki -verify-config, alloy fmt (log pipeline syntax). Engine: podman if installed, else docker.
set -euo pipefail
cd "$(dirname "$0")/.."
engine="${CONTAINER_ENGINE:-$(command -v podman >/dev/null 2>&1 && echo podman || echo docker)}"
M="$PWD/infrastructure/myeye"
run() { "$engine" run --rm --network none "$@"; }

run --entrypoint sh -v "$M/prometheus:/etc/prometheus:ro,z" docker.io/prom/prometheus:v3.17.0 -c \
  'promtool check rules /etc/prometheus/rules/*.yml && promtool check config --syntax-only /etc/prometheus/prometheus.yml && cd /etc/prometheus/tests && promtool test rules *.test.yml'
run --entrypoint sh -v "$M/alertmanager:/etc/alertmanager:ro,z" docker.io/prom/alertmanager:v0.35.1 -c \
  'mkdir -p /tmp/s && echo t > /tmp/s/webhook-token && echo https://example.invalid > /tmp/s/fallback-url &&
   sed "s#/alertmanager/secrets#/tmp/s#" /etc/alertmanager/alertmanager.yml > /tmp/full.yml && amtool check-config /tmp/full.yml &&
   grep -v "# fallback" /tmp/full.yml > /tmp/min.yml && amtool check-config /tmp/min.yml'
run -v "$M/loki:/etc/loki:ro,z" docker.io/grafana/loki:3.7.11 -config.file=/etc/loki/loki.yml -verify-config
run -v "$M/alloy:/etc/alloy:ro,z" docker.io/grafana/alloy:v1.23.0 fmt /etc/alloy/config.alloy >/dev/null

# Kubernetes: the Alertmanager config and Alloy pipeline embedded in the Helm values.
k8s="$(mktemp -d)" && chmod 755 "$k8s"
trap 'rm -rf "$k8s"' EXIT
python3 - "$M/kubernetes/helm" "$k8s" <<'PY'
import sys, yaml
src, out = sys.argv[1], sys.argv[2]
am = yaml.safe_load(open(f"{src}/kube-prometheus-stack.values.yaml"))["alertmanager"]["config"]
for receiver in am["receivers"]:
    for hook in receiver.get("webhook_configs", []):
        hook["http_config"]["authorization"]["credentials_file"] = "/tmp/s/webhook-token"
yaml.safe_dump(am, open(f"{out}/alertmanager.yml", "w"))
alloy = yaml.safe_load(open(f"{src}/alloy.values.yaml"))["alloy"]["configMap"]["content"]
open(f"{out}/config.alloy", "w").write(alloy)
PY
chmod 644 "$k8s"/*
run --entrypoint sh -v "$k8s:/k8s:ro,z" docker.io/prom/alertmanager:v0.35.1 -c \
  'mkdir -p /tmp/s && echo t > /tmp/s/webhook-token && amtool check-config /k8s/alertmanager.yml'
run -v "$k8s:/k8s:ro,z" docker.io/grafana/alloy:v1.23.0 fmt /k8s/config.alloy >/dev/null
echo "myeye-check: OK"
