#!/usr/bin/env bash
# Run the Java Architecture Explorer unittest suite using Python 3.10+ (standard library only).

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
SRC_DIR="$REPO_ROOT/src"

PYTHON_EXE=""
if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
    PYTHON_EXE="$REPO_ROOT/.venv/bin/python"
else
    for cmd in python3 python; do
        if candidate="$(command -v "$cmd" 2>/dev/null)"; then
            PYTHON_EXE="$candidate"
            break
        fi
    done
fi

if [[ -z "$PYTHON_EXE" ]]; then
    printf 'ERROR: Python 3.10 or newer is required and was not found on PATH.\n' >&2
    exit 1
fi

if ! "$PYTHON_EXE" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
    printf 'ERROR: Python 3.10 or newer is required (found older version at '\''%s'\'').\n' "$PYTHON_EXE" >&2
    exit 1
fi

export PYTHONUTF8=1
if [[ -n "${PYTHONPATH:-}" ]]; then
    export PYTHONPATH="$SRC_DIR:$PYTHONPATH"
else
    export PYTHONPATH="$SRC_DIR"
fi

cd -- "$REPO_ROOT"
if [[ $# -eq 0 ]]; then
    exec "$PYTHON_EXE" -m unittest discover -s tests -p "test_*.py" -v
else
    exec "$PYTHON_EXE" -m unittest "$@"
fi
