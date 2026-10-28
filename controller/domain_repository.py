import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from domain_registry import DomainConfigurationError, parse_registry

repository_url = "https://github.com/website-organization/bievjucs-websites-devops.git"


def git_command(directory, arguments, credential_file):
    helper = Path(__file__).with_name("domain_git_credentials.py")
    settings = [
        ("credential.helper", ""),
        ("credential.helper", "!" + shlex.join([sys.executable, str(helper), str(credential_file)])),
        ("credential.useHttpPath", "true"),
        ("http.followRedirects", "false"),
        ("core.hooksPath", "/dev/null"),
        ("protocol.allow", "never"),
        ("protocol.https.allow", "always"),
    ]
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(Path(directory).parent),
        "LANG": "C.UTF-8",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_COUNT": str(len(settings)),
    }
    for number, (key, value) in enumerate(settings):
        environment[f"GIT_CONFIG_KEY_{number}"] = key
        environment[f"GIT_CONFIG_VALUE_{number}"] = value
    result = subprocess.run(["git", "-C", str(directory), *arguments], env=environment, capture_output=True, timeout=45)
    if result.returncode:
        raise DomainConfigurationError("Domain-Repository ist nicht lesbar oder wurde zurückgesetzt")
    return result.stdout


def repository_snapshot(directory, credential_file, previous=None):
    root = Path(directory)
    if root.is_symlink():
        raise DomainConfigurationError("Domain-Repository darf keine Verknüpfung sein")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o077:
        raise DomainConfigurationError("Domain-Repository benötigt ein privates eigenes Verzeichnis")
    if not (root / "HEAD").exists():
        git_command(root, ["init", "--bare", "--quiet"], credential_file)
    git_command(root, ["fetch", "--quiet", "--no-tags", "--", repository_url, "+refs/heads/main:refs/remotes/domain/main"], credential_file)
    commit = git_command(root, ["rev-parse", "refs/remotes/domain/main"], credential_file).decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise DomainConfigurationError("Domain-Repository hat keinen eindeutigen Hauptbranch")
    if previous:
        if not re.fullmatch(r"[0-9a-f]{40}", previous):
            raise DomainConfigurationError("Vorheriger Domain-Commit ist ungültig")
        git_command(root, ["merge-base", "--is-ancestor", previous, commit], credential_file)
    listing = git_command(root, ["ls-tree", "-r", "-z", commit, "--", "customer-domains"], credential_file)
    entries = []
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        metadata, path = entry.decode().split("\t", 1)
        mode, kind, identifier = metadata.split()
        if kind != "blob" or mode != "100644":
            raise DomainConfigurationError("Domainregister darf nur reguläre JSON-Dateien enthalten")
        size = int(git_command(root, ["cat-file", "-s", identifier], credential_file))
        if size > 4096:
            raise DomainConfigurationError("Domainvorgabe ist zu groß")
        entries.append((path, mode, git_command(root, ["cat-file", "blob", identifier], credential_file)))
    return commit, parse_registry(entries)
