import json
import os
import re
import shutil
from pathlib import Path

from artifact_record import artifact_descriptor
from domain_registry import DomainConfigurationError
from production_transfer import saved_artifact

mock_hosts = {f"live-target-mock-site-{number}.bievjucs-websites.de": f"target-mock-site-{number}" for number in ("01", "02", "03")}


def protected_directory(path):
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o022:
        raise DomainConfigurationError("Mock-Bereinigung benötigt geschützten eigenen Speicher")


def retire_mock_site(storage, state, slug):
    if slug not in mock_hosts.values():
        raise DomainConfigurationError("Nur die drei festen Mock-Produktivwebsites dürfen zurückgesetzt werden")
    root, manifests = Path(storage), Path(state) / "artifacts"
    protected_directory(root)
    site = root / slug
    if site.is_symlink() or manifests.is_symlink():
        raise DomainConfigurationError("Mock-Speicher und Nachweise dürfen keine Verknüpfungen sein")
    known = {}
    if manifests.exists():
        protected_directory(manifests)
        for path in manifests.glob(slug + "-*.json"):
            matched = re.fullmatch(re.escape(slug) + r"-([0-9]{12})-([a-f0-9]{40})\.json", path.name)
            if (
                not matched
                or path.is_symlink()
                or not path.is_file()
                or path.stat().st_uid != os.geteuid()
                or path.stat().st_mode & 0o077
                or path.stat().st_size > 4 * 1024 * 1024
            ):
                raise DomainConfigurationError("Mock-Artefaktnachweis ist nicht eindeutig zugeordnet")
            value = json.loads(path.read_text())
            artifact = value.get("artifact")
            if not artifact_descriptor(artifact) or (artifact["slug"], artifact["sequence"], artifact["commit"]) != (
                slug,
                int(matched[1]),
                matched[2],
            ):
                raise DomainConfigurationError("Mock-Artefaktnachweis gehört zu einer fremden Veröffentlichung")
            known[f"{matched[1]}-{matched[2]}"] = (path, artifact)
    releases = site / "releases"
    if site.exists():
        protected_directory(site)
        if {path.name for path in site.iterdir()} != {"releases"}:
            raise DomainConfigurationError("Mock-Website enthält fremde Einträge")
        protected_directory(releases)
        for release in releases.iterdir():
            if release.name not in known:
                raise DomainConfigurationError("Mock-Website enthält eine Veröffentlichung ohne eigenen Nachweis")
            path, artifact = known[release.name]
            if not saved_artifact(path, artifact, release):
                raise DomainConfigurationError("Mock-Veröffentlichung konnte nicht unverändert bestätigt werden")
    retiring = root / ".retiring-mocks"
    if retiring.is_symlink():
        raise DomainConfigurationError("Mock-Bereinigungsverzeichnis darf keine Verknüpfung sein")
    retiring.mkdir(mode=0o700, exist_ok=True)
    protected_directory(retiring)
    for name, (path, _) in known.items():
        release = releases / name
        removed = retiring / (slug + "-" + name)
        if removed.is_symlink() or removed.exists() and not removed.is_dir():
            raise DomainConfigurationError("Mock-Bereinigungspfad ist ungültig")
        if release.exists():
            if removed.exists():
                raise DomainConfigurationError("Mock-Bereinigung besitzt widersprüchliche Versionen")
            os.replace(release, removed)
        if removed.exists():
            shutil.rmtree(removed)
        path.unlink()
    if site.exists():
        releases.rmdir()
        site.rmdir()


def retire_disabled_mocks(records, storage, state):
    active = {record["artifact"]["slug"] for record in records.values() if record["enabled"] and record.get("artifact")}
    retired = set()
    for record in records.values():
        slug = mock_hosts.get(record["hostname"])
        if slug and not record["enabled"] and slug not in active and slug not in retired:
            retire_mock_site(storage, state, slug)
            retired.add(slug)
