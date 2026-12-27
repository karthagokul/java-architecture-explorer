#!/usr/bin/env bash
# Run the Java Architecture Explorer pytest suite using the project-local .venv on Linux.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
VENV_PYTHON="$REPO_ROOT/.venv/bin/python"

if [[ ! -x "$VENV_PYTHON" ]]; then
    printf 'ERROR: Project-local Python virtual environment not found at '\''%s'\''.\n' "$VENV_PYTHON" >&2
    printf 'Run bootstrap first before executing tests:\n' >&2
    printf '  bash scripts/bootstrap.sh\n' >&2
    exit 1
fi

export PYTHONUTF8=1
cd -- "$REPO_ROOT"
exec "$VENV_PYTHON" -m pytest "$@"
