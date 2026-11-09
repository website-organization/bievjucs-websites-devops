import hashlib
import json
import re

from artifact_record import artifact_descriptor
from hosting_capacity import capacity_descriptor


class DomainConfigurationError(RuntimeError):
    pass


def canonical_record(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def record_digest(record):
    return hashlib.sha256(canonical_record(record).encode()).hexdigest()


def record_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DomainConfigurationError("Domainvorgabe enthält doppelte JSON-Felder")
        result[key] = value
    return result


def valid_hostname(hostname):
    if not isinstance(hostname, str) or hostname != hostname.lower() or len(hostname) > 253:
        return False
    labels = hostname.split(".")
    return bool(
        len(labels) >= 2
        and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
        and re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1])
        and labels[-1] not in {"localhost", "local", "internal", "invalid", "test", "example", "onion"}
        and hostname != "bievjucs-websites.de"
        and (
            not hostname.endswith(".bievjucs-websites.de")
            or hostname in {"live-target-mock-site-01.bievjucs-websites.de", "live-target-mock-site-02.bievjucs-websites.de"}
        )
    )


def parse_registry(entries):
    records, hosts, names = {}, set(), set()
    for path, mode, content in entries:
        matched = re.fullmatch(r"customer-domains/([0-9a-f]{64})\.json", path)
        if not matched or mode != "100644" or len(content) > 4096:
            raise DomainConfigurationError("Domainregister enthält einen ungültigen Dateipfad oder Dateityp")
        try:
            record = json.loads(content, object_pairs_hook=record_object)
        except (ValueError, UnicodeError):
            raise DomainConfigurationError("Domainregister enthält ungültiges JSON") from None
        fields = {"version", "generation", "hostname", "enabled"}
        if isinstance(record, dict) and record.get("version") in {2, 3}:
            fields |= {"artifact"}
        if isinstance(record, dict) and record.get("version") == 3:
            fields |= {"server_id", "capacity"}
        if (
            not isinstance(record, dict)
            or set(record) != fields
            or type(record["version"]) is not int
            or record["version"] not in {1, 2, 3}
            or type(record["generation"]) is not int
            or not 1 <= record["generation"] <= 9223372036854775807
            or type(record["enabled"]) is not bool
            or not valid_hostname(record["hostname"])
        ):
            raise DomainConfigurationError("Domainregister enthält eine ungültige oder nicht unterstützte Vorgabe")
        if record["version"] in {2, 3} and (
            record["enabled"] and not artifact_descriptor(record["artifact"]) or not record["enabled"] and record["artifact"] is not None
        ):
            raise DomainConfigurationError("Domainregister benötigt genau das freigegebene produktive Artefakt")
        if record["version"] == 3 and (
            not isinstance(record["server_id"], str)
            or not re.fullmatch(r"server[1-9][0-9]{0,25}", record["server_id"])
            or (not capacity_descriptor(record["capacity"]) if record["enabled"] else record["capacity"] is not None)
            or record["enabled"]
            and record["capacity"]["generation"] != record["generation"]
        ):
            raise DomainConfigurationError("Domainregister enthält keine eindeutige Serverbindung und Kapazitätsfreigabe")
        owner = matched[1]
        name = "customer-" + owner[:40]
        if owner in records or name in names or record["enabled"] and record["hostname"] in hosts:
            raise DomainConfigurationError("Domainregister enthält mehrdeutige Domainzuordnungen")
        records[owner] = record
        names.add(name)
        if record["enabled"]:
            hosts.add(record["hostname"])
    return records


def domain_ingress(owner, record):
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "Ingress",
        "metadata": {
            "name": "customer-" + owner[:40],
            "namespace": "website-static",
            "labels": {"website-project.io/managed-by": "domain-controller"},
            "annotations": {
                "website-project.io/owner": owner,
                "website-project.io/generation": str(record["generation"]),
                "website-project.io/record-sha256": record_digest(record),
                "traefik.ingress.kubernetes.io/router.entrypoints": "websecure",
                "traefik.ingress.kubernetes.io/router.priority": "20",
                "traefik.ingress.kubernetes.io/router.tls.certresolver": "le",
            },
        },
        "spec": {
            "ingressClassName": "traefik",
            "tls": [{"hosts": [record["hostname"]]}],
            "rules": [
                {
                    "host": record["hostname"],
                    "http": {
                        "paths": [
                            {
                                "path": "/",
                                "pathType": "Prefix",
                                "backend": {"service": {"name": "static-websites", "port": {"number": 80}}},
                            }
                        ]
                    },
                }
            ],
        },
    }
