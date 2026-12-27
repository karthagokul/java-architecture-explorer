#!/usr/bin/env bash
# Launch Java Architecture Explorer using the project-local .venv on Linux.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
VENV_PYTHON="$REPO_ROOT/.venv/bin/python"

if [[ ! -x "$VENV_PYTHON" ]]; then
    printf 'ERROR: Project-local Python virtual environment not found at '\''%s'\''.\n' "$VENV_PYTHON" >&2
    printf 'Run bootstrap first (this script will not install packages silently):\n' >&2
    printf '  bash scripts/bootstrap.sh\n' >&2
    exit 1
fi

export PYTHONUTF8=1
exec "$VENV_PYTHON" -m java_architecture_explorer.app "$@"
