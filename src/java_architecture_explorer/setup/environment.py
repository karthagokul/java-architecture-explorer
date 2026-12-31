"""Environment verification and readiness reporting for the stdlib-only CLI analyzer."""

from __future__ import annotations

import dataclasses
import importlib
import platform
import sys
from pathlib import Path
from typing import Any

MIN_PYTHON = (3, 10)
SUPPORTED_SYSTEMS = {"Windows", "Linux", "Darwin"}

REQUIRED_STDLIB_MODULES: tuple[tuple[str, str], ...] = (
    ("argparse", "stdlib"),
    ("xml.etree.ElementTree", "stdlib"),
    ("xml.parsers.expat", "stdlib"),
    ("zipfile", "stdlib"),
    ("sqlite3", "stdlib"),
    ("html", "stdlib"),
    ("json", "stdlib"),
    ("hashlib", "stdlib"),
    ("subprocess", "stdlib"),
    ("unittest", "stdlib"),
    ("java_architecture_explorer", "java-architecture-explorer"),
)


@dataclasses.dataclass(frozen=True)
class ImportCheckResult:
    """Result of verifying an individual Python standard-library or package import."""

    module_name: str
    distribution_name: str
    ok: bool
    version: str | None = None
    error: str | None = None


@dataclasses.dataclass(frozen=True)
class EnvironmentReadiness:
    """Structured readiness report emitted by the environment validator."""

    repo_root: str
    os_name: str
    architecture: str
    platform_supported: bool
    python_executable: str
    python_version: str
    python_supported: bool
    in_project_venv: bool
    import_checks: tuple[ImportCheckResult, ...]
    readiness_state: str  # "ready_static_only", "ready_full", "blocked"
    diagnostics: tuple[str, ...]
    next_commands: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_root": self.repo_root,
            "os_name": self.os_name,
            "architecture": self.architecture,
            "platform_supported": self.platform_supported,
            "python_executable": self.python_executable,
            "python_version": self.python_version,
            "python_supported": self.python_supported,
            "in_project_venv": self.in_project_venv,
            "import_checks": [dataclasses.asdict(item) for item in self.import_checks],
            "readiness_state": self.readiness_state,
            "diagnostics": list(self.diagnostics),
            "next_commands": dict(self.next_commands),
        }


def is_python_version_supported(version_info: tuple[int, int, int] | Any) -> bool:
    """Return True when the Python version is >= 3.10."""
    major_minor = (int(version_info[0]), int(version_info[1]))
    return major_minor >= MIN_PYTHON


def is_platform_supported(os_name: str, architecture: str) -> bool:
    """Return True for Windows, Linux, or macOS hosts."""
    return os_name in SUPPORTED_SYSTEMS and bool(architecture)


def is_running_in_project_venv(repo_root: Path, executable: Path | None = None) -> bool:
    """Check whether the active Python interpreter lives inside <repo_root>/.venv (optional)."""
    venv_dir = (repo_root / ".venv").resolve()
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
    modules: tuple[tuple[str, str], ...] = REQUIRED_STDLIB_MODULES,
) -> tuple[ImportCheckResult, ...]:
    """Verify required Python stdlib modules and local package import cleanly."""
    results: list[ImportCheckResult] = []
    for module_name, dist_name in modules:
        try:
            mod = importlib.import_module(module_name)
            ver = getattr(mod, "__version__", None)
            results.append(
                ImportCheckResult(
                    module_name=module_name,
                    distribution_name=dist_name,
                    ok=True,
                    version=str(ver) if ver is not None else None,
                )
            )
        except Exception as exc:
            results.append(
                ImportCheckResult(
                    module_name=module_name,
                    distribution_name=dist_name,
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
    return tuple(results)


def evaluate_environment(
    repo_root: Path,
    modules: tuple[tuple[str, str], ...] = REQUIRED_STDLIB_MODULES,
) -> EnvironmentReadiness:
    """Inspect Python runtime and standard-library readiness (no third-party packages required)."""
    resolved_root = repo_root.resolve()
    os_name = platform.system()
    architecture = platform.machine()
    plat_ok = is_platform_supported(os_name, architecture)

    py_ver_tuple = (sys.version_info.major, sys.version_info.minor, sys.version_info.micro)
    py_ver_str = f"{py_ver_tuple[0]}.{py_ver_tuple[1]}.{py_ver_tuple[2]}"
    py_ok = is_python_version_supported(py_ver_tuple)
    in_venv = is_running_in_project_venv(resolved_root)

    import_results = check_required_imports(modules)
    diagnostics: list[str] = []

    if not plat_ok:
        diagnostics.append(
            f"Unsupported platform '{os_name} {architecture}'. Supported targets: Windows and Linux."
        )
    if not py_ok:
        diagnostics.append(
            f"Unsupported Python version {py_ver_str}. Required: Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer."
        )

    for item in import_results:
        if not item.ok:
            diagnostics.append(
                f"Failed to import '{item.module_name}' ({item.distribution_name}): {item.error}"
            )

    all_imports_ok = all(item.ok for item in import_results)

    if plat_ok and py_ok and all_imports_ok:
        readiness_state = "ready_static_only"
        diagnostics.append(
            "Python standard-library runtime is ready for offline static analysis (no third-party packages required)."
        )
    else:
        readiness_state = "blocked"

    if os_name == "Windows":
        next_commands = {
            "analyze": r'.\scripts\run.ps1 analyze "C:\path\to\project" --output report.html',
            "test": r".\scripts\test.ps1",
        }
    else:
        next_commands = {
            "analyze": "bash scripts/run.sh analyze /path/to/project --output report.html",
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
        import_checks=import_results,
        readiness_state=readiness_state,
        diagnostics=tuple(diagnostics),
        next_commands=next_commands,
    )
