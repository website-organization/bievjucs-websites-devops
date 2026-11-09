import json
import os
import pwd
import subprocess
from pathlib import Path


def prepare_preview_access():
    if os.geteuid() != 0:
        raise ValueError("Laufzeitvorbereitung benötigt Root-Rechte")
    directory = Path("/run/website-preview-routes")
    identity = pwd.getpwnam("website-previews")
    if directory.is_symlink() or not directory.is_dir() or directory.stat().st_uid != identity.pw_uid or directory.stat().st_mode & 0o077:
        raise ValueError("Privates Dienst-Laufzeitverzeichnis erforderlich")
    command = ["/usr/local/bin/k3s", "kubectl", "--kubeconfig=/etc/rancher/k3s/k3s.yaml", "--request-timeout=10s"]
    token = (
        subprocess.check_output(
            [*command, "-n", "website-static", "create", "token", "preview-controller", "--duration=10m"], timeout=15, stderr=subprocess.PIPE
        )
        .decode()
        .strip()
    )
    configuration = json.loads(
        subprocess.check_output([*command, "config", "view", "--raw", "--minify", "-o", "json"], timeout=15, stderr=subprocess.PIPE)
    )
    cluster = configuration["clusters"][0]["cluster"]
    if cluster["server"] != "https://127.0.0.1:6443" or not cluster.get("certificate-authority-data"):
        raise ValueError("Lokaler Kubernetes-Zugang mit gültiger CA erforderlich")
    value = {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [{"name": "local", "cluster": {key: cluster[key] for key in ["server", "certificate-authority-data"]}}],
        "users": [{"name": "preview-controller", "user": {"token": token}}],
        "contexts": [{"name": "previews", "context": {"cluster": "local", "user": "preview-controller", "namespace": "website-static"}}],
        "current-context": "previews",
    }
    path = directory / "kubeconfig.json"
    if path.is_symlink():
        raise ValueError("Kubernetes-Zugang darf keine Verknüpfung sein")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as output:
        os.fchmod(output.fileno(), 0o600)
        os.fchown(output.fileno(), identity.pw_uid, identity.pw_gid)
        json.dump(value, output)


if __name__ == "__main__":
    try:
        prepare_preview_access()
    except Exception as error:
        raise SystemExit("Vorschau-Laufzeitzugang nicht vorbereitet: " + type(error).__name__) from None
