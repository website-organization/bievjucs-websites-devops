import http.client
import os
import re


def capacity_descriptor(value):
    common = {"generation", "reservation_id", "artifact_bytes", "reserved_bytes", "server_version", "authorization"}
    if not isinstance(value, dict) or set(value) not in [common | {"disk_limit_bytes", "site_limit"}, common | {"policy_version"}]:
        return False
    if any(type(value[key]) is not int or not 1 <= value[key] <= 9007199254740991 for key in set(value) - {"authorization"}):
        return False
    if "policy_version" in value and value["policy_version"] != 2 or "site_limit" in value and value["site_limit"] > 10000:
        return False
    return bool(
        value["artifact_bytes"] <= 256 * 1024 * 1024
        and value["reserved_bytes"] >= 2 * value["artifact_bytes"] + 64 * 1024 * 1024
        and isinstance(value["authorization"], str)
        and re.fullmatch(r"[a-f0-9]{64}", value["authorization"])
    )


def check_storage_capacity(capacity, storage, slug, recovering=False):
    from domain_registry import DomainConfigurationError

    if not capacity_descriptor(capacity):
        raise DomainConfigurationError("Produktive Neuübernahme benötigt eine gültige Kapazitätsfreigabe")
    filesystem = os.statvfs(storage)
    total = filesystem.f_blocks * filesystem.f_frsize
    used = (filesystem.f_blocks - filesystem.f_bfree) * filesystem.f_frsize
    free = filesystem.f_bavail * filesystem.f_frsize
    headroom = max(512 * 1024 * 1024, min(total // 20, 2048 * 1024 * 1024))
    required = capacity["artifact_bytes"] + 64 * 1024 * 1024 if recovering else capacity["reserved_bytes"]
    if min(free, total - used) < required + headroom:
        raise DomainConfigurationError("Tatsächlicher Speicher reicht einschließlich Betriebs- und Artefaktpuffer nicht aus")


def verify_authorization(capacity, record_sha256):
    from domain_registry import DomainConfigurationError

    if not capacity_descriptor(capacity):
        raise DomainConfigurationError("Produktive Neuübernahme benötigt eine gültige Kapazitätsfreigabe")
    if not isinstance(record_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", record_sha256):
        raise DomainConfigurationError("Eindeutiger vollständiger Domain-Datensatz für die Kapazitätsfreigabe fehlt")
    identifier, proof = capacity["reservation_id"], capacity["authorization"]
    connection = None
    try:
        connection = http.client.HTTPSConnection("kunden.bievjucs-websites.de", timeout=15)
        connection.request("GET", f"/api/hosting-reservations/{identifier}/authorize?proof={proof}&record_sha256={record_sha256}")
        response = connection.getresponse()
        response.read(1024)
        if response.status != 204:
            raise DomainConfigurationError("Die Kapazitätsfreigabe ist nicht mehr aktuell")
    except (OSError, http.client.HTTPException):
        raise DomainConfigurationError("Aktuelle Hosting-Freigabe ist nicht erreichbar") from None
    finally:
        if connection:
            connection.close()


def verify_capacity(capacity, storage, slug, record_sha256, recovering=False):
    verify_authorization(capacity, record_sha256)
    check_storage_capacity(capacity, storage, slug, recovering)


def check_activation_capacity(capacity, storage):
    from domain_registry import DomainConfigurationError

    filesystem = os.statvfs(storage)
    total = filesystem.f_blocks * filesystem.f_frsize
    used = (filesystem.f_blocks - filesystem.f_bfree) * filesystem.f_frsize
    free = filesystem.f_bavail * filesystem.f_frsize
    headroom = max(512 * 1024 * 1024, min(total // 20, 2048 * 1024 * 1024))
    if free < headroom or used + headroom > total:
        raise DomainConfigurationError("Verbleibender Betriebspuffer vor der Aktivierung reicht nicht aus")
