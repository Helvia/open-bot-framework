#!/usr/bin/env python3
"""Read only status for the OBF development deployment; never dump pod specs/logs."""
import json
import os
import subprocess


NAMESPACE = os.environ.get("DIAGNOSTIC_NAMESPACE", "helvia-dev")
if NAMESPACE not in {"helvia", "helvia-dev", "helvia-stg"}:
    raise ValueError("Unsupported diagnostic namespace")


def get(*args):
    return json.loads(subprocess.check_output(
        ["kubectl", "--request-timeout=30s", "-n", NAMESPACE, "get", *args, "-o", "json"],
        text=True,
    ))


def pick(value, fields):
    return {key: value[key] for key in fields if key in value}


def emit(kind, value):
    print(json.dumps({"kind": kind, **value}), flush=True)


def main():
    deployment = get("deployment", "open-bot-framework")
    spec = deployment["spec"]
    selector_parts = [f"{key}={value}" for key, value in spec["selector"].get("matchLabels", {}).items()]
    for expression in spec["selector"].get("matchExpressions", []):
        key, operator = expression["key"], expression["operator"]
        values = ",".join(expression.get("values", []))
        selector_parts.append({"In": f"{key} in ({values})", "NotIn": f"{key} notin ({values})", "Exists": key, "DoesNotExist": f"!{key}"}[operator])
    if not selector_parts:
        raise ValueError("Refusing an empty deployment selector")
    selector = ",".join(selector_parts)
    emit("deployment", {"generation": deployment["metadata"]["generation"],
        "replicas": spec.get("replicas"), "strategy": spec.get("strategy"),
        "status": pick(deployment.get("status", {}), ["observedGeneration", "replicas", "updatedReplicas", "readyReplicas", "availableReplicas", "unavailableReplicas"]),
        "conditions": [pick(c, ["type", "status", "reason", "lastUpdateTime"]) for c in deployment.get("status", {}).get("conditions", [])]})
    for rs in get("replicasets", "-l", selector)["items"]:
        emit("replicaset", {"name": rs["metadata"]["name"], "created": rs["metadata"]["creationTimestamp"], "desired": rs["spec"].get("replicas"),
            "status": pick(rs.get("status", {}), ["replicas", "readyReplicas", "availableReplicas"]),
            "images": [c["image"] for c in rs["spec"]["template"]["spec"]["containers"]]})
    for pod in get("pods", "-l", selector)["items"]:
        status = pod.get("status", {})
        containers = []
        for c in status.get("containerStatuses", []) + status.get("initContainerStatuses", []):
            out = pick(c, ["name", "ready", "restartCount", "started"])
            for field in ["state", "lastState"]:
                out[field] = {state: pick(details, ["reason", "exitCode", "signal", "startedAt", "finishedAt"]) for state, details in c.get(field, {}).items()}
            containers.append(out)
        emit("pod", {"name": pod["metadata"]["name"], "created": pod["metadata"]["creationTimestamp"], "deleting": pod["metadata"].get("deletionTimestamp"),
            "phase": status.get("phase"), "reason": status.get("reason"), "containers": containers,
            "conditions": [pick(c, ["type", "status", "reason", "lastTransitionTime"]) for c in status.get("conditions", [])],
            "resources": [{"name": c["name"], "resources": c.get("resources", {}), "probes": {key: pick(c[key], ["initialDelaySeconds", "periodSeconds", "timeoutSeconds", "failureThreshold"]) for key in ["livenessProbe", "readinessProbe", "startupProbe"] if key in c}} for c in pod["spec"]["containers"]]})
        for event in get("events", "--field-selector", "involvedObject.uid=" + pod["metadata"]["uid"])["items"]:
            emit("event", {"pod": pod["metadata"]["name"], **pick(event, ["type", "reason", "count", "firstTimestamp", "lastTimestamp"])})


if __name__ == "__main__":
    main()
