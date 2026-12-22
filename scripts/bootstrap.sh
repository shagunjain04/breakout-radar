#!/usr/bin/env bash
# Creates a virtual environment with Python 3.11 or newer and installs the pinned development tools.
# A virtual environment avoids the "externally-managed-environment" error from system Pythons.
# Usage: scripts/bootstrap.sh [venv-dir]
set -euo pipefail

venv="${1:-.venv}"

if command -v uv >/dev/null 2>&1; then
  echo "Creating ${venv} with uv and Python 3.13."
  uv venv --quiet --python 3.13 "${venv}"
  uv pip install --quiet --python "${venv}/bin/python" --requirement requirements-dev.txt
  exit 0
fi

for candidate in python3.14 python3.13 python3.12 python3.11 python3; do
  if command -v "${candidate}" >/dev/null 2>&1 &&
    "${candidate}" -c "import sys; raise SystemExit(sys.version_info < (3, 11))" 2>/dev/null; then
    echo "Creating ${venv} with $("${candidate}" --version)."
    if ! "${candidate}" -m venv "${venv}"; then
      echo "Could not create ${venv}. On Debian or Ubuntu, install the python3-venv package first." >&2
      exit 1
    fi
    "${venv}/bin/python" -m pip install --quiet --upgrade pip
    "${venv}/bin/python" -m pip install --quiet --requirement requirements-dev.txt
    exit 0
  fi
done

cat >&2 <<'MESSAGE'
No Python 3.11 or newer was found. Install one of these, then run `make setup` again.
  uv, which downloads Python for you: https://docs.astral.sh/uv/
  Python from https://www.python.org/downloads/
  On a Mac with Homebrew: brew install python@3.13
MESSAGE
exit 1
