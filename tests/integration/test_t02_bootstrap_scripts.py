"""Integration tests for T02 bootstrap, run, and test scripts."""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
IS_WINDOWS = sys.platform == "win32"


def _pwsh_executable() -> str:
    return shutil.which("pwsh") or shutil.which("powershell") or "powershell"


def _run_ps1(
    script_path: pathlib.Path,
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
    cwd: pathlib.Path | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        _pwsh_executable(),
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script_path),
        *(args or []),
    ]
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        check=False,
    )


def _create_isolated_repo_copy(dest_root: pathlib.Path) -> pathlib.Path:
    """Copy minimal repository structure needed to exercise scripts in isolation."""
    dest_root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(REPO_ROOT / "scripts", dest_root / "scripts")
    shutil.copytree(REPO_ROOT / "src", dest_root / "src")
    shutil.copy2(REPO_ROOT / "pyproject.toml", dest_root / "pyproject.toml")
    shutil.copy2(REPO_ROOT / "requirements.lock", dest_root / "requirements.lock")
    shutil.copy2(REPO_ROOT / "README.md", dest_root / "README.md")
    return dest_root


@pytest.mark.skipif(not IS_WINDOWS, reason="Windows PowerShell integration tests")
class TestWindowsBootstrapIntegration:
    """Verify T02 acceptance criteria on Windows PowerShell scripts."""

    def test_bootstrap_idempotent_rerun_offline_without_prompt(
        self, tmp_path: pathlib.Path
    ) -> None:
        env_before = {
            "PATH": os.environ.get("PATH", ""),
            "JAVA_HOME": os.environ.get("JAVA_HOME", ""),
            "MAVEN_HOME": os.environ.get("MAVEN_HOME", ""),
        }
        # Isolate per-user config/data dirs to tmp_path so tests never touch real user config
        env = os.environ.copy()
        env["JAE_CONFIG_DIR"] = str(tmp_path / "jae_cfg")
        env["JAE_DATA_DIR"] = str(tmp_path / "jae_data")

        # Already bootstrapped .venv must pass offline and without -Yes (no install prompt needed)
        result = _run_ps1(REPO_ROOT / "scripts" / "bootstrap.ps1", ["-Offline"], env=env)
        assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
        assert "already valid and up-to-date" in result.stdout
        assert (
            "Readiness state : ready_static_only" in result.stdout
            or "Readiness state : ready_full" in result.stdout
        )
        # Global environment variables remain unchanged
        assert os.environ.get("PATH", "") == env_before["PATH"]
        assert os.environ.get("JAVA_HOME", "") == env_before["JAVA_HOME"]
        assert os.environ.get("MAVEN_HOME", "") == env_before["MAVEN_HOME"]

    def test_bootstrap_missing_python_reports_guidance_and_exits_nonzero(
        self, tmp_path: pathlib.Path
    ) -> None:
        isolated = _create_isolated_repo_copy(tmp_path / "clean_no_python")
        env = os.environ.copy()
        env["PATH"] = ""
        env["JAE_BOOTSTRAP_DISABLE_STANDARD_PATHS"] = "1"

        result = _run_ps1(isolated / "scripts" / "bootstrap.ps1", ["-Yes"], env=env, cwd=isolated)
        assert result.returncode == 10, f"stdout={result.stdout}\nstderr={result.stderr}"
        combined = result.stdout + result.stderr
        assert "No supported Python installation" in combined
        assert "winget install" in combined
        assert "python.org/downloads/windows" in combined
        assert not (isolated / ".venv").exists()

    def test_bootstrap_rejects_nonexistent_explicit_python_path(
        self, tmp_path: pathlib.Path
    ) -> None:
        isolated = _create_isolated_repo_copy(tmp_path / "bad_python_path")
        result = _run_ps1(
            isolated / "scripts" / "bootstrap.ps1",
            ["-PythonPath", str(tmp_path / "does_not_exist" / "python.exe"), "-Yes"],
            cwd=isolated,
        )
        assert result.returncode == 10
        assert "does not exist" in (result.stdout + result.stderr)
        assert not (isolated / ".venv").exists()

    def test_bootstrap_non_interactive_without_yes_refuses_to_create_venv(
        self, tmp_path: pathlib.Path
    ) -> None:
        isolated = _create_isolated_repo_copy(tmp_path / "consent_required")
        result = _run_ps1(isolated / "scripts" / "bootstrap.ps1", [], cwd=isolated)
        assert result.returncode == 11, f"stdout={result.stdout}\nstderr={result.stderr}"
        assert not (isolated / ".venv").exists()

    def test_bootstrap_offline_without_wheelhouse_reports_failure(
        self, tmp_path: pathlib.Path
    ) -> None:
        isolated = _create_isolated_repo_copy(tmp_path / "offline_no_wheels")
        env = os.environ.copy()
        env.pop("JAE_WHEELHOUSE", None)
        result = _run_ps1(
            isolated / "scripts" / "bootstrap.ps1",
            ["-Offline", "-Yes"],
            env=env,
            cwd=isolated,
        )
        assert result.returncode == 15, f"stdout={result.stdout}\nstderr={result.stderr}"
        combined = result.stdout + result.stderr
        assert "Offline mode requested" in combined
        assert "-Wheelhouse" in combined

    def test_run_and_test_scripts_fail_cleanly_when_venv_missing(
        self, tmp_path: pathlib.Path
    ) -> None:
        isolated = _create_isolated_repo_copy(tmp_path / "missing_venv")

        run_res = _run_ps1(isolated / "scripts" / "run.ps1", cwd=isolated)
        assert run_res.returncode != 0
        assert "bootstrap.ps1" in (run_res.stdout + run_res.stderr)
        assert not (isolated / ".venv").exists()

        test_res = _run_ps1(isolated / "scripts" / "test.ps1", cwd=isolated)
        assert test_res.returncode != 0
        assert "bootstrap.ps1" in (test_res.stdout + test_res.stderr)
        assert not (isolated / ".venv").exists()

    def test_run_script_launches_app_from_project_venv(self, tmp_path: pathlib.Path) -> None:
        result = _run_ps1(
            REPO_ROOT / "scripts" / "run.ps1",
            [
                "--smoke-test",
                "--config-dir",
                str(tmp_path / "cfg"),
                "--data-dir",
                str(tmp_path / "data"),
                "--no-standard-locations",
            ],
        )
        assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
        assert "Java Architecture Explorer" in result.stdout

    def test_test_script_returns_nonzero_on_failing_test(self, tmp_path: pathlib.Path) -> None:
        failing_test = tmp_path / "test_intentional_failure.py"
        failing_test.write_text("def test_fail():\n    assert 1 == 2\n", encoding="utf-8")

        result = _run_ps1(REPO_ROOT / "scripts" / "test.ps1", [str(failing_test)])
        assert result.returncode != 0
        assert "1 failed" in result.stdout

    def test_paths_with_spaces_and_unicode_supported_for_bootstrap_run_and_test(
        self, tmp_path: pathlib.Path
    ) -> None:
        # Exercise space + accented + CJK Unicode directory name
        unicode_repo = _create_isolated_repo_copy(tmp_path / "JAE Prüf Space 目录")
        env = os.environ.copy()
        env.pop("JAE_WHEELHOUSE", None)

        # 1. Bootstrap creates .venv inside the space+Unicode path (then stops cleanly at offline check)
        boot_res = _run_ps1(
            unicode_repo / "scripts" / "bootstrap.ps1",
            ["-Offline", "-Yes"],
            env=env,
            cwd=unicode_repo,
        )
        assert boot_res.returncode == 15, f"stdout={boot_res.stdout}\nstderr={boot_res.stderr}"
        venv_python = unicode_repo / ".venv" / "Scripts" / "python.exe"
        assert venv_python.is_file(), ".venv must be created cleanly in a space+Unicode path"

        # 2. Point the temp venv's site-packages to our local repo + pytest via .pth so we can
        # verify run.ps1 and test.ps1 end-to-end inside the space+Unicode path without network.
        site_packages = unicode_repo / ".venv" / "Lib" / "site-packages"
        main_site_packages = REPO_ROOT / ".venv" / "Lib" / "site-packages"
        pth_file = site_packages / "jae_test_bridge.pth"
        pth_file.write_text(
            f"{unicode_repo / 'src'}\n{main_site_packages}\n",
            encoding="utf-8",
        )

        # 3. run.ps1 works inside space+Unicode path
        run_res = _run_ps1(
            unicode_repo / "scripts" / "run.ps1",
            [
                "--smoke-test",
                "--config-dir",
                str(tmp_path / "u_cfg"),
                "--data-dir",
                str(tmp_path / "u_data"),
                "--no-standard-locations",
            ],
            cwd=unicode_repo,
        )
        assert run_res.returncode == 0, f"stdout={run_res.stdout}\nstderr={run_res.stderr}"
        assert "Java Architecture Explorer" in run_res.stdout

        # 4. test.ps1 works (pass and fail) inside space+Unicode path
        sample_tests = unicode_repo / "tests" / "unit"
        sample_tests.mkdir(parents=True, exist_ok=True)
        pass_file = sample_tests / "test_unicode_pass.py"
        pass_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")

        pass_res = _run_ps1(unicode_repo / "scripts" / "test.ps1", [str(pass_file)], cwd=unicode_repo)
        assert pass_res.returncode == 0, f"stdout={pass_res.stdout}\nstderr={pass_res.stderr}"
        assert "1 passed" in pass_res.stdout

        fail_file = sample_tests / "test_unicode_fail.py"
        fail_file.write_text("def test_bad():\n    assert False\n", encoding="utf-8")

        fail_res = _run_ps1(unicode_repo / "scripts" / "test.ps1", [str(fail_file)], cwd=unicode_repo)
        assert fail_res.returncode != 0
        assert "1 failed" in fail_res.stdout


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Bash integration tests")
class TestLinuxBootstrapIntegration:
    """Verify T02 acceptance criteria on Linux Bash scripts."""

    def test_bootstrap_idempotent_rerun_offline_without_prompt(
        self, tmp_path: pathlib.Path
    ) -> None:
        env = os.environ.copy()
        env["JAE_CONFIG_DIR"] = str(tmp_path / "jae_cfg")
        env["JAE_DATA_DIR"] = str(tmp_path / "jae_data")
        proc = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts" / "bootstrap.sh"), "--offline"],
            env=env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
        assert "already valid and up-to-date" in proc.stdout

    def test_bootstrap_missing_python_reports_guidance(self, tmp_path: pathlib.Path) -> None:
        isolated = _create_isolated_repo_copy(tmp_path / "clean_no_python")
        env = os.environ.copy()
        env["PATH"] = "/nonexistent_dir_for_jae_test"
        proc = subprocess.run(
            ["/bin/bash", str(isolated / "scripts" / "bootstrap.sh"), "--yes"],
            env=env,
            cwd=str(isolated),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        assert proc.returncode == 10
        assert "No supported Python installation" in (proc.stdout + proc.stderr)

    def test_run_and_test_scripts_fail_cleanly_when_venv_missing(
        self, tmp_path: pathlib.Path
    ) -> None:
        isolated = _create_isolated_repo_copy(tmp_path / "missing_venv")
        for script_name in ("run.sh", "test.sh"):
            proc = subprocess.run(
                ["bash", str(isolated / "scripts" / script_name)],
                cwd=str(isolated),
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode != 0
            assert "bootstrap.sh" in (proc.stdout + proc.stderr)

    def test_test_script_returns_nonzero_on_failure(self, tmp_path: pathlib.Path) -> None:
        failing_test = tmp_path / "test_fail.py"
        failing_test.write_text("def test_fail():\n    assert 1 == 2\n", encoding="utf-8")
        proc = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts" / "test.sh"), str(failing_test)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode != 0
        assert "1 failed" in proc.stdout
