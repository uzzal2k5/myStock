"""Component registry: every myStock component myEye watches, loaded from components.yaml.

Secrets never live in the file: strings may reference environment variables as ``${NAME}``
(for example a probe DSN), which are expanded when the registry is loaded.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

KINDS = {"api", "frontend", "worker", "database", "cache", "search", "mail", "monitoring", "infrastructure"}
PROBE_TYPES = {"http", "tcp", "postgres", "redis", "elasticsearch", "prometheus", "none"}
ACTIONS = {"restart", "redeploy", "scale"}
RESOURCE_METRICS = ("cpu_cores", "memory_bytes", "network_rx_bytes", "network_tx_bytes", "restarts")
_ENV_REF = re.compile(r"\$\{([A-Z0-9_]+)\}")
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class RegistryError(ValueError):
    pass


def expand_env(value: Any, env: dict[str, str] | None = None) -> Any:
    env = os.environ if env is None else env
    if isinstance(value, str):
        return _ENV_REF.sub(lambda m: env.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: expand_env(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env(v, env) for v in value]
    return value


@dataclass(frozen=True)
class Probe:
    type: str
    target: str = ""          # URL, host:port, DSN or PromQL depending on type
    expect_status: tuple[int, int] = (200, 399)
    latency_warn_ms: float | None = None
    timeout_seconds: float | None = None


@dataclass(frozen=True)
class Runtime:
    container: str | None = None      # Podman / Docker container name
    namespace: str | None = None      # Kubernetes namespace
    deployment: str | None = None     # Kubernetes Deployment (or StatefulSet with kind)
    workload_kind: str = "Deployment"


@dataclass(frozen=True)
class Component:
    name: str
    display_name: str
    kind: str
    group: str
    probe: Probe
    critical: bool = False
    sla_target: float = 99.9
    depends_on: tuple[str, ...] = ()
    runtime: Runtime = field(default_factory=Runtime)
    metrics_target: str | None = None
    actions: tuple[str, ...] = ()
    scale_min: int = 1
    scale_max: int = 1
    description: str = ""
    aliases: tuple[str, ...] = ()  # other names alerts and logs use for it (e.g. compose service "citus")

    def public(self) -> dict[str, Any]:
        """Registry entry as shown to signed-in users (probe targets may hold credentials: omitted)."""
        return {
            "name": self.name, "display_name": self.display_name, "kind": self.kind, "group": self.group,
            "critical": self.critical, "sla_target": self.sla_target, "depends_on": list(self.depends_on),
            "probe_type": self.probe.type, "actions": list(self.actions), "description": self.description,
            "scale": {"min": self.scale_min, "max": self.scale_max} if "scale" in self.actions else None,
            "runtime": {k: v for k, v in vars(self.runtime).items() if v and k != "workload_kind"},
        }


@dataclass(frozen=True)
class Registry:
    components: tuple[Component, ...]
    resource_queries: dict[str, str]
    match_label: str = "name"  # series label the resource queries are grouped by (container / pod name)

    def get(self, name: str) -> Component | None:
        return next((c for c in self.components if c.name == name), None)

    def resolve(self, name: str | None) -> str | None:
        """Maps a name from an alert or log label to the component it belongs to (unknown: unchanged)."""
        if not name:
            return name
        match = next((c for c in self.components if c.name == name or name in c.aliases), None)
        return match.name if match else name

    def names(self) -> list[str]:
        return [c.name for c in self.components]

    def dependents_of(self, name: str) -> list[str]:
        return [c.name for c in self.components if name in c.depends_on]


def _probe(raw: dict[str, Any] | None, name: str) -> Probe:
    raw = raw or {"type": "none"}
    ptype = raw.get("type", "none")
    if ptype not in PROBE_TYPES:
        raise RegistryError(f"{name}: unknown probe type {ptype!r}")
    target = raw.get("url") or raw.get("dsn") or raw.get("address") or raw.get("query") or ""
    if ptype != "none" and not any(k in raw for k in ("url", "dsn", "address", "query")):
        raise RegistryError(f"{name}: probe {ptype} needs url, dsn, address or query")
    expect = raw.get("expect_status", [200, 399])
    if isinstance(expect, int):
        expect = [expect, expect]
    return Probe(type=ptype, target=str(target), expect_status=(int(expect[0]), int(expect[1])),
                 latency_warn_ms=raw.get("latency_warn_ms"), timeout_seconds=raw.get("timeout_seconds"))


def parse_registry(data: dict[str, Any], env: dict[str, str] | None = None) -> Registry:
    data = expand_env(data or {}, env)
    items = data.get("components") or []
    if not isinstance(items, list) or not items:
        raise RegistryError("components.yaml must list at least one component")
    components: list[Component] = []
    for raw in items:
        name = str(raw.get("name", ""))
        if not _NAME.match(name):
            raise RegistryError(f"invalid component name {name!r}")
        kind = raw.get("kind", "infrastructure")
        if kind not in KINDS:
            raise RegistryError(f"{name}: unknown kind {kind!r}")
        actions = tuple(raw.get("actions") or ())
        if bad := set(actions) - ACTIONS:
            raise RegistryError(f"{name}: unknown actions {sorted(bad)}")
        scale = raw.get("scale") or {}
        rt = raw.get("runtime") or {}
        sla = float(raw.get("sla_target", 99.9))
        if not 0 < sla <= 100:
            raise RegistryError(f"{name}: sla_target must be in (0, 100]")
        components.append(Component(
            name=name, display_name=raw.get("display_name", name), kind=kind,
            group=raw.get("group", "Other"), probe=_probe(raw.get("probe"), name),
            critical=bool(raw.get("critical", False)), sla_target=sla,
            depends_on=tuple(raw.get("depends_on") or ()),
            runtime=Runtime(container=rt.get("container"), namespace=rt.get("namespace"),
                            deployment=rt.get("deployment"), workload_kind=rt.get("kind", "Deployment")),
            metrics_target=raw.get("metrics_target"), actions=actions,
            scale_min=int(scale.get("min", 1)), scale_max=int(scale.get("max", 1)),
            description=raw.get("description", ""),
            aliases=tuple(str(a) for a in raw.get("aliases") or ()),
        ))
    names = {c.name for c in components}
    if len(names) != len(components):
        raise RegistryError("component names must be unique")
    aliases = [a for c in components for a in c.aliases]
    if len(set(aliases)) != len(aliases) or names & set(aliases):
        raise RegistryError("aliases must be unique and must not repeat a component name")
    for c in components:
        if missing := set(c.depends_on) - names:
            raise RegistryError(f"{c.name}: depends on unknown components {sorted(missing)}")
        if c.scale_min < 0 or c.scale_max < c.scale_min:
            raise RegistryError(f"{c.name}: scale.max must be >= scale.min >= 0")
    raw_queries = data.get("resource_queries") or {}
    queries = {k: v for k, v in raw_queries.items() if k in RESOURCE_METRICS}
    for key, q in queries.items():
        if "{targets}" not in q:
            raise RegistryError(f"resource_queries.{key} must contain the {{targets}} placeholder")
        if "sum by (" not in q.replace(" ", " "):
            raise RegistryError(f"resource_queries.{key} must aggregate 'sum by (<match_label>)'")
    for c in components:
        if c.metrics_target:
            try:
                re.compile(c.metrics_target)
            except re.error as exc:
                raise RegistryError(f"{c.name}: metrics_target is not a valid regex") from exc
    return Registry(components=tuple(components), resource_queries=queries,
                    match_label=str(raw_queries.get("match_label", "name")))


def load_registry(path: str | Path) -> Registry:
    with open(path, encoding="utf-8") as fh:
        return parse_registry(yaml.safe_load(fh))
