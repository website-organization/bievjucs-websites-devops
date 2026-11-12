import json
import os
import re
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile

from domain_registry import DomainConfigurationError, record_digest, valid_hostname
from domain_status import read_status, save_status, verify_generation
from mock_retirement import retire_disabled_mocks
from production_transfer import receive_artifact


def domain_route(hostname):
    return {
        "entryPoints": ["websecure"],
        "rule": "Host(`" + hostname + "`)",
        "priority": 20,
        "service": "website-origin@file",
        "tls": {"certResolver": "le"},
    }


def route_file(directory):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir() or root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o022:
        raise DomainConfigurationError("Geschütztes eigenes Routingverzeichnis erforderlich")
    return root / "customer-domains.yaml"


def current_routes(path):
    if path.is_symlink():
        raise DomainConfigurationError("Domainrouten dürfen keine Verknüpfung sein")
    if not path.exists():
        return {}
    metadata = path.stat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022 or metadata.st_size > 1048576:
        raise DomainConfigurationError("Domainrouten haben ungültige Dateirechte oder Größe")
    try:
        value = json.loads(path.read_text())
        if value == {}:
            return {}
        routes = value["http"]["routers"]
        if value != {"http": {"routers": routes}} or not isinstance(routes, dict):
            raise ValueError
        owners = {}
        for name, route in routes.items():
            matched = re.fullmatch(r"customer-([0-9a-f]{64})", name)
            hostname = re.fullmatch(r"Host\(`([^`]+)`\)", route["rule"])
            if not matched or not hostname or not valid_hostname(hostname[1]) or route != domain_route(hostname[1]):
                raise ValueError
            owners[matched[1]] = hostname[1]
        return owners
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise DomainConfigurationError("Bestehende Domainrouten sind nicht eindeutig diesem Dienst zugeordnet") from None


def write_routes(path, routes):
    content = json.dumps({"http": {"routers": routes}} if routes else {}, sort_keys=True) + "\n"
    if path.exists() and path.read_text() == content:
        return
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, prefix=".routes-", delete=False) as output:
            temporary = Path(output.name)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
            os.fchmod(output.fileno(), 0o644)
        os.replace(temporary, path)
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def reconcile_files(records, commit, directory, routing_directory, artifact_state=None):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise DomainConfigurationError("Domainabgleich benötigt einen eindeutigen Commit")
    server = os.environ.get("HOSTING_SERVER_ID", "server1")
    if not re.fullmatch(r"server[1-9][0-9]{0,25}", server):
        raise DomainConfigurationError("Stabile produktive Hosting-Server-ID fehlt")
    records = {owner: record for owner, record in records.items() if record.get("server_id", "server1") == server}
    path = route_file(routing_directory)
    managed = current_routes(path)
    for owner, record in records.items():
        verify_generation(directory, owner, record)
    for owner, record in records.items():
        if record["enabled"]:
            storage = os.environ.get("DOMAIN_PRODUCTION_STORAGE_DIRECTORY")
            if not storage or not artifact_state or record.get("version") not in {2, 3}:
                raise DomainConfigurationError("Produktive Route benötigt getrennten Speicher und einen Artefaktnachweis")
            previous = read_status(directory, owner)
            digest = record_digest(record)
            active = (
                managed.get(owner) == record["hostname"] and previous and previous["status"] == "APPLIED" and previous.get("record_sha256") == digest
            )
            receive_artifact(record["artifact"], storage, artifact_state, record.get("capacity"), digest, authorize_cached=not active)
    routes = {"customer-" + owner: domain_route(record["hostname"]) for owner, record in records.items() if record["enabled"]}
    write_routes(path, routes)
    storage = os.environ.get("DOMAIN_PRODUCTION_STORAGE_DIRECTORY")
    if storage and artifact_state:
        retire_disabled_mocks(records, storage, artifact_state)
    for owner, record in records.items():
        save_status(directory, owner, record, commit, "APPLIED")
    for owner, hostname in managed.items():
        if owner not in records:
            previous = read_status(directory, owner)
            record = {"version": 1, "generation": previous["generation"] if previous else 1, "hostname": hostname, "enabled": False}
            save_status(directory, owner, record, commit, "REMOVED")
    return {"applied": len(records), "failed": 0}
