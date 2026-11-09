import hashlib
import json
import os
import shutil
import stat
import tarfile
from pathlib import PurePosixPath

from domain_registry import DomainConfigurationError


def file_digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def tree_manifest(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise DomainConfigurationError("Produktives Artefaktverzeichnis fehlt oder ist verknüpft")
    records = {}
    size = 0
    for path in sorted(directory.rglob("*")):
        metadata = path.lstat()
        if stat.S_ISREG(metadata.st_mode):
            size += metadata.st_size
            records[str(path.relative_to(directory))] = file_digest(path)
        elif not stat.S_ISDIR(metadata.st_mode):
            raise DomainConfigurationError("Produktives Artefakt enthält einen ungültigen Dateityp")
        if len(records) > 10000 or size > 256 * 1024 * 1024:
            raise DomainConfigurationError("Produktives Artefakt überschreitet die Dateigrenzen")
    return records


def publication_directories(directory):
    paths = [directory, *(path for path in directory.rglob("*") if path.is_dir())]
    for path in paths:
        metadata = path.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
            raise DomainConfigurationError("Produktive Website benötigt geschützte eigene Verzeichnisse")
    for path in paths:
        path.chmod(0o755)


def archive_manifest(package, members):
    files = {}
    for member in members:
        if member.isfile():
            digest = hashlib.sha256()
            with package.extractfile(member) as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            files[member.name] = digest.hexdigest()
    return files


def extract_archive(archive, destination, artifact, verify_existing=False):
    if archive.stat().st_size > 300 * 1024 * 1024 or file_digest(archive) != artifact["archive_sha256"]:
        raise DomainConfigurationError("Produktives Artefakt hat nicht die freigegebene Prüfsumme")
    with tarfile.open(archive, "r:") as package:
        members = package.getmembers()
        names, size = set(), 0
        for member in members:
            path = PurePosixPath(member.name)
            size += member.size
            if (
                not member.name
                or path.is_absolute()
                or ".." in path.parts
                or str(path) != member.name.rstrip("/")
                or member.name in names
                or not (member.isdir() or member.isfile())
                or len(members) > 10000
                or size > 256 * 1024 * 1024
            ):
                raise DomainConfigurationError("Produktives Archiv enthält unzulässige Pfade, Dateitypen oder Größen")
            names.add(member.name)
        if verify_existing and tree_manifest(destination) != archive_manifest(package, members):
            raise DomainConfigurationError("Bestehende produktive Website-Version stimmt nicht mit dem freigegebenen Archiv überein")
        for member in [] if verify_existing else members:
            target = destination / member.name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            if member.isdir():
                target.mkdir(exist_ok=True, mode=0o755)
            else:
                with package.extractfile(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                    output.flush()
                    os.fsync(output.fileno())
                target.chmod(0o644)
            os.utime(target, (member.mtime, member.mtime))
    metadata = destination / ".website-release.json"
    if metadata.stat().st_size > 4096:
        raise DomainConfigurationError("Produktiver Veröffentlichungsnachweis ist zu groß")
    expected = {key: artifact[key] for key in ["slug", "commit", "sequence", "source_tree"]} | {"version": 1}
    if json.loads(metadata.read_text()) != expected or not (destination / "index.html").stat().st_size:
        raise DomainConfigurationError("Produktives Archiv gehört nicht zur freigegebenen Website-Version")
    files = tree_manifest(destination)
    publication_directories(destination)
    return files
