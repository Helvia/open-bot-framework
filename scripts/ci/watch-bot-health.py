#!/usr/bin/env python3
"""Read-only bounded watch of hbf-bot readiness and restarts; no logs or env values."""
import json
import os
import subprocess
import time

NAMESPACE = os.environ.get("DIAGNOSTIC_NAMESPACE", "helvia-dev")
if NAMESPACE not in {"helvia", "helvia-dev", "helvia-stg"}:
    raise ValueError("Unsupported diagnostic namespace")


def get(resource):
    return json.loads(subprocess.check_output(["kubectl", "--request-timeout=10s", "-n", NAMESPACE, "get", resource, "-o", "json"], text=True, timeout=15))["items"]


def sample():
    deployments = [d for d in get("deployments") if "hbf-bot" in d["metadata"]["name"] or any("hbf-bot" in c.get("image", "").split("/")[-1] for c in d["spec"]["template"]["spec"]["containers"])]
    if not deployments:
        raise RuntimeError("No hbf-bot deployment found; bot health monitoring unavailable")
    ids = {d["metadata"]["uid"] for d in deployments}
    replicas = {r["metadata"]["uid"] for r in get("replicasets") if any(o["uid"] in ids for o in r["metadata"].get("ownerReferences", []))}
    pods = [p for p in get("pods") if any(o["uid"] in replicas for o in p["metadata"].get("ownerReferences", []))]
    result = {"namespace": NAMESPACE, "sampledAt": time.time(), "deployments": [], "pods": []}
    for d in deployments:
        result["deployments"].append({"name": d["metadata"]["name"], "desired": d["spec"].get("replicas", 0), "ready": d.get("status", {}).get("readyReplicas", 0), "available": d.get("status", {}).get("availableReplicas", 0)})
    for p in pods:
        result["pods"].append({"uid": p["metadata"]["uid"], "name": p["metadata"]["name"], "deleting": bool(p["metadata"].get("deletionTimestamp")), "ready": any(c["type"] == "Ready" and c["status"] == "True" for c in p.get("status", {}).get("conditions", [])), "restarts": sum(c.get("restartCount", 0) for c in p.get("status", {}).get("containerStatuses", []))})
    return result


def check(current, baseline):
    if not current["pods"] or any(d["desired"] < 1 or d["ready"] < d["desired"] or d["available"] < d["desired"] for d in current["deployments"]):
        raise RuntimeError("Bot deployment is not fully ready")
    by_uid = {p["uid"]: p for p in current["pods"]}
    for p in current["pods"]:
        if not p["ready"] or p["deleting"]:
            raise RuntimeError("Bot pod readiness lost or pod terminating")
    for p in baseline["pods"]:
        now = by_uid.get(p["uid"])
        if not now or now["restarts"] > p["restarts"]:
            raise RuntimeError("Bot pod replaced or restarted during watch")


def main():
    seconds = int(os.environ.get("WATCH_SECONDS", "0"))
    if not 0 <= seconds <= 300:
        raise ValueError("WATCH_SECONDS must be between 0 and 300")
    baseline = sample()
    print(json.dumps(baseline), flush=True)
    check(baseline, baseline)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        time.sleep(min(5, max(0, deadline - time.monotonic())))
        current = sample()
        print(json.dumps(current), flush=True)
        check(current, baseline)


if __name__ == "__main__":
    main()
