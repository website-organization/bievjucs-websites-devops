import json
import os
import re
import subprocess

from domain_registry import DomainConfigurationError, domain_ingress
from domain_status import read_status, save_status, verify_generation


class DomainDeploymentError(RuntimeError):
    pass


def kubernetes_command(arguments, value=None):
    environment = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/var/lib/website-domains",
        "LANG": "C.UTF-8",
        "KUBECONFIG": os.environ.get("KUBECONFIG", "/run/website-domains/kubeconfig.json"),
    }
    result = subprocess.run(
        ["/usr/local/bin/k3s", "kubectl", "--request-timeout=15s", "-n", "website-static", *arguments],
        input=json.dumps(value) if value is not None else None,
        text=True,
        capture_output=True,
        timeout=20,
        env=environment,
    )
    if result.returncode:
        raise DomainDeploymentError("Kubernetes-Domainabgleich fehlgeschlagen")
    return result.stdout


def managed_ingresses(resources):
    managed = {}
    for resource in resources:
        metadata = resource["metadata"]
        if metadata.get("labels", {}).get("website-project.io/managed-by") != "domain-controller":
            continue
        annotations = metadata.get("annotations", {})
        owner = annotations.get("website-project.io/owner", "")
        if not re.fullmatch(r"[0-9a-f]{64}", owner) or metadata["name"] != "customer-" + owner[:40]:
            raise DomainConfigurationError("Bestehender Ingress hat keinen eindeutigen Domain-Eigentümer")
        if owner in managed:
            raise DomainConfigurationError("Mehrere Ingress-Ressourcen für dieselbe Domainzuordnung")
        managed[owner] = resource
    return managed


def reconcile_domains(records, commit, directory, command=kubernetes_command):
    resources = json.loads(command(["get", "ingress", "-o", "json"]))["items"]
    managed = managed_ingresses(resources)
    by_name = {resource["metadata"]["name"]: resource for resource in resources}
    for owner, record in records.items():
        verify_generation(directory, owner, record)
    failures, applied = 0, 0
    for owner, record in records.items():
        name = "customer-" + owner[:40]
        try:
            if name in by_name and owner not in managed:
                raise DomainDeploymentError("Ingressname ist bereits durch eine fremde Ressource belegt")
            if record["enabled"]:
                command(["apply", "--server-side", "--field-manager=website-domain-controller", "-f", "-"], domain_ingress(owner, record))
            elif owner in managed:
                command(["delete", "ingress", name, "--ignore-not-found=true", "--wait=false"])
            save_status(directory, owner, record, commit, "APPLIED")
            applied += 1
        except (DomainDeploymentError, subprocess.TimeoutExpired):
            save_status(directory, owner, record, commit, "FAILED")
            failures += 1
    for owner, resource in managed.items():
        if owner in records:
            continue
        previous = read_status(directory, owner)
        if previous is None:
            annotations = resource["metadata"]["annotations"]
            host = resource["spec"]["rules"][0]["host"]
            previous = {"generation": int(annotations["website-project.io/generation"]), "hostname": host}
        record = {"version": 1, "generation": previous["generation"], "hostname": previous["hostname"], "enabled": False}
        try:
            command(["delete", "ingress", resource["metadata"]["name"], "--ignore-not-found=true", "--wait=false"])
            save_status(directory, owner, record, commit, "REMOVED")
        except (DomainDeploymentError, subprocess.TimeoutExpired):
            failures += 1
    return {"applied": applied, "failed": failures}
