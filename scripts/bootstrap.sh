#!/usr/bin/env bash
# Bootstrap the project-local Python .venv and run the shared setup engine on Linux.
# Never modifies global PATH, JAVA_HOME, MAVEN_HOME, shell profiles, or global Python packages.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="$REPO_ROOT/.venv"
VENV_PYTHON="$VENV_DIR/bin/python"
LOCKFILE="$REPO_ROOT/requirements.lock"
STATE_FILE="$VENV_DIR/.jae_bootstrap_state.json"

PYTHON_PATH=""
WHEELHOUSE="${JAE_WHEELHOUSE:-}"
OFFLINE=0
ASSUME_YES=0
FORCE_REINSTALL=0
CHECK_ONLY=0

log_info() {
    printf '[bootstrap] %s\n' "$1"
}

log_warn() {
    printf '[bootstrap] WARNING: %s\n' "$1" >&2
}

log_err() {
    printf '[bootstrap] ERROR: %s\n' "$1" >&2
}

usage() {
    cat <<'EOF'
Usage: bash scripts/bootstrap.sh [OPTIONS]

Options:
  --python <path>       Explicit path to a supported Python 3.10-3.12 interpreter
  --wheelhouse <dir>    Local directory containing wheels for offline installation
  --offline             Do not access the network; require local wheelhouse if installing
  --yes                 Approve creating .venv and installing pinned packages non-interactively
  --force-reinstall     Force reinstallation of pinned dependencies into .venv
  --check-only          Validate existing .venv and dependencies without modifying anything
  -h, --help            Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --python)
            [[ $# -ge 2 ]] || { log_err "--python requires a path argument"; exit 2; }
            PYTHON_PATH="$2"
            shift 2
            ;;
        --wheelhouse)
            [[ $# -ge 2 ]] || { log_err "--wheelhouse requires a directory argument"; exit 2; }
            WHEELHOUSE="$2"
            shift 2
            ;;
        --offline)
            OFFLINE=1
            shift
            ;;
        --yes|-y)
            ASSUME_YES=1
            shift
            ;;
        --force-reinstall)
            FORCE_REINSTALL=1
            shift
            ;;
        --check-only)
            CHECK_ONLY=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            log_err "Unknown option: $1"
            usage
            exit 2
            ;;
    esac
done

check_platform() {
    local os_name arch_name
    os_name="$(uname -s)"
    arch_name="$(uname -m)"
    if [[ "$os_name" != "Linux" ]]; then
        log_err "bootstrap.sh is intended for Linux (detected '$os_name'). On Windows, run: .\\scripts\\bootstrap.ps1"
        return 1
    fi
    if [[ "$arch_name" != "x86_64" && "$arch_name" != "amd64" ]]; then
        log_err "Unsupported CPU architecture '$arch_name'. Supported Linux architecture: x86_64."
        return 1
    fi
    return 0
}

probe_python() {
    local candidate="$1"
    [[ -x "$candidate" ]] || return 1
    "$candidate" -I -c '
import sys
major, minor, micro = sys.version_info[:3]
supported = 1 if (major == 3 and 10 <= minor < 13) else 0
has_venv = 1
has_ensurepip = 1
try:
    import venv  # noqa: F401
except Exception:
    has_venv = 0
try:
    import ensurepip  # noqa: F401
except Exception:
    has_ensurepip = 0
print(f"{sys.executable}|{major}.{minor}.{micro}|{supported}|{has_venv}|{has_ensurepip}")
' 2>/dev/null
}

print_missing_python_guidance() {
    cat >&2 <<'EOF'

ERROR: No supported Python installation (Python 3.10 to 3.12, recommended 3.12) with venv support was found.

Install Python 3.10-3.12 and venv support using your Linux distribution package manager:
  Debian / Ubuntu:
    sudo apt-get update && sudo apt-get install -y python3 python3-venv
  RHEL 9 / Rocky 9 / Fedora:
    sudo dnf install -y python3

After installing Python, re-run bootstrap from this repository:
  bash scripts/bootstrap.sh
Or specify the interpreter explicitly:
  bash scripts/bootstrap.sh --python /path/to/python3.12

EOF
}

print_missing_venv_guidance() {
    local exe="$1"
    local ver="$2"
    cat >&2 <<EOF

ERROR: Python $ver ($exe) is installed, but its standard-library 'venv' or 'ensurepip' module is missing.

Install the distro venv package (requires administrator privileges; this script never runs sudo automatically):
  Debian / Ubuntu:
    sudo apt-get update && sudo apt-get install -y python3-venv python${ver%.*}-venv
  RHEL 9 / Rocky 9 / Fedora:
    sudo dnf install -y python3

Then re-run:
  bash scripts/bootstrap.sh

EOF
}

request_consent() {
    local title="$1"
    shift
    if [[ "$ASSUME_YES" -eq 1 ]]; then
        return 0
    fi
    printf '\n%s\n' "$title"
    local line
    for line in "$@"; do
        printf '  %s\n' "$line"
    done
    if [[ ! -t 0 ]]; then
        log_warn "Non-interactive input detected without --yes. Aborting without changes."
        return 1
    fi
    local reply
    read -r -p "Proceed? [y/N] " reply
    [[ "$reply" =~ ^[Yy]([Ee][Ss])?$ ]]
}

compute_lock_sha256() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$LOCKFILE" | awk '{print $1}'
    else
        "$1" -c 'import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$LOCKFILE"
    fi
}

venv_deps_healthy() {
    local py_exe="$1"
    local expected_hash="$2"
    [[ -x "$py_exe" && -f "$STATE_FILE" ]] || return 1
    "$py_exe" -c '
import json, pathlib, sys
state = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
if state.get("lockfile_sha256") != sys.argv[2]:
    raise SystemExit(1)
import PySide6, PySide6.QtWebEngineWidgets, networkx, defusedxml, pytest, java_architecture_explorer
' "$STATE_FILE" "$expected_hash" >/dev/null 2>&1
}

# --- Main Bootstrap Flow ---

log_info "Repository root: $REPO_ROOT"

if ! check_platform; then
    exit 2
fi

if [[ ! -f "$LOCKFILE" ]]; then
    log_err "Missing pinned dependency lockfile: $LOCKFILE"
    exit 3
fi

SELECTED_PYTHON=""
SELECTED_VERSION=""
MISSING_VENV_EXE=""
MISSING_VENV_VER=""

# Step 1: Discover supported Python (prefer existing valid .venv if --python omitted)
if [[ -z "$PYTHON_PATH" && -x "$VENV_PYTHON" ]]; then
    if probe_out="$(probe_python "$VENV_PYTHON")"; then
        IFS='|' read -r p_exe p_ver p_sup p_venv p_epip <<< "$probe_out"
        if [[ "$p_sup" == "1" ]]; then
            SELECTED_PYTHON="$p_exe"
            SELECTED_VERSION="$p_ver"
            log_info "Found existing project-local .venv (Python $SELECTED_VERSION)."
        fi
    fi
fi

if [[ -z "$SELECTED_PYTHON" ]]; then
    if [[ -n "$PYTHON_PATH" ]]; then
        if [[ ! -x "$PYTHON_PATH" ]]; then
            log_err "Specified --python executable does not exist or is not executable: $PYTHON_PATH"
            exit 10
        fi
        if ! probe_out="$(probe_python "$PYTHON_PATH")"; then
            log_err "Specified --python is not a runnable Python interpreter: $PYTHON_PATH"
            exit 10
        fi
        IFS='|' read -r p_exe p_ver p_sup p_venv p_epip <<< "$probe_out"
        if [[ "$p_sup" != "1" ]]; then
            log_err "Specified Python $p_ver ($p_exe) is unsupported. Required: Python 3.10 to 3.12 (>=3.10,<3.13)."
            exit 10
        fi
        if [[ "$p_venv" != "1" || "$p_epip" != "1" ]]; then
            print_missing_venv_guidance "$p_exe" "$p_ver"
            exit 10
        fi
        SELECTED_PYTHON="$p_exe"
        SELECTED_VERSION="$p_ver"
    else
        for cmd in python3.12 python3.11 python3.10 python3 python; do
            if candidate_path="$(command -v "$cmd" 2>/dev/null)"; then
                if probe_out="$(probe_python "$candidate_path")"; then
                    IFS='|' read -r p_exe p_ver p_sup p_venv p_epip <<< "$probe_out"
                    if [[ "$p_sup" == "1" ]]; then
                        if [[ "$p_venv" == "1" && "$p_epip" == "1" ]]; then
                            SELECTED_PYTHON="$p_exe"
                            SELECTED_VERSION="$p_ver"
                            break
                        elif [[ -z "$MISSING_VENV_EXE" ]]; then
                            MISSING_VENV_EXE="$p_exe"
                            MISSING_VENV_VER="$p_ver"
                        fi
                    fi
                fi
            fi
        done

        if [[ -z "$SELECTED_PYTHON" ]]; then
            if [[ -n "$MISSING_VENV_EXE" ]]; then
                print_missing_venv_guidance "$MISSING_VENV_EXE" "$MISSING_VENV_VER"
            else
                print_missing_python_guidance
            fi
            exit 10
        fi
    fi
    log_info "Selected Python $SELECTED_VERSION: $SELECTED_PYTHON"
fi

LOCK_HASH="$(compute_lock_sha256 "$SELECTED_PYTHON")"

# Step 2: Create or validate .venv
NEED_VENV_CREATE=1
if [[ -x "$VENV_PYTHON" ]]; then
    if probe_out="$(probe_python "$VENV_PYTHON")"; then
        IFS='|' read -r _ _ v_sup _ _ <<< "$probe_out"
        if [[ "$v_sup" == "1" ]]; then
            NEED_VENV_CREATE=0
        else
            log_warn "Existing .venv uses an unsupported Python version and must be recreated."
        fi
    else
        log_warn "Existing .venv is broken and must be recreated."
    fi
fi

if [[ "$NEED_VENV_CREATE" -eq 1 ]]; then
    if [[ "$CHECK_ONLY" -eq 1 ]]; then
        log_err "Check-only mode: project-local .venv is missing or invalid at '$VENV_DIR'."
        exit 12
    fi
    if ! request_consent "Create project-local Python virtual environment?" \
        "Interpreter : $SELECTED_PYTHON (Python $SELECTED_VERSION)" \
        "Target .venv: $VENV_DIR" \
        "Scope       : Project-local only; no global Python packages or PATH/JAVA_HOME/MAVEN_HOME changes."; then
        log_info "Cancelled by user before creating .venv."
        exit 11
    fi
    if [[ -e "$VENV_DIR" ]]; then
        log_info "Removing broken .venv at $VENV_DIR..."
        rm -rf "$VENV_DIR"
    fi
    log_info "Creating project-local .venv at $VENV_DIR..."
    if ! "$SELECTED_PYTHON" -m venv "$VENV_DIR"; then
        log_err "Failed to create .venv using '$SELECTED_PYTHON'."
        exit 13
    fi
fi

# Step 3: Install or repair pinned Python dependencies into .venv only
DEPS_HEALTHY=0
if [[ "$FORCE_REINSTALL" -eq 0 ]] && venv_deps_healthy "$VENV_PYTHON" "$LOCK_HASH"; then
    DEPS_HEALTHY=1
fi

if [[ "$DEPS_HEALTHY" -eq 1 ]]; then
    log_info "Pinned Python dependencies in .venv are already valid and up-to-date."
else
    if [[ "$CHECK_ONLY" -eq 1 ]]; then
        log_err "Check-only mode: pinned Python dependencies are missing or out-of-date in '$VENV_DIR'."
        exit 14
    fi
    if [[ -n "$WHEELHOUSE" && ! -d "$WHEELHOUSE" ]]; then
        log_err "Specified wheelhouse directory does not exist: $WHEELHOUSE"
        exit 15
    fi
    if [[ "$OFFLINE" -eq 1 && -z "$WHEELHOUSE" ]]; then
        log_err "Offline mode requested, but pinned Python packages are not installed in .venv and no --wheelhouse (or JAE_WHEELHOUSE) was provided."
        printf 'Provide a local wheelhouse directory containing the packages from requirements.lock:\n' >&2
        printf '  bash scripts/bootstrap.sh --offline --wheelhouse /path/to/wheelhouse\n' >&2
        printf 'Or re-run with network access enabled:\n' >&2
        printf '  bash scripts/bootstrap.sh\n' >&2
        exit 15
    fi

    if [[ -n "$WHEELHOUSE" ]]; then
        SOURCE_DESC="Offline local wheelhouse ($WHEELHOUSE)"
    else
        SOURCE_DESC="PyPI (https://pypi.org/simple/) using pinned versions in requirements.lock"
    fi

    if ! request_consent "Install pinned Python dependencies into project-local .venv?" \
        "Target .venv : $VENV_DIR" \
        "Lockfile     : $LOCKFILE (SHA256: ${LOCK_HASH:0:16}...)" \
        "Source       : $SOURCE_DESC" \
        "Scope        : Installs strictly into .venv via .venv/bin/python -m pip; global environment untouched."; then
        log_info "Cancelled by user before installing Python dependencies."
        exit 11
    fi

    export PYTHONUTF8=1
    export PIP_DISABLE_PIP_VERSION_CHECK=1

    PIP_ARGS=(-m pip install --no-deps)
    if [[ -n "$WHEELHOUSE" ]]; then
        PIP_ARGS+=(--no-index --find-links "$WHEELHOUSE")
    fi
    PIP_ARGS+=(-r "$LOCKFILE")

    log_info "Installing pinned packages into .venv..."
    if ! "$VENV_PYTHON" "${PIP_ARGS[@]}"; then
        log_err "Failed to install pinned dependencies from $LOCKFILE into .venv."
        exit 16
    fi

    log_info "Installing java-architecture-explorer package (editable) into .venv..."
    EDITABLE_ARGS=(-m pip install --no-build-isolation --no-deps)
    if [[ -n "$WHEELHOUSE" || "$OFFLINE" -eq 1 ]]; then
        EDITABLE_ARGS+=(--no-index)
    fi
    EDITABLE_ARGS+=(-e "$REPO_ROOT")
    if ! "$VENV_PYTHON" "${EDITABLE_ARGS[@]}"; then
        log_err "Failed to install local project package in editable mode into .venv."
        exit 17
    fi
fi

# Step 4: Invoke the shared Python setup/configuration engine
log_info "Running shared Python setup engine..."
SETUP_ARGS=(-m java_architecture_explorer.setup --repo-root "$REPO_ROOT")
if [[ "$OFFLINE" -eq 1 ]]; then
    SETUP_ARGS+=(--offline)
fi
if [[ "$ASSUME_YES" -eq 1 ]]; then
    SETUP_ARGS+=(--yes)
fi

export PYTHONUTF8=1
exec "$VENV_PYTHON" "${SETUP_ARGS[@]}"
