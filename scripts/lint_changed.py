import os
import re
import subprocess
from pathlib import Path

import yaml


def git_files(*arguments):
    return set(subprocess.check_output(["git", *arguments]).decode().strip("\0").split("\0")) - {""}


def main():
    paths = git_files("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for name in sorted(paths):
        path = Path(name)
        if not path.is_file():
            continue
        lines = path.read_text().splitlines()
        if len(lines) > 150 or any(len(line) > 150 for line in lines):
            raise SystemExit("Dateigrenze verletzt: " + name)
        if path.suffix in {".yaml", ".yml"}:
            list(yaml.safe_load_all(path.read_text()))
    changed = git_files("ls-files", "-z", "--others", "--exclude-standard") | git_files("diff", "HEAD", "--name-only", "-z", "--diff-filter=ACMR")
    base = os.environ.get("LINT_BASE_SHA")
    if base:
        if not re.fullmatch(r"[0-9a-f]{40}", base):
            raise SystemExit("Gültige Lint-Basis erforderlich")
        changed |= paths if set(base) == {"0"} else git_files("diff", base, "HEAD", "--name-only", "-z", "--diff-filter=ACMR")
    if changed & {"requirements.txt", "pyproject.toml"}:
        changed |= {name for name in paths if name.endswith(".py")}
    python = [name for name in sorted(changed) if name.endswith(".py") and Path(name).is_file()]
    if python:
        subprocess.run([".venv/bin/ruff", "check", *python], check=True)
        subprocess.run([".venv/bin/ruff", "format", "--check", *python], check=True)


if __name__ == "__main__":
    main()
