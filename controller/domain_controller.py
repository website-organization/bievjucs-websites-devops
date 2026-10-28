import fcntl
import json
import os
import sys
from pathlib import Path

from domain_files import reconcile_files
from domain_reconcile import reconcile_domains
from domain_registry import DomainConfigurationError, parse_registry
from domain_repository import repository_snapshot


def local_registry(root):
    entries = []
    for path in sorted((Path(root) / "customer-domains").rglob("*")):
        if path.is_symlink():
            raise DomainConfigurationError("Domainregister darf keine Verknüpfungen enthalten")
        if path.is_file():
            entries.append((str(path.relative_to(root)), "100644", path.read_bytes()))
    return parse_registry(entries)


def synchronize(state_directory, status_directory, credential_file):
    root = Path(state_directory)
    if root.is_symlink() or not root.is_dir() or root.stat().st_uid != os.geteuid():
        raise DomainConfigurationError("Privates Zustandsverzeichnis erforderlich")
    with (root / "controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        marker = root / "last-commit"
        previous = marker.read_text().strip() if marker.exists() else None
        commit, records = repository_snapshot(root / "repository.git", credential_file, previous)
        routing = os.environ.get("DOMAIN_ROUTING_DIRECTORY")
        result = (
            reconcile_files(records, commit, status_directory, routing, root) if routing else reconcile_domains(records, commit, status_directory)
        )
        if not result["failed"]:
            temporary = root / ".next-commit"
            temporary.write_text(commit + "\n")
            os.replace(temporary, marker)
        return {"commit": commit, **result}


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["check"]:
            print(json.dumps({"valid_domain_records": len(local_registry(Path.cwd()))}))
        elif not sys.argv[1:]:
            credentials = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/run/website-domains")) / "git-credentials.json"
            result = synchronize("/var/lib/website-domains", "/srv/website-project/domain-status", credentials)
            print(json.dumps(result))
            raise SystemExit(1 if result["failed"] else 0)
        else:
            raise ValueError("Unbekannter Domain-Controller-Aufruf")
    except Exception as error:
        reason = str(error) if isinstance(error, DomainConfigurationError) else type(error).__name__
        print("Domainabgleich fehlgeschlagen: " + reason, file=sys.stderr)
        raise SystemExit(1) from None
