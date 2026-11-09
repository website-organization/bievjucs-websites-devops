import hashlib
import json
import re
import subprocess
from pathlib import Path


def preview_ingress(slug):
    if not isinstance(slug, str) or len(slug) > 63 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Gültiger DNS-Vorschau-Slug erforderlich")
    host = "vorschau." + slug + ".bievjucs-websites.de"
    owner = hashlib.sha256(slug.encode()).hexdigest()
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "Ingress",
        "metadata": {
            "name": "preview-" + owner[:40],
            "namespace": "website-static",
            "labels": {"website-project.io/managed-by": "preview-controller"},
            "annotations": {
                "website-project.io/preview-slug": slug,
                "traefik.ingress.kubernetes.io/router.entrypoints": "websecure",
                "traefik.ingress.kubernetes.io/router.priority": "10",
                "traefik.ingress.kubernetes.io/router.tls.certresolver": "le",
            },
        },
        "spec": {
            "ingressClassName": "traefik",
            "tls": [{"hosts": [host]}],
            "rules": [
                {
                    "host": host,
                    "http": {
                        "paths": [{"path": "/", "pathType": "Prefix", "backend": {"service": {"name": "static-websites", "port": {"number": 80}}}}]
                    },
                }
            ],
        },
    }


def published_slugs(directory):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Vorhandener Vorschau-Speicher erforderlich")
    values = []
    for site in sorted(root.iterdir()):
        if site.name.startswith(".") or site.name in {"target-mock-site-01-original", "target-mock-site-02-original"}:
            continue
        preview_ingress(site.name)
        if site.is_symlink() or not site.is_dir():
            raise ValueError("Vorschau-Speicher enthält unzulässige Einträge")
        current = site / "current"
        if not current.exists() and not current.is_symlink():
            continue
        if not current.is_symlink() or not re.fullmatch(r"releases/[0-9]{12}-[a-f0-9]{40}", str(current.readlink())):
            raise ValueError("Vorschau benötigt ein eindeutiges unveränderliches Release")
        release = site / current.readlink()
        if (site / "releases").is_symlink() or release.is_symlink() or not release.is_dir() or not (release / "index.html").is_file():
            raise ValueError("Veröffentlichtes Vorschau-Artefakt fehlt")
        values.append(site.name)
        if len(values) > 2000:
            raise ValueError("Vorschau-Routen überschreiten die Verwaltungsgrenze")
    return values


def kubernetes_command(arguments, value=None):
    environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "KUBECONFIG": "/run/website-preview-routes/kubeconfig.json"}
    result = subprocess.run(
        ["/usr/local/bin/k3s", "kubectl", "--request-timeout=10s", "-n", "website-static", *arguments],
        input=json.dumps(value) if value is not None else None,
        capture_output=True,
        text=True,
        timeout=15,
        env=environment,
    )
    if result.returncode:
        raise ValueError("Vorschau-Ingress-Abgleich fehlgeschlagen")
    return result.stdout


def reconcile_previews(directory, command=kubernetes_command):
    desired = {entry["metadata"]["name"]: entry for entry in map(preview_ingress, published_slugs(directory))}
    resources = json.loads(command(["get", "ingress", "-o", "json"]))["items"]
    existing = {item["metadata"]["name"]: item for item in resources}
    managed = {}
    for name, item in existing.items():
        metadata = item["metadata"]
        if metadata.get("labels", {}).get("website-project.io/managed-by") != "preview-controller":
            continue
        slug = metadata.get("annotations", {}).get("website-project.io/preview-slug")
        if name != preview_ingress(slug)["metadata"]["name"]:
            raise ValueError("Vorschau-Ingress hat keinen eindeutigen Eigentümer")
        managed[name] = item
    if any(name in existing and name not in managed for name in desired):
        raise ValueError("Vorschau-Ingressname ist durch eine fremde Ressource belegt")
    applied = 0
    for name, entry in desired.items():
        current = managed.get(name)
        annotations = entry["metadata"]["annotations"]
        if current and current["spec"] == entry["spec"] and all(current["metadata"]["annotations"].get(k) == v for k, v in annotations.items()):
            continue
        command(["apply", "--server-side", "--field-manager=website-preview-controller", "-f", "-"], entry)
        applied += 1
    removed = 0
    for name in managed.keys() - desired.keys():
        command(["delete", "ingress", name, "--ignore-not-found=true", "--wait=false"])
        removed += 1
    return {"published_previews": len(desired), "applied": applied, "removed": removed}


if __name__ == "__main__":
    try:
        print(json.dumps(reconcile_previews("/srv/website-project/websites")))
    except Exception as error:
        raise SystemExit("Vorschau-Routen nicht aktualisiert: " + type(error).__name__) from None
