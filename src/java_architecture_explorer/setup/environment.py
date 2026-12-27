"""Shared environment validation and readiness reporting for bootstrap and GUI."""

from __future__ import annotations

import dataclasses
import datetime
import hashlib
import importlib
import importlib.metadata
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

MIN_PYTHON = (3, 10)
MAX_PYTHON_EXCLUSIVE = (3, 13)
SUPPORTED_SYSTEMS = {"Windows", "Linux"}
SUPPORTED_MACHINES = {"x86_64", "AMD64"}

REQUIRED_MODULES: tuple[tuple[str, str], ...] = (
    ("PySide6", "PySide6"),
    ("PySide6.QtWebEngineWidgets", "PySide6-Addons"),
    ("networkx", "networkx"),
    ("defusedxml", "defusedxml"),
    ("pytest", "pytest"),
    ("java_architecture_explorer", "java-architecture-explorer"),
)


@dataclasses.dataclass(frozen=True)
class ImportCheckResult:
    """Result of verifying an individual Python dependency import."""

    module_name: str
    distribution_name: str
    ok: bool
    version: str | None = None
    error: str | None = None


@dataclasses.dataclass(frozen=True)
class EnvironmentReadiness:
    """Structured readiness report emitted by the shared setup engine."""

    repo_root: str
    os_name: str
    architecture: str
    platform_supported: bool
    python_executable: str
    python_version: str
    python_supported: bool
    in_project_venv: bool
    lockfile_path: str
    lockfile_sha256: str | None
    import_checks: tuple[ImportCheckResult, ...]
    readiness_state: str  # "ready_static_only", "ready_full", "blocked"
    diagnostics: tuple[str, ...]
    next_commands: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        """Serialize readiness report into JSON-compatible dictionary."""
        return {
            "repo_root": self.repo_root,
            "os_name": self.os_name,
            "architecture": self.architecture,
            "platform_supported": self.platform_supported,
            "python_executable": self.python_executable,
            "python_version": self.python_version,
            "python_supported": self.python_supported,
            "in_project_venv": self.in_project_venv,
            "lockfile_path": self.lockfile_path,
            "lockfile_sha256": self.lockfile_sha256,
            "import_checks": [dataclasses.asdict(item) for item in self.import_checks],
            "readiness_state": self.readiness_state,
            "diagnostics": list(self.diagnostics),
            "next_commands": dict(self.next_commands),
        }


def compute_file_sha256(file_path: Path) -> str | None:
    """Compute SHA-256 hex digest of a file, or return None if missing."""
    if not file_path.is_file():
        return None
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_python_version_supported(version_info: tuple[int, int, int] | Any) -> bool:
    """Return True when the Python version is within >=3.10,<3.13."""
    major_minor = (int(version_info[0]), int(version_info[1]))
    return MIN_PYTHON <= major_minor < MAX_PYTHON_EXCLUSIVE


def is_platform_supported(os_name: str, architecture: str) -> bool:
    """Return True when the OS and CPU architecture match the support matrix."""
    return os_name in SUPPORTED_SYSTEMS and architecture in SUPPORTED_MACHINES


def is_running_in_project_venv(repo_root: Path, executable: Path | None = None) -> bool:
    """Check whether the active Python interpreter lives inside <repo_root>/.venv."""
    venv_dir = (repo_root / ".venv").resolve()
    # Compare resolved paths and also sys.prefix to handle Windows symlinks/junctions
    prefix_path = Path(sys.prefix).resolve()
    if prefix_path == venv_dir:
        return True
    exe_path = (executable or Path(sys.executable)).resolve()
    try:
        exe_path.relative_to(venv_dir)
        return True
    except ValueError:
        return False


def check_required_imports(
    modules: tuple[tuple[str, str], ...] = REQUIRED_MODULES,
) -> tuple[ImportCheckResult, ...]:
    """Verify that required Python packages import cleanly in the active interpreter."""
    results: list[ImportCheckResult] = []
    for module_name, dist_name in modules:
        try:
            importlib.import_module(module_name)
            try:
                version = importlib.metadata.version(dist_name)
            except importlib.metadata.PackageNotFoundError:
                version = None
            results.append(
                ImportCheckResult(
                    module_name=module_name,
                    distribution_name=dist_name,
                    ok=True,
                    version=version,
                )
            )
        except Exception as exc:  # pragma: no cover - verified with custom module list in tests
            results.append(
                ImportCheckResult(
                    module_name=module_name,
                    distribution_name=dist_name,
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
    return tuple(results)


def linux_gui_remediation_hint(error_text: str) -> str | None:
    """Return distro-appropriate Linux Qt/WebEngine guidance when a GUI library fails to load."""
    lowered = error_text.lower()
    markers = ("libgl", "libegl", "libxkbcommon", "libxcb", "libnss3", "libdbus", "libasound")
    if any(marker in lowered for marker in markers):
        return (
            "Missing Linux system GUI/Qt WebEngine libraries detected. "
            "On Debian/Ubuntu install: sudo apt-get install -y libgl1 libegl1 libxkbcommon-x11-0 "
            "libdbus-1-3 libnss3 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 "
            "libxcb-xinerama0 libfontconfig1 libasound2t64 (or libasound2). "
            "On RHEL 9/Rocky 9/Fedora install: sudo dnf install -y mesa-libGL mesa-libEGL "
            "libxkbcommon-x11 dbus-libs nss xcb-util-cursor xcb-util-wm xcb-util-keysyms "
            "fontconfig alsa-lib."
        )
    return None


def evaluate_environment(
    repo_root: Path,
    modules: tuple[tuple[str, str], ...] = REQUIRED_MODULES,
) -> EnvironmentReadiness:
    """Inspect platform, project-local .venv, lockfile, and required Python imports."""
    resolved_root = repo_root.resolve()
    os_name = platform.system()
    architecture = platform.machine()
    plat_ok = is_platform_supported(os_name, architecture)

    py_ver_tuple = (sys.version_info.major, sys.version_info.minor, sys.version_info.micro)
    py_ver_str = f"{py_ver_tuple[0]}.{py_ver_tuple[1]}.{py_ver_tuple[2]}"
    py_ok = is_python_version_supported(py_ver_tuple)
    in_venv = is_running_in_project_venv(resolved_root)

    lockfile = resolved_root / "requirements.lock"
    lock_sha = compute_file_sha256(lockfile)

    import_results = check_required_imports(modules)
    diagnostics: list[str] = []

    if not plat_ok:
        diagnostics.append(
            f"Unsupported platform '{os_name} {architecture}'. "
            "Supported targets: Windows x86_64 (AMD64) and Linux x86_64."
        )
    if not py_ok:
        diagnostics.append(
            f"Unsupported Python version {py_ver_str}. Required: Python 3.10 to 3.12 (>=3.10,<3.13)."
        )
    if not in_venv:
        diagnostics.append(
            f"Active interpreter ({sys.executable}) is not inside the project-local .venv "
            f"({resolved_root / '.venv'}). Run the platform bootstrap script."
        )
    if lock_sha is None:
        diagnostics.append(f"Pinned dependency lockfile missing: {lockfile}")

    for item in import_results:
        if not item.ok:
            diagnostics.append(
                f"Failed to import '{item.module_name}' ({item.distribution_name}): {item.error}"
            )
            if os_name == "Linux" and item.error:
                hint = linux_gui_remediation_hint(item.error)
                if hint and hint not in diagnostics:
                    diagnostics.append(hint)

    all_imports_ok = all(item.ok for item in import_results)

    # Verify locally bundled offline Cytoscape.js graph assets (T15 / T30)
    assets_ok = True
    assets_manifest = resolved_root / "src" / "java_architecture_explorer" / "assets" / "MANIFEST.json"
    cytoscape_js = resolved_root / "src" / "java_architecture_explorer" / "assets" / "cytoscape.min.js"
    if assets_manifest.is_file() and cytoscape_js.is_file():
        try:
            manifest_data = json.loads(assets_manifest.read_text(encoding="utf-8"))
            expected_sha = manifest_data["cytoscape.min.js"]["sha256"]
            actual_sha = compute_file_sha256(cytoscape_js)
            if actual_sha != expected_sha:
                assets_ok = False
                diagnostics.append(
                    f"Bundled graph asset integrity mismatch for '{cytoscape_js}'."
                )
        except Exception as exc:
            assets_ok = False
            diagnostics.append(f"Failed to verify bundled graph asset manifest: {exc}")
    else:
        assets_ok = False
        diagnostics.append(f"Missing bundled offline Cytoscape.js asset in '{cytoscape_js.parent}'.")

    if plat_ok and py_ok and in_venv and lock_sha is not None and all_imports_ok and assets_ok:
        # Toolchain discovery & Java/Maven readiness arrive in T03-T05.
        readiness_state = "ready_static_only"
        diagnostics.append(
            "Python environment ready for static-only execution. "
            "Java/Maven toolchain discovery and profile setup are added in T03-T05."
        )
    else:
        readiness_state = "blocked"

    if os_name == "Windows":
        next_commands = {
            "bootstrap": r".\scripts\bootstrap.ps1",
            "run": r".\scripts\run.ps1",
            "test": r".\scripts\test.ps1",
        }
    else:
        next_commands = {
            "bootstrap": "bash scripts/bootstrap.sh",
            "run": "bash scripts/run.sh",
            "test": "bash scripts/test.sh",
        }

    return EnvironmentReadiness(
        repo_root=str(resolved_root),
        os_name=os_name,
        architecture=architecture,
        platform_supported=plat_ok,
        python_executable=str(Path(sys.executable).resolve()),
        python_version=py_ver_str,
        python_supported=py_ok,
        in_project_venv=in_venv,
        lockfile_path=str(lockfile),
        lockfile_sha256=lock_sha,
        import_checks=import_results,
        readiness_state=readiness_state,
        diagnostics=tuple(diagnostics),
        next_commands=next_commands,
    )


def write_bootstrap_state(repo_root: Path, readiness: EnvironmentReadiness) -> Path:
    """Persist lockfile revision and environment metadata inside gitignored .venv/."""
    state_path = repo_root.resolve() / ".venv" / ".jae_bootstrap_state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "updated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "python_version": readiness.python_version,
        "lockfile_sha256": readiness.lockfile_sha256,
        "readiness_state": readiness.readiness_state,
        "os_name": readiness.os_name,
        "architecture": readiness.architecture,
    }
    tmp_path = state_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, state_path)
    return state_path
