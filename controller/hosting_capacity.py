import http.client
import os
import re

from hosting_metrics import hosted_websites


def capacity_descriptor(value):
    fields = {"generation", "reservation_id", "artifact_bytes", "reserved_bytes", "disk_limit_bytes", "site_limit", "server_version", "authorization"}
    if not isinstance(value, dict) or set(value) != fields:
        return False
    if any(type(value[key]) is not int or not 1 <= value[key] <= 9007199254740991 for key in fields - {"authorization"}):
        return False
    return bool(
        value["artifact_bytes"] <= 256 * 1024 * 1024
        and value["reserved_bytes"] >= 2 * value["artifact_bytes"] + 64 * 1024 * 1024
        and value["site_limit"] <= 10000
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
    if min(free, min(total, capacity["disk_limit_bytes"]) - used) < required + headroom:
        raise DomainConfigurationError("Tatsächlicher Speicher reicht einschließlich Betriebs- und Artefaktpuffer nicht aus")
    sites = hosted_websites(storage)
    if len(sites) + int(slug not in sites) > capacity["site_limit"]:
        raise DomainConfigurationError("Tatsächliches Kundenwebsite-Limit des Hosting-Servers ist erreicht")


def verify_authorization(capacity, record_sha256):
    from domain_registry import DomainConfigurationError

    if not capacity_descriptor(capacity):
        raise DomainConfigurationError("Produktive Neuübernahme benötigt eine gültige Kapazitätsfreigabe")
    if not isinstance(record_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", record_sha256):
        raise DomainConfigurationError("Eindeutiger vollständiger Domain-Datensatz für die Kapazitätsfreigabe fehlt")
    identifier, proof = capacity["reservation_id"], capacity["authorization"]
    connection = http.client.HTTPSConnection("kunden.bievjucs-websites.de", timeout=15)
    try:
        connection.request("GET", f"/api/hosting-reservations/{identifier}/authorize?proof={proof}&record_sha256={record_sha256}")
        response = connection.getresponse()
        response.read(1024)
        if response.status != 204:
            raise DomainConfigurationError("Die Kapazitätsfreigabe ist nicht mehr aktuell")
    except (OSError, http.client.HTTPException):
        raise DomainConfigurationError("Aktuelle Hosting-Freigabe ist nicht erreichbar") from None
    finally:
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
    if free < headroom or used + headroom > min(total, capacity["disk_limit_bytes"]):
        raise DomainConfigurationError("Verbleibender Betriebspuffer vor der Aktivierung reicht nicht aus")
