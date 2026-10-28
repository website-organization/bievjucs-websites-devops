set positional-arguments

prepare-python:
    test -d .venv || python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt

lint-changed:
    .venv/bin/python scripts/lint_changed.py

format-python *files:
    .venv/bin/ruff format "$@"

check-registry:
    .venv/bin/python controller/domain_controller.py check

manual-python file:
    .venv/bin/python "$1"
