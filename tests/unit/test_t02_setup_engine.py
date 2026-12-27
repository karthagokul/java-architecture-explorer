"""Unit tests for T02 shared setup engine, lockfile, and script contracts."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

import pytest

from java_architecture_explorer.setup import cli as setup_cli
from java_architecture_explorer.setup.environment import (
    compute_file_sha256,
    evaluate_environment,
    is_platform_supported,
    is_python_version_supported,
    linux_gui_remediation_hint,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_python_version_support_bounds() -> None:
    assert is_python_version_supported((3, 9, 18)) is False
    assert is_python_version_supported((3, 10, 0)) is True
    assert is_python_version_supported((3, 10, 11)) is True
    assert is_python_version_supported((3, 11, 9)) is True
    assert is_python_version_supported((3, 12, 7)) is True
    assert is_python_version_supported((3, 13, 0)) is False
    assert is_python_version_supported((2, 7, 18)) is False


def test_platform_support_bounds() -> None:
    assert is_platform_supported("Windows", "AMD64") is True
    assert is_platform_supported("Windows", "x86_64") is True
    assert is_platform_supported("Linux", "x86_64") is True
    assert is_platform_supported("Darwin", "arm64") is False
    assert is_platform_supported("Linux", "aarch64") is False


def test_requirements_lock_pins_all_packages() -> None:
    lockfile = REPO_ROOT / "requirements.lock"
    assert lockfile.is_file()
    lines = [
        line.strip()
        for line in lockfile.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(lines) >= 8
    pin_pattern = re.compile(r"^[A-Za-z0-9_.-]+==[A-Za-z0-9_.*+-]+(\s*;\s*.+)?$")
    for line in lines:
        assert pin_pattern.match(line), f"Unpinned dependency in requirements.lock: {line}"

    joined = "\n".join(lines)
    for required_pkg in ("PySide6==", "PySide6-Addons==", "networkx==", "defusedxml==", "pytest=="):
        assert required_pkg in joined


def test_evaluate_environment_in_active_project_venv() -> None:
    readiness = evaluate_environment(REPO_ROOT)
    assert readiness.platform_supported is True
    assert readiness.python_supported is True
    assert readiness.in_project_venv is True
    assert readiness.lockfile_sha256 == compute_file_sha256(REPO_ROOT / "requirements.lock")
    assert readiness.readiness_state == "ready_static_only"
    assert all(check.ok for check in readiness.import_checks)


def test_evaluate_environment_reports_blocked_on_missing_module() -> None:
    readiness = evaluate_environment(
        REPO_ROOT,
        modules=(("nonexistent_jae_test_module_xyz", "nonexistent-pkg"),),
    )
    assert readiness.readiness_state == "blocked"
    assert len(readiness.import_checks) == 1
    assert readiness.import_checks[0].ok is False
    assert any("nonexistent_jae_test_module_xyz" in d for d in readiness.diagnostics)


def test_linux_gui_remediation_hint_detects_missing_qt_libs() -> None:
    hint = linux_gui_remediation_hint("ImportError: libGL.so.1: cannot open shared object file")
    assert hint is not None
    assert "apt-get install" in hint
    assert "dnf install" in hint
    assert linux_gui_remediation_hint("ImportError: some unrelated error") is None


def test_setup_cli_json_output_and_exit_code(
    capsys: pytest.CaptureFixture[str], tmp_path: pathlib.Path
) -> None:
    code = setup_cli.main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--config-dir",
            str(tmp_path / "cfg"),
            "--data-dir",
            str(tmp_path / "data"),
            "--no-standard-locations",
            "--json",
            "--no-write-state",
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["readiness_state"] in {"ready_static_only", "ready_full"}
    assert payload["in_project_venv"] is True
    assert payload["python_supported"] is True
    assert "toolchains" in payload


def test_all_six_platform_scripts_exist_and_follow_contracts() -> None:
    expected_scripts = [
        "bootstrap.ps1",
        "run.ps1",
        "test.ps1",
        "bootstrap.sh",
        "run.sh",
        "test.sh",
    ]
    for name in expected_scripts:
        assert (REPO_ROOT / "scripts" / name).is_file(), f"Missing script: scripts/{name}"

    # Linux bash scripts must use pure LF line endings and strict bash safety options
    for sh_name in ("bootstrap.sh", "run.sh", "test.sh"):
        sh_path = REPO_ROOT / "scripts" / sh_name
        raw = sh_path.read_bytes()
        assert b"\r" not in raw, f"CR line ending found in {sh_name}; must be LF"
        text = raw.decode("utf-8")
        assert text.startswith("#!/usr/bin/env bash\n")
        assert "set -euo pipefail" in text
        assert ".venv/bin/python" in text

    # bootstrap.sh checks missing python3-venv and invokes shared setup engine
    boot_sh = (REPO_ROOT / "scripts" / "bootstrap.sh").read_text(encoding="utf-8")
    assert "python3-venv" in boot_sh
    assert "java_architecture_explorer.setup" in boot_sh
    assert "--wheelhouse" in boot_sh
    assert "--offline" in boot_sh

    # run.sh and test.sh point to bootstrap.sh when .venv is missing and never pip install
    for helper_name in ("run.sh", "test.sh"):
        text = (REPO_ROOT / "scripts" / helper_name).read_text(encoding="utf-8")
        assert "scripts/bootstrap.sh" in text
        assert "pip install" not in text

    # Windows scripts invoke .venv\Scripts\python.exe directly
    for ps_name in ("bootstrap.ps1", "run.ps1", "test.ps1"):
        text = (REPO_ROOT / "scripts" / ps_name).read_text(encoding="utf-8")
        assert r"Scripts\python.exe" in text

    # Ensure active pytest is running inside project-local .venv
    venv_dir = (REPO_ROOT / ".venv").resolve()
    assert pathlib.Path(sys.prefix).resolve() == venv_dir


def test_run_app_via_venv_module_succeeds(tmp_path: pathlib.Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "java_architecture_explorer.app",
            "--smoke-test",
            "--config-dir",
            str(tmp_path / "cfg"),
            "--data-dir",
            str(tmp_path / "data"),
            "--no-standard-locations",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "Java Architecture Explorer" in proc.stdout
