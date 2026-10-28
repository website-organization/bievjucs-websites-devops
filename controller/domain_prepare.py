import json
import os
import pwd
import stat
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile


def private_file(directory, name, content, identity):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir() or root.stat().st_uid != identity.pw_uid or root.stat().st_mode & 0o077:
        raise ValueError("Privates Laufzeitverzeichnis des Domain-Dienstes erforderlich")
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=root, prefix=".credential-", delete=False) as output:
            temporary = Path(output.name)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
            os.fchown(output.fileno(), identity.pw_uid, identity.pw_gid)
            os.fchmod(output.fileno(), 0o600)
        os.replace(temporary, root / name)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def prepare():
    if os.geteuid() != 0:
        raise ValueError("Domain-Laufzeitzugang muss vom Dienststart vorbereitet werden")
    identity = pwd.getpwnam("website-domains")
    directory = "/run/website-domains"
    source = Path("/srv/website-project/dashboard-runner/git/credentials.json")
    metadata = source.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 10001 or metadata.st_mode & 0o077 or metadata.st_size > 4096:
        raise ValueError("Vorhandener geschützter Projekt-Git-Zugang fehlt")
    credentials = source.read_text()
    value = json.loads(credentials)
    if not isinstance(value, dict) or set(value) != {"username", "token"}:
        raise ValueError("Vorhandener Projekt-Git-Zugang hat ein ungültiges Format")
    command = ["/usr/local/bin/k3s", "kubectl", "--kubeconfig=/etc/rancher/k3s/k3s.yaml", "--request-timeout=10s"]
    token = subprocess.check_output(
        [*command, "-n", "website-static", "create", "token", "domain-controller", "--duration=10m"], timeout=15, stderr=subprocess.PIPE
    )
    configuration = json.loads(
        subprocess.check_output([*command, "config", "view", "--raw", "--minify", "-o", "json"], timeout=15, stderr=subprocess.PIPE)
    )
    cluster = configuration["clusters"][0]["cluster"]
    if cluster["server"] != "https://127.0.0.1:6443" or not cluster.get("certificate-authority-data"):
        raise ValueError("Lokaler Kubernetes-Zugang mit gültiger CA erforderlich")
    kubeconfig = {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [{"name": "local", "cluster": {key: cluster[key] for key in ["server", "certificate-authority-data"]}}],
        "users": [{"name": "domain-controller", "user": {"tokenFile": directory + "/token"}}],
        "contexts": [{"name": "domains", "context": {"cluster": "local", "user": "domain-controller", "namespace": "website-static"}}],
        "current-context": "domains",
    }
    private_file(directory, "git-credentials.json", credentials, identity)
    private_file(directory, "token", token.decode().strip() + "\n", identity)
    private_file(directory, "kubeconfig.json", json.dumps(kubeconfig), identity)


if __name__ == "__main__":
    try:
        prepare()
    except Exception as error:
        raise SystemExit("Domain-Laufzeitzugang konnte nicht vorbereitet werden: " + type(error).__name__) from None
