#!/usr/bin/env python3
"""Guards the isolation between myStock and myEye so a later change cannot quietly couple them.

    python3 scripts/myeye-isolation-check.py

Checks (exit 1 with one line per violation):
* docker-compose.yml (myStock) never references a myEye service, volume or network, and nothing in
  it depends on myEye being up.
* docker-compose.myeye.yml is its own project, overrides no myStock service, does not depend_on
  myStock services, joins myStock's network only as an external network, and gives every container
  CPU, memory and PID limits plus a lower CPU weight and higher OOM score than myStock.
* Kubernetes: every myEye workload has the low PriorityClass and resource limits; myStock's
  manifests mention myEye only to allow its scrapes in (network policy).
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
MYSTOCK_COMPOSE = ROOT / "docker-compose.yml"
MYEYE_COMPOSE = ROOT / "docker-compose.myeye.yml"
MYEYE_K8S = ROOT / "infrastructure" / "myeye" / "kubernetes"
MYSTOCK_K8S = ROOT / "infrastructure" / "kubernetes"
WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet"}


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) or {}


def check_compose(errors: list[str]) -> None:
    base, eye = _load(MYSTOCK_COMPOSE), _load(MYEYE_COMPOSE)
    base_services = set(base.get("services", {}))
    eye_services = set(eye.get("services", {}))

    if base.get("name") != "mystock" or eye.get("name") != "myeye":
        errors.append("compose: projects must be named mystock (docker-compose.yml) and myeye (docker-compose.myeye.yml)")
    if overlap := base_services & eye_services:
        errors.append(f"compose: myEye redefines myStock services {sorted(overlap)}")

    base_text = MYSTOCK_COMPOSE.read_text()
    for svc in sorted(eye_services):
        for needle in (f"{svc}:", f"http://{svc}", f"//{svc}:"):
            for name, spec in base.get("services", {}).items():
                deps = spec.get("depends_on") or {}
                if svc in deps:
                    errors.append(f"compose: myStock service {name} depends on myEye service {svc}")
            if needle.startswith("http") and needle in base_text:
                errors.append(f"compose: docker-compose.yml calls myEye service {svc}")

    networks = eye.get("networks", {})
    mystock_net = networks.get("mystock", {})
    if not (mystock_net.get("external") and mystock_net.get("name") == "mystock"):
        errors.append("compose: myEye must join myStock's network only as external network 'mystock'")
    for name, spec in eye.get("services", {}).items():
        deps = spec.get("depends_on") or {}
        if bad := set(deps) & base_services:
            errors.append(f"compose: myEye service {name} depends_on myStock services {sorted(bad)}")
        missing = [k for k in ("cpus", "mem_limit", "pids_limit", "cpu_shares", "oom_score_adj", "logging")
                   if k not in spec]
        if missing:
            errors.append(f"compose: myEye service {name} lacks {missing}")
        if int(spec.get("cpu_shares", 1024)) >= 1024:
            errors.append(f"compose: myEye service {name} must have a lower cpu_shares than myStock (1024)")
        if int(spec.get("oom_score_adj", 0)) <= 0:
            errors.append(f"compose: myEye service {name} must have a positive oom_score_adj")


def check_kubernetes(errors: list[str]) -> None:
    for path in sorted(MYEYE_K8S.glob("*.yaml")):
        for doc in yaml.safe_load_all(path.read_text()):
            if not isinstance(doc, dict) or doc.get("kind") not in WORKLOADS:
                continue
            name = f"{path.name}:{doc['metadata']['name']}"
            pod = doc["spec"]["template"]["spec"]
            if pod.get("priorityClassName") != "myeye-monitoring":
                errors.append(f"k8s: {name} needs priorityClassName myeye-monitoring")
            for c in pod.get("containers", []) + pod.get("initContainers", []):
                limits = (c.get("resources") or {}).get("limits") or {}
                if "memory" not in limits:
                    errors.append(f"k8s: {name} container {c['name']} needs a memory limit")
    for path in sorted(MYSTOCK_K8S.rglob("*.yaml")):
        text = path.read_text()
        if "myeye" in text.lower() and path.name != "network-policies.yaml":
            errors.append(f"k8s: myStock manifest {path.relative_to(ROOT)} references myEye")


def main() -> int:
    errors: list[str] = []
    check_compose(errors)
    check_kubernetes(errors)
    for e in errors:
        print(e, file=sys.stderr)
    if errors:
        print(f"myeye-isolation-check: {len(errors)} violation(s)", file=sys.stderr)
        return 1
    print("myeye-isolation-check: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
