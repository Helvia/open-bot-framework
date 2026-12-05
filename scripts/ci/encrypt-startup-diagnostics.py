#!/usr/bin/env python3
"""Encrypt bounded failed-pod logs before uploading; no plaintext in CI output."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile


NAMESPACE = os.environ.get("DIAGNOSTIC_NAMESPACE", "helvia-dev")
if NAMESPACE not in {"helvia", "helvia-dev", "helvia-stg"}:
    raise ValueError("Unsupported diagnostic namespace")


def run(*args):
    return subprocess.run(["kubectl", "--request-timeout=30s", "-n", NAMESPACE, *args], capture_output=True, text=True, timeout=40)


def main():
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="obf-diagnostics-") as temporary:
        directory = Path(temporary)
        certificate = directory / "certificate.pem"
        certificate.write_bytes(base64.b64decode(os.environ["DIAGNOSTIC_CERTIFICATE"], validate=True))
        subprocess.run(["openssl", "x509", "-in", str(certificate), "-noout"], check=True, capture_output=True)
        response = run("get", "deployment", "open-bot-framework", "-o", "json")
        response.check_returncode()
        deployment = json.loads(response.stdout)
        # Only pods owned by this deployment's ReplicaSets are eligible.
        replicas = run("get", "replicasets", "-o", "json")
        replicas.check_returncode()
        owners = {r["metadata"]["uid"] for r in json.loads(replicas.stdout)["items"] if any(o["uid"] == deployment["metadata"]["uid"] for o in r["metadata"].get("ownerReferences", []))}
        response = run("get", "pods", "-o", "json")
        response.check_returncode()
        reports = []
        for pod in json.loads(response.stdout)["items"]:
            if not any(o["uid"] in owners for o in pod["metadata"].get("ownerReferences", [])):
                continue
            failed = [c["name"] for c in pod.get("status", {}).get("containerStatuses", []) if not c.get("ready", False)]
            if not failed:
                continue
            report = {"pod": pod["metadata"]["name"], "launch": [{key: c[key] for key in ["name", "image", "command", "args", "workingDir"] if key in c} for c in pod["spec"]["containers"]], "logs": []}
            for container in failed:
                for previous in [False, True]:
                    result = run("logs", pod["metadata"]["name"], "-c", container, "--tail=300", "--limit-bytes=131072", *(["--previous"] if previous else []))
                    report["logs"].append({"container": container, "previous": previous, "returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
            reports.append(report)
        plaintext = directory / "diagnostics.json"
        plaintext.write_text(json.dumps(reports))
        output = Path(os.environ["RUNNER_TEMP"]) / "startup-diagnostics.cms"
        subprocess.run(["openssl", "cms", "-encrypt", "-binary", "-aes-256-cbc", "-in", str(plaintext), "-out", str(output), "-outform", "DER", str(certificate)], check=True, capture_output=True)
        print(f"Encrypted startup diagnostics for {len(reports)} failing pod(s).")


if __name__ == "__main__":
    main()
