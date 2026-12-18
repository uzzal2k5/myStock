"""Kubernetes back-end using the API server directly with the pod's service account.

The service account is bound to a namespaced Role that only allows: get/list pods and deployments,
delete pods, patch deployments and deployments/scale (see infrastructure/myeye/kubernetes/rbac.yaml).

* restart   deletes the workload's pods that are not Ready (crash-looping / failed); the controller
            replaces them. When every pod is Ready nothing is deleted.
* redeploy  rolling restart (same as ``kubectl rollout restart``): new pods, zero downtime.
* scale     sets spec.replicas within the component's allowed range.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

import httpx

from app.models.components import Component
from app.services.orchestrators.base import OrchestratorError, UnsupportedActionError

_SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"  # hardcoding: allow - Kubernetes-defined path
_PLURAL = {"Deployment": "deployments", "StatefulSet": "statefulsets"}


def _pod_summary(pod: dict[str, Any]) -> dict[str, Any]:
    status = pod.get("status", {})
    containers = status.get("containerStatuses") or []
    reasons = []
    for cs in containers:
        waiting = (cs.get("state") or {}).get("waiting") or {}
        last = (cs.get("lastState") or {}).get("terminated") or {}
        if waiting.get("reason"):
            reasons.append(waiting["reason"])
        elif last.get("reason") == "OOMKilled":
            reasons.append("OOMKilled (last)")
    ready = bool(containers) and all(cs.get("ready") for cs in containers)
    return {"name": pod["metadata"]["name"], "phase": status.get("phase"), "ready": ready,
            "restarts": sum(int(cs.get("restartCount", 0)) for cs in containers),
            "node": pod.get("spec", {}).get("nodeName"), "reasons": reasons,
            "started_at": status.get("startTime")}


class KubernetesOrchestrator:
    name = "kubernetes"
    supported_actions = frozenset({"restart", "redeploy", "scale"})

    def __init__(self, client: httpx.AsyncClient | None = None, *, api_url: str | None = None,
                 token_file: str | None = None, ca_file: str | None = None):
        host, port = os.environ.get("KUBERNETES_SERVICE_HOST"), os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        self.api_url = (api_url or (f"https://{host}:{port}" if host else "")).rstrip("/")  # hardcoding: allow - in-cluster env
        self.token_file = token_file or f"{_SA_DIR}/token"
        ca = ca_file or f"{_SA_DIR}/ca.crt"
        self.client = client or httpx.AsyncClient(verify=ca if os.path.exists(ca) else True, timeout=15)

    def _headers(self) -> dict[str, str]:
        # Re-read every call: projected service-account tokens rotate.
        with open(self.token_file, encoding="utf-8") as fh:
            return {"Authorization": f"Bearer {fh.read().strip()}"}

    async def _call(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if not self.api_url:
            raise OrchestratorError("Kubernetes API is not reachable: not running in a cluster")
        try:
            resp = await self.client.request(method, self.api_url + path, headers=self._headers(), **kwargs)
        except (httpx.HTTPError, OSError) as exc:
            raise OrchestratorError(f"Kubernetes API error: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            msg = resp.json().get("message", resp.text[:200]) if resp.content else resp.reason_phrase
            raise OrchestratorError(f"Kubernetes API HTTP {resp.status_code}: {msg}")
        return resp.json() if resp.content else {}

    @staticmethod
    def _target(c: Component) -> tuple[str, str, str]:
        rt = c.runtime
        if not rt.namespace or not rt.deployment:
            raise UnsupportedActionError(f"{c.name} has no Kubernetes workload configured")
        plural = _PLURAL.get(rt.workload_kind)
        if plural is None:
            raise UnsupportedActionError(f"Unsupported workload kind {rt.workload_kind}")
        return rt.namespace, plural, rt.deployment

    async def _workload(self, c: Component) -> tuple[str, dict[str, Any]]:
        ns, plural, name = self._target(c)
        return ns, await self._call("GET", f"/apis/apps/v1/namespaces/{ns}/{plural}/{name}")

    async def _pods(self, ns: str, workload: dict[str, Any]) -> list[dict[str, Any]]:
        labels = workload.get("spec", {}).get("selector", {}).get("matchLabels", {})
        selector = ",".join(f"{k}={v}" for k, v in labels.items())
        body = await self._call("GET", f"/api/v1/namespaces/{ns}/pods", params={"labelSelector": selector})
        return body.get("items", [])

    async def status(self, c: Component) -> dict[str, Any]:
        ns, wl = await self._workload(c)
        spec, st = wl.get("spec", {}), wl.get("status", {})
        pods = [_pod_summary(p) for p in await self._pods(ns, wl)]
        images = [ct.get("image") for ct in spec.get("template", {}).get("spec", {}).get("containers", [])]
        return {"runtime": "kubernetes", "namespace": ns, "workload": wl["metadata"]["name"],
                "kind": c.runtime.workload_kind, "desired": spec.get("replicas"),
                "ready": st.get("readyReplicas", 0), "available": st.get("availableReplicas", 0),
                "updated": st.get("updatedReplicas", 0), "images": images, "pods": pods,
                "generation": wl["metadata"].get("generation"),
                "observed_generation": st.get("observedGeneration")}

    async def restart(self, c: Component) -> str:
        ns, wl = await self._workload(c)
        failed = [p for p in await self._pods(ns, wl) if not _pod_summary(p)["ready"]]
        if not failed:
            return "All pods are Ready: nothing restarted (use redeploy for a rolling restart)"
        for pod in failed:
            await self._call("DELETE", f"/api/v1/namespaces/{ns}/pods/{pod['metadata']['name']}")
        return "Deleted not-ready pods: " + ", ".join(p["metadata"]["name"] for p in failed)

    async def redeploy(self, c: Component) -> str:
        ns, plural, name = self._target(c)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        patch = {"spec": {"template": {"metadata": {"annotations": {
            "kubectl.kubernetes.io/restartedAt": stamp, "myeye.mystock/redeployed-at": stamp}}}}}
        await self._patch(f"/apis/apps/v1/namespaces/{ns}/{plural}/{name}", patch)
        return f"Rolling restart started for {c.runtime.workload_kind.lower()}/{name}"

    async def _patch(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if not self.api_url:
            raise OrchestratorError("Kubernetes API is not reachable: not running in a cluster")
        headers = self._headers() | {"Content-Type": "application/strategic-merge-patch+json"}
        try:
            resp = await self.client.patch(self.api_url + path, headers=headers, json=body)
        except (httpx.HTTPError, OSError) as exc:
            raise OrchestratorError(f"Kubernetes API error: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise OrchestratorError(f"Kubernetes API HTTP {resp.status_code}: {resp.text[:200]}")
        return resp.json() if resp.content else {}

    async def scale(self, c: Component, replicas: int) -> str:
        ns, plural, name = self._target(c)
        await self._patch(f"/apis/apps/v1/namespaces/{ns}/{plural}/{name}/scale", {"spec": {"replicas": replicas}})
        return f"Scaled {c.runtime.workload_kind.lower()}/{name} to {replicas} replicas"
