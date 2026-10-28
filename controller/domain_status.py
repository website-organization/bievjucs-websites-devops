import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from domain_registry import DomainConfigurationError, record_digest


def read_status(directory, owner):
    path = Path(directory) / (owner + ".json")
    if path.is_symlink():
        raise DomainConfigurationError("Domainnachweis darf keine Verknüpfung sein")
    if not path.exists():
        return None
    metadata = path.stat()
    if not path.is_file() or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022 or metadata.st_size > 4096:
        raise DomainConfigurationError("Domainnachweis hat ungültige Dateirechte oder Größe")
    result = json.loads(path.read_text())
    if (
        not isinstance(result, dict)
        or result.get("owner") != owner
        or type(result.get("generation")) is not int
        or result["generation"] < 1
        or result.get("status") not in {"APPLIED", "FAILED", "REMOVED"}
    ):
        raise DomainConfigurationError("Gespeicherter Domainnachweis ist ungültig")
    return result


def verify_generation(directory, owner, record):
    previous = read_status(directory, owner)
    if previous and (
        record["generation"] < previous["generation"]
        or record["generation"] == previous["generation"]
        and (record_digest(record) != previous.get("record_sha256") or previous["status"] == "REMOVED")
    ):
        raise DomainConfigurationError("Domainvorgabe würde einen neueren oder entfernten Stand überschreiben")


def save_status(directory, owner, record, commit, status):
    if not re.fullmatch(r"[0-9a-f]{64}", owner) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise DomainConfigurationError("Domainnachweis benötigt eindeutigen Eigentümer und Commit")
    root = Path(directory)
    if root.is_symlink() or not root.is_dir() or root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o022:
        raise DomainConfigurationError("Geschütztes Domainnachweisverzeichnis erforderlich")
    result = {
        "version": 1,
        "owner": owner,
        "generation": record["generation"],
        "record_sha256": record_digest(record),
        "applied_commit": commit,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "hostname": record["hostname"],
        "enabled": record["enabled"],
        "status": status,
    }
    if record.get("version") == 3:
        result["server_id"] = record["server_id"]
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=root, prefix=".status-", delete=False) as output:
            temporary = Path(output.name)
            json.dump(result, output, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
            os.fchmod(output.fileno(), 0o644)
        os.replace(temporary, root / (owner + ".json"))
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
