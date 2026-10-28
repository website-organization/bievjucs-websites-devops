import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from artifact_record import artifact_descriptor
from domain_registry import DomainConfigurationError
from production_archive import extract_archive, tree_manifest


def owned_directory(path, mode=0o755):
    if path.is_symlink():
        raise DomainConfigurationError("Produktiver Speicher darf keine Verknüpfungen enthalten")
    path.mkdir(mode=mode, exist_ok=True)
    metadata = path.stat()
    if not path.is_dir() or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
        raise DomainConfigurationError("Produktiver Speicher benötigt geschützte eigene Verzeichnisse")
    return path


def saved_artifact(path, artifact, release):
    if path.is_symlink():
        raise DomainConfigurationError("Artefaktnachweis darf keine Verknüpfung sein")
    if not path.exists():
        return False
    metadata = path.stat()
    if not path.is_file() or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077 or metadata.st_size > 4 * 1024 * 1024:
        raise DomainConfigurationError("Artefaktnachweis hat ungültige Rechte oder Größe")
    value = json.loads(path.read_text())
    if value.get("artifact") != artifact:
        raise DomainConfigurationError("Installierte produktive Website-Version wurde verändert")
    if not release.exists() and not release.is_symlink():
        return False
    if value.get("files") != tree_manifest(release):
        raise DomainConfigurationError("Installierte produktive Website-Version wurde verändert")
    return True


def receive_artifact(artifact, storage, state):
    if not artifact_descriptor(artifact):
        raise DomainConfigurationError("Vollständiger produktiver Artefaktnachweis erforderlich")
    root = owned_directory(Path(storage))
    site = owned_directory(root / artifact["slug"])
    releases = owned_directory(site / "releases")
    name = f"{artifact['sequence']:012d}-{artifact['commit']}"
    release = releases / name
    manifests = owned_directory(Path(state) / "artifacts", 0o700)
    manifest = manifests / (artifact["slug"] + "-" + name + ".json")
    if saved_artifact(manifest, artifact, release):
        return
    incoming = owned_directory(root / ".incoming", 0o700)
    with TemporaryDirectory(prefix="artifact-", dir=incoming) as temporary:
        working = Path(temporary)
        archive = working / "release.tar"
        credentials = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/run/website-domains"))
        configuration = os.environ.get("DOMAIN_EXPORT_SSH_CONFIG", "/etc/website-domains/preview-export.conf")
        command = ["sftp", "-F", configuration, "-i", str(credentials / "preview-export-key"), "-b", "-", "dashboard-preview-export"]
        remote = f"/artifacts/{artifact['slug']}/{name}.tar"
        result = subprocess.run(command, input=f'get "{remote}" "{archive}"\n', text=True, capture_output=True, timeout=90)
        if result.returncode:
            raise DomainConfigurationError("Freigegebenes Artefakt konnte nicht per gepinntem SFTP übernommen werden")
        extracted = working / "release"
        extracted.mkdir(mode=0o755)
        files = extract_archive(archive, extracted, artifact)
        if release.exists() or release.is_symlink():
            if tree_manifest(release) != files:
                raise DomainConfigurationError("Bestehende produktive Website-Version darf nicht überschrieben werden")
        else:
            os.replace(extracted, release)
            descriptor = os.open(releases, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        temporary_manifest = manifests / (".next-" + manifest.name)
        with temporary_manifest.open("w") as output:
            json.dump({"artifact": artifact, "files": files}, output, sort_keys=True)
            output.flush()
            os.fchmod(output.fileno(), 0o600)
            os.fsync(output.fileno())
        os.replace(temporary_manifest, manifest)
