"""Unit and executable-stub integration tests for T03 toolchain discovery & profile store."""

from __future__ import annotations

import json
import os
import pathlib
import stat
import sys

import pytest

from java_architecture_explorer.setup import (
    AppConfig,
    ConfigStoreError,
    ProfileConfigStore,
    ToolchainManager,
    ToolchainProfile,
    build_isolated_toolchain_env,
    cli as setup_cli,
    discover_project_maven_wrappers,
    discover_toolchains,
    minimum_java_for_maven,
    parse_java_major_version,
    parse_java_version_output,
    parse_javac_version_output,
    parse_maven_version_output,
    resolve_app_storage_paths,
    validate_java_installation,
    validate_maven_installation,
    validate_toolchain_combination,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
IS_WINDOWS = sys.platform == "win32"


def _write_exec_script(path: pathlib.Path, win_body: str, posix_body: str) -> pathlib.Path:
    """Create a runnable cross-platform executable stub (.cmd on Windows, sh on Linux)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if IS_WINDOWS:
        full_path = path.with_suffix(".cmd")
        full_path.write_text(win_body, encoding="utf-8")
        return full_path
    path.write_text("#!/usr/bin/env sh\n" + posix_body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _create_fake_java(
    home_dir: pathlib.Path,
    version_str: str,
    include_javac: bool = True,
    include_jdeps: bool = True,
    include_jdeprscan: bool = False,
) -> pathlib.Path:
    bin_dir = home_dir / "bin"
    _write_exec_script(
        bin_dir / "java",
        win_body=(
            "@echo off\r\n"
            f'echo openjdk version "{version_str}" 2024-10-15 LTS 1>&2\r\n'
            "echo OpenJDK Runtime Environment Temurin (build fake) 1>&2\r\n"
            "exit /b 0\r\n"
        ),
        posix_body=(
            f'echo \'openjdk version "{version_str}" 2024-10-15 LTS\' >&2\n'
            'echo "OpenJDK Runtime Environment Temurin (build fake)" >&2\n'
            "exit 0\n"
        ),
    )
    if include_javac:
        _write_exec_script(
            bin_dir / "javac",
            win_body=f"@echo off\r\necho javac {version_str}\r\nexit /b 0\r\n",
            posix_body=f'echo "javac {version_str}"\nexit 0\n',
        )
    if include_jdeps:
        _write_exec_script(
            bin_dir / "jdeps",
            win_body="@echo off\r\necho jdeps stub\r\nexit /b 0\r\n",
            posix_body='echo "jdeps stub"\nexit 0\n',
        )
    if include_jdeprscan:
        _write_exec_script(
            bin_dir / "jdeprscan",
            win_body="@echo off\r\necho jdeprscan stub\r\nexit /b 0\r\n",
            posix_body='echo "jdeprscan stub"\nexit 0\n',
        )
    return home_dir


def _create_fake_maven(
    home_dir: pathlib.Path,
    maven_version: str,
    forced_java_version: str | None = None,
) -> pathlib.Path:
    """Create a fake Maven that reports its effective JVM from JAVA_HOME (or forced override)."""
    bin_dir = home_dir / "bin"
    if forced_java_version:
        win_body = (
            "@echo off\r\n"
            f"echo Apache Maven {maven_version} (fake-commit)\r\n"
            f"echo Maven home: {home_dir}\r\n"
            f"echo Java version: {forced_java_version}, vendor: Eclipse Adoptium, runtime: C:\\forced\\jdk\r\n"
            "exit /b 0\r\n"
        )
        posix_body = (
            f'echo "Apache Maven {maven_version} (fake-commit)"\n'
            f'echo "Maven home: {home_dir}"\n'
            f'echo "Java version: {forced_java_version}, vendor: Eclipse Adoptium, runtime: /forced/jdk"\n'
            "exit 0\n"
        )
    else:
        # Dynamically derive Java version by checking JAVA_HOME/bin/java -version or marker
        win_body = (
            "@echo off\r\n"
            "setlocal EnableDelayedExpansion\r\n"
            f"echo Apache Maven {maven_version} (fake-commit)\r\n"
            f"echo Maven home: {home_dir}\r\n"
            'set "JVER=unknown"\r\n'
            'if defined JAVA_HOME (\r\n'
            '  for /f "tokens=3 delims= " %%v in (\'call "%JAVA_HOME%\\bin\\java.cmd" -version 2^>^&1 ^| findstr /i "version"\') do set "JVER=%%~v"\r\n'
            ")\r\n"
            'echo Java version: !JVER!, vendor: Eclipse Adoptium, runtime: %JAVA_HOME%\r\n'
            "exit /b 0\r\n"
        )
        posix_body = (
            f'echo "Apache Maven {maven_version} (fake-commit)"\n'
            f'echo "Maven home: {home_dir}"\n'
            'JVER="unknown"\n'
            'if [ -n "$JAVA_HOME" ] && [ -x "$JAVA_HOME/bin/java" ]; then\n'
            '  JVER="$("$JAVA_HOME/bin/java" -version 2>&1 | sed -n \'s/.*version "\\([^"]*\\)".*/\\1/p\' | head -n 1)"\n'
            "fi\n"
            'echo "Java version: $JVER, vendor: Eclipse Adoptium, runtime: $JAVA_HOME"\n'
            "exit 0\n"
        )
    _write_exec_script(bin_dir / "mvn", win_body=win_body, posix_body=posix_body)
    return home_dir


# --- Parser and Path Unit Tests ---


def test_parse_java_and_javac_version_outputs() -> None:
    raw8, maj8, vendor8 = parse_java_version_output(
        'openjdk version "1.8.0_432"\nOpenJDK Runtime Environment (Temurin)(build 1.8.0_432-b06)\n'
    )
    assert raw8 == "1.8.0_432"
    assert maj8 == 8
    assert vendor8 and "Temurin" in vendor8

    raw21, maj21, vendor21 = parse_java_version_output(
        'openjdk version "21.0.5" 2024-10-15 LTS\nOpenJDK Runtime Environment Temurin-21.0.5+11\n'
    )
    assert raw21 == "21.0.5"
    assert maj21 == 21
    assert vendor21 and "21.0.5" in vendor21

    assert parse_javac_version_output("javac 1.8.0_432") == ("1.8.0_432", 8)
    assert parse_javac_version_output("javac 21.0.5") == ("21.0.5", 21)
    assert parse_java_major_version("17") == 17
    assert parse_java_major_version(None) is None


def test_parse_maven_version_output_strips_ansi_and_extracts_effective_jvm() -> None:
    sample = (
        "\x1b[1mApache Maven 3.9.9\x1b[m (8e8579a9e76f7d015ee5ec7bfcdc97d260186937)\n"
        "Maven home: /opt/apache-maven-3.9.9\n"
        "Java version: 1.8.0_432, vendor: Temurin, runtime: /opt/jdk8/jre\n"
    )
    parsed = parse_maven_version_output(sample)
    assert parsed["version"] == "3.9.9"
    assert parsed["major_minor"] == (3, 9)
    assert parsed["maven_home"] == "/opt/apache-maven-3.9.9"
    assert parsed["effective_java_version"] == "1.8.0_432"
    assert parsed["effective_java_major"] == 8
    assert parsed["effective_java_home"] == "/opt/jdk8/jre"


def test_minimum_java_for_maven_rules() -> None:
    assert minimum_java_for_maven((3, 8)) == 7
    assert minimum_java_for_maven((3, 9)) == 8
    assert minimum_java_for_maven((4, 0)) == 17


def test_per_user_storage_paths_windows_and_linux(tmp_path: pathlib.Path) -> None:
    win_paths = resolve_app_storage_paths(
        system_name="Windows",
        env={"LOCALAPPDATA": str(tmp_path / "LocalAppData")},
    )
    assert win_paths.config_dir == (tmp_path / "LocalAppData" / "JavaArchitectureExplorer" / "config").resolve()
    assert win_paths.tools_dir == (tmp_path / "LocalAppData" / "JavaArchitectureExplorer" / "tools").resolve()

    linux_paths = resolve_app_storage_paths(
        system_name="Linux",
        env={
            "XDG_CONFIG_HOME": str(tmp_path / "xdg_cfg"),
            "XDG_DATA_HOME": str(tmp_path / "xdg_data"),
        },
    )
    assert linux_paths.config_dir == (tmp_path / "xdg_cfg" / "java-architecture-explorer").resolve()
    assert linux_paths.tools_dir == (tmp_path / "xdg_data" / "java-architecture-explorer" / "tools").resolve()

    ok, err = linux_paths.check_writable()
    assert ok is True
    assert err is None


# --- Executable Validation, JDK vs JRE, Spoofed Directory Name Tests ---


def test_validate_java_trusts_actual_output_not_directory_name(tmp_path: pathlib.Path) -> None:
    # Directory name claims jdk-21, but actual binary reports Java 8!
    misleading_dir = _create_fake_java(
        tmp_path / "jdk-21-spoofed-name",
        version_str="1.8.0_432",
        include_javac=True,
        include_jdeps=True,
    )
    result = validate_java_installation(misleading_dir, source="manual")
    assert result.valid is True
    assert result.kind == "JDK"
    assert result.raw_version == "1.8.0_432"
    assert result.major_version == 8
    assert result.javac_executable is not None
    assert result.jdeps_executable is not None
    assert result.jdeprscan_executable is None


def test_validate_jre_vs_jdk_distinction(tmp_path: pathlib.Path) -> None:
    jre_dir = _create_fake_java(
        tmp_path / "jre-21",
        version_str="21.0.5",
        include_javac=False,
        include_jdeps=False,
    )
    result = validate_java_installation(jre_dir, source="manual")
    assert result.valid is True
    assert result.kind == "JRE"
    assert result.major_version == 21
    assert result.javac_executable is None
    assert any("JRE" in d for d in result.diagnostics)


def test_validate_invalid_and_missing_executables_rejected_with_diagnostics(
    tmp_path: pathlib.Path,
) -> None:
    missing_java = validate_java_installation(tmp_path / "no_such_jdk")
    assert missing_java.valid is False
    assert missing_java.kind == "invalid"
    assert any("No runnable Java executable" in d for d in missing_java.diagnostics)

    broken_jdk = tmp_path / "broken_jdk"
    _write_exec_script(
        broken_jdk / "bin" / "java",
        win_body="@echo off\r\necho garbage output without version\r\nexit /b 0\r\n",
        posix_body='echo "garbage output without version"\nexit 0\n',
    )
    bad_java = validate_java_installation(broken_jdk)
    assert bad_java.valid is False
    assert any("Could not parse Java version" in d for d in bad_java.diagnostics)

    missing_maven = validate_maven_installation(tmp_path / "no_such_maven")
    assert missing_maven.valid is False
    assert any("No Maven executable found" in d for d in missing_maven.diagnostics)

    broken_mvn = tmp_path / "broken_maven"
    _write_exec_script(
        broken_mvn / "bin" / "mvn",
        win_body="@echo off\r\necho not maven\r\nexit /b 1\r\n",
        posix_body='echo "not maven"\nexit 1\n',
    )
    bad_mvn = validate_maven_installation(broken_mvn)
    assert bad_mvn.valid is False
    assert any("validation failed" in d for d in bad_mvn.diagnostics)


# --- Maven Wrapper Safety Tests (NEVER Auto-Execute) ---


def test_maven_wrapper_detected_and_selectable_without_executing(tmp_path: pathlib.Path) -> None:
    project_dir = tmp_path / "sample-java-project"
    props_file = project_dir / ".mvn" / "wrapper" / "maven-wrapper.properties"
    props_file.parent.mkdir(parents=True, exist_ok=True)
    props_file.write_text(
        "distributionUrl=https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.9/apache-maven-3.9.9-bin.zip\n",
        encoding="utf-8",
    )

    sentinel = project_dir / "WRAPPER_EXECUTED.txt"
    wrapper_exe = _write_exec_script(
        project_dir / "mvnw",
        win_body=f'@echo off\r\necho PWNED > "{sentinel}"\r\nexit /b 0\r\n',
        posix_body=f'echo PWNED > "{sentinel}"\nexit 0\n',
    )

    # 1. Project discovery detects wrapper safely without executing it
    wrappers = discover_project_maven_wrappers(project_dir)
    assert len(wrappers) == 1
    assert wrappers[0].is_wrapper is True
    assert wrappers[0].trusted_for_execution is False
    assert wrappers[0].wrapper_properties_version == "3.9.9"
    assert not sentinel.exists()

    # 2. Manual selection of wrapper path or project directory never executes it
    manual = validate_maven_installation(wrapper_exe, source="manual", allow_execute_wrapper=False)
    assert manual.valid is True
    assert manual.is_wrapper is True
    assert manual.trusted_for_execution is False
    assert not sentinel.exists()

    # 3. Combination validation with allow_execute_wrapper=False never executes it
    jdk8 = validate_java_installation(_create_fake_java(tmp_path / "jdk8", "1.8.0_432"))
    combo = validate_toolchain_combination(
        java=jdk8,
        maven=manual,
        run_live_maven_check=True,
        allow_execute_wrapper=False,
    )
    assert combo.compatible is True
    assert any("project wrapper" in w for w in combo.warnings)
    assert not sentinel.exists()


# --- Compatibility & Multi-Source Discovery Tests ---


def test_toolchain_compatibility_rejects_maven4_on_java8_and_jvm_mismatch(
    tmp_path: pathlib.Path,
) -> None:
    jdk8 = validate_java_installation(_create_fake_java(tmp_path / "jdk8", "1.8.0_432"))
    jdk21 = validate_java_installation(
        _create_fake_java(tmp_path / "jdk21", "21.0.5", include_jdeprscan=True)
    )
    mvn39 = validate_maven_installation(
        _create_fake_maven(tmp_path / "maven-3.9.9", "3.9.9"),
        java_home_for_probe=jdk8.home_dir,
    )
    mvn40 = validate_maven_installation(
        _create_fake_maven(tmp_path / "maven-4.0.0", "4.0.0"),
        java_home_for_probe=jdk21.home_dir,
    )
    mvn_mismatched = validate_maven_installation(
        _create_fake_maven(tmp_path / "maven-mismatch", "3.9.9", forced_java_version="17.0.12"),
        java_home_for_probe=jdk8.home_dir,
    )

    # Valid Java 8 + Maven 3.9.9
    ok8 = validate_toolchain_combination(jdk8, mvn39, profile_target_java_major=8)
    assert ok8.compatible is True
    assert ok8.effective_java_executable == jdk8.java_executable
    assert ok8.effective_mvn_executable == mvn39.mvn_executable
    assert ok8.effective_maven_java_major == 8

    # Valid Java 21 + Maven 3.9.9 (same Maven binary runs cleanly on Java 21!)
    ok21 = validate_toolchain_combination(jdk21, mvn39, profile_target_java_major=21)
    assert ok21.compatible is True
    assert ok21.effective_maven_java_major == 21

    # Reject Maven 4.0.0 on Java 8
    bad_mvn4 = validate_toolchain_combination(jdk8, mvn40, profile_target_java_major=8)
    assert bad_mvn4.compatible is False
    assert any("requires Java 17+" in err for err in bad_mvn4.errors)

    # Accept Maven 4.0.0 on Java 21
    ok_mvn4_21 = validate_toolchain_combination(jdk21, mvn40, profile_target_java_major=21)
    assert ok_mvn4_21.compatible is True

    # Reject target Java mismatch (Java 21 assigned to Java 8 profile)
    wrong_target = validate_toolchain_combination(jdk21, mvn39, profile_target_java_major=8)
    assert wrong_target.compatible is False
    assert any("targets Java 8" in err for err in wrong_target.errors)

    # Reject Maven reporting a different effective JVM than selected JDK
    mismatch_res = validate_toolchain_combination(jdk8, mvn_mismatched, profile_target_java_major=8)
    assert mismatch_res.compatible is False
    assert any("effective JVM mismatch" in err for err in mismatch_res.errors)


def test_discover_toolchains_collects_all_sources_and_supports_unicode_spaces(
    tmp_path: pathlib.Path,
) -> None:
    base = tmp_path / "Space Prüf 目录"
    jdk8_env = _create_fake_java(base / "env-jdk8", "1.8.0_432")
    jdk21_managed = _create_fake_java(base / "app_tools" / "temurin-21", "21.0.5", include_jdeprscan=True)
    mvn_path_dir = _create_fake_maven(base / "path-maven", "3.9.9")
    mvn_explicit = _create_fake_maven(base / "explicit-maven", "3.8.8")

    fake_env = {
        "JAVA_HOME": str(jdk8_env),
        "PATH": str(mvn_path_dir / "bin"),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "COMSPEC": os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
    }

    report = discover_toolchains(
        explicit_java_paths=[tmp_path / "nonexistent_jdk"],
        explicit_maven_paths=[mvn_explicit],
        app_tools_dir=base / "app_tools",
        env=fake_env,
        include_standard_locations=False,
    )

    # Both valid JDKs discovered with exact source labels
    java_majors = {item.major_version: item.source for item in report.java_candidates}
    assert java_majors == {8: "env:JAVA_HOME", 21: "app_managed"}
    assert len(report.invalid_java_candidates) == 1

    # Both valid Mavens discovered
    maven_versions = {item.version: item.source for item in report.maven_candidates}
    assert maven_versions == {"3.8.8": "explicit", "3.9.9": "PATH"}
    assert len(report.invalid_maven_candidates) == 0

    # Ensure build_isolated_toolchain_env does not mutate global os.environ
    before_java_home = os.environ.get("JAVA_HOME")
    isolated_env = build_isolated_toolchain_env(java_home=jdk21_managed, maven_home=mvn_explicit)
    assert isolated_env["JAVA_HOME"] == str(jdk21_managed.resolve())
    assert os.environ.get("JAVA_HOME") == before_java_home


# --- Profile Config Store & CLI Integration Tests ---


def test_profile_config_store_roundtrip_and_corrupt_json_error(tmp_path: pathlib.Path) -> None:
    paths = resolve_app_storage_paths(
        config_dir_override=tmp_path / "cfg Space Prüf",
        data_dir_override=tmp_path / "data Space Prüf",
    )
    store = ProfileConfigStore(paths)
    assert store.load() == AppConfig()

    prof8 = ToolchainProfile(
        name="Java 8",
        target_java_major=8,
        java_home=str(tmp_path / "jdk8"),
        maven_path=str(tmp_path / "mvn39"),
        active_maven_profiles=("weblogic-dev",),
    )
    store.upsert_profile(prof8, set_active=True)
    store.register_manual_java(tmp_path / "jdk8")

    loaded = store.load()
    assert loaded.active_profile == "Java 8"
    assert "Java 8" in loaded.profiles
    assert loaded.profiles["Java 8"].active_maven_profiles == ("weblogic-dev",)
    assert len(loaded.manual_java_paths) == 1
    assert paths.config_file.is_file()

    store.delete_profile("Java 8")
    after_delete = store.load()
    assert after_delete.active_profile is None
    assert after_delete.profiles == {}

    # Corrupt JSON raises ConfigStoreError instead of silently overwriting
    paths.config_file.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ConfigStoreError):
        store.load()


def _isolate_toolchain_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent host JAVA_HOME/MAVEN_HOME/PATH toolchains from leaking into isolated CLI tests."""
    for var in ("JAVA_HOME", "JDK_HOME", "MAVEN_HOME", "M2_HOME"):
        monkeypatch.delenv(var, raising=False)
    # Keep system32/cmd available for .cmd test stubs while excluding JDK/Maven folders
    sys_dirs = [
        p
        for p in os.environ.get("PATH", "").split(os.pathsep)
        if p and not any(tok in p.lower() for tok in ("java", "jdk", "jre", "adoptium", "maven", "mvn"))
    ]
    monkeypatch.setenv("PATH", os.pathsep.join(sys_dirs))


def test_toolchain_manager_and_setup_cli_full_and_partial_readiness(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _isolate_toolchain_env(monkeypatch)
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    jdk8 = _create_fake_java(tmp_path / "jdk8", "1.8.0_432")
    mvn39 = _create_fake_maven(tmp_path / "mvn39", "3.9.9")

    # 1. Neither Java nor Maven -> ready_static_only
    code0 = setup_cli.main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--config-dir",
            str(cfg_dir),
            "--data-dir",
            str(data_dir),
            "--no-standard-locations",
            "--json",
            "--no-write-state",
        ]
    )
    assert code0 == 0
    payload0 = json.loads(capsys.readouterr().out)
    assert payload0["readiness_state"] == "ready_static_only"

    # 2. Register only Java (Maven missing) -> still ready_static_only
    code1 = setup_cli.main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--config-dir",
            str(cfg_dir),
            "--data-dir",
            str(data_dir),
            "--add-java",
            str(jdk8),
            "--no-standard-locations",
            "--json",
            "--no-write-state",
        ]
    )
    assert code1 == 0
    payload1 = json.loads(capsys.readouterr().out)
    assert payload1["readiness_state"] == "ready_static_only"
    assert len(payload1["toolchains"]["java_candidates"]) == 1
    assert len(payload1["toolchains"]["maven_candidates"]) == 0

    # 3. Register compatible Maven -> transitions to ready_full!
    code2 = setup_cli.main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--config-dir",
            str(cfg_dir),
            "--data-dir",
            str(data_dir),
            "--add-maven",
            str(mvn39),
            "--no-standard-locations",
            "--json",
            "--no-write-state",
        ]
    )
    assert code2 == 0
    payload2 = json.loads(capsys.readouterr().out)
    assert payload2["readiness_state"] == "ready_full"
    assert len(payload2["toolchains"]["maven_candidates"]) == 1

    # 4. Save profile and verify formatted effective executable summary
    mgr = ToolchainManager(
        storage_paths=resolve_app_storage_paths(
            config_dir_override=cfg_dir, data_dir_override=data_dir
        )
    )
    mgr.save_profile(
        ToolchainProfile(
            name="Java 8",
            target_java_major=8,
            java_home=str(jdk8),
            maven_path=str(mvn39),
        ),
        set_active=True,
    )
    val = mgr.validate_named_profile("Java 8")
    assert val.compatible is True
    formatted = mgr.format_effective_executables("Java 8", val)
    assert "Effective java" in formatted
    assert "Effective mvn" in formatted
    assert "COMPATIBLE" in formatted

    # 5. Invalid manual registration returns exit code 3 with error message
    code_bad = setup_cli.main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--config-dir",
            str(cfg_dir),
            "--data-dir",
            str(data_dir),
            "--add-java",
            str(tmp_path / "does_not_exist"),
            "--no-standard-locations",
            "--no-write-state",
        ]
    )
    assert code_bad == 3
    captured_bad = capsys.readouterr()
    assert "Manual registration errors" in captured_bad.err


def test_discover_toolchains_includes_standard_locations_and_m2_home(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    std_java_root = tmp_path / "std_java_vendor"
    std_mvn_root = tmp_path / "std_maven_vendor"
    _create_fake_java(std_java_root / "temurin-21", "21.0.5", include_jdeprscan=True)
    _create_fake_maven(std_mvn_root / "apache-maven-3.9.9", "3.9.9")
    m2_mvn = _create_fake_maven(tmp_path / "m2_home_maven", "3.8.8")

    import java_architecture_explorer.setup.toolchains as tc

    monkeypatch.setattr(tc, "_standard_java_roots", lambda _sys=None, _env=None: [std_java_root])
    monkeypatch.setattr(tc, "_standard_maven_roots", lambda _sys=None, _env=None: [std_mvn_root])

    fake_env = {
        "M2_HOME": str(m2_mvn),
        "PATH": "",
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "COMSPEC": os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
    }

    report = discover_toolchains(env=fake_env, include_standard_locations=True)
    assert [(j.major_version, j.source) for j in report.java_candidates] == [
        (21, "standard_location")
    ]
    assert {(m.version, m.source) for m in report.maven_candidates} == {
        ("3.8.8", "env:M2_HOME"),
        ("3.9.9", "standard_location"),
    }


def test_setup_cli_missing_java_only_reports_static_only_and_missing_java(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _isolate_toolchain_env(monkeypatch)
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    mvn39 = _create_fake_maven(tmp_path / "mvn39", "3.9.9", forced_java_version="21.0.5")

    code = setup_cli.main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--config-dir",
            str(cfg_dir),
            "--data-dir",
            str(data_dir),
            "--add-maven",
            str(mvn39),
            "--no-standard-locations",
            "--json",
            "--no-write-state",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["readiness_state"] == "ready_static_only"
    assert len(payload["toolchains"]["java_candidates"]) == 0
    assert len(payload["toolchains"]["maven_candidates"]) == 1
    assert any("Java/JDK" in note for note in payload["diagnostics"])


def test_windows_standard_java_and_maven_roots_include_c_tools() -> None:
    import java_architecture_explorer.setup.toolchains as tc

    win_java_roots = tc._standard_java_roots(system_name="Windows", env={})
    win_maven_roots = tc._standard_maven_roots(system_name="Windows", env={})
    assert pathlib.Path(r"C:\tools") in win_java_roots
    assert pathlib.Path(r"C:\tools") in win_maven_roots


def test_configurable_additional_discovery_dirs_are_bounded_depth(
    tmp_path: pathlib.Path,
) -> None:
    custom_root = tmp_path / "custom_tools_root"
    jdk21 = _create_fake_java(custom_root / "jdk-21.0.13.1+2", "21.0.13.1", include_jdeprscan=True)
    mvn36 = _create_fake_maven(custom_root / "apache-maven-3.6.3", "3.6.3")
    # Depth 3 nested folder must NOT be scanned (bounded depth <= 2, no unrestricted disk scans)
    _create_fake_java(
        custom_root / "level1" / "level2" / "too_deep_jdk",
        "17.0.12",
    )

    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    mgr = ToolchainManager(
        storage_paths=resolve_app_storage_paths(
            config_dir_override=cfg_dir, data_dir_override=data_dir
        ),
        env={
            "PATH": "",
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
            "COMSPEC": os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
        },
    )
    mgr.add_discovery_dir(custom_root)

    report = mgr.discover(include_standard_locations=False)
    assert [(j.major_version, j.source) for j in report.java_candidates] == [
        (21, "configured_search_dir")
    ]
    assert [(m.version, m.source) for m in report.maven_candidates] == [
        ("3.6.3", "configured_search_dir")
    ]
    assert pathlib.Path(report.java_candidates[0].home_dir).resolve() == jdk21.resolve()
    assert pathlib.Path(report.maven_candidates[0].home_dir or "").resolve() == mvn36.resolve()

    # Also verify JAE_TOOL_SEARCH_DIRS env var discovery
    env_report = discover_toolchains(
        env={
            "PATH": "",
            "JAE_TOOL_SEARCH_DIRS": str(custom_root),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
            "COMSPEC": os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
        },
        include_standard_locations=False,
    )
    assert [j.major_version for j in env_report.java_candidates] == [21]
    assert [m.version for m in env_report.maven_candidates] == ["3.6.3"]


def test_windows_batch_invocation_blocks_cmd_injection_and_allows_plus_and_unicode(
    tmp_path: pathlib.Path,
) -> None:
    import java_architecture_explorer.setup.toolchains as tc

    assert tc._validate_windows_batch_args(
        [r"C:\tools\apache-maven-3.6.3\bin\mvn.cmd", "-version"]
    ) is None
    assert tc._validate_windows_batch_args(
        [r"C:\tools\JAE Prüf Space 目录\jdk-21.0.13.1+2\bin\mvn.cmd", "-version"]
    ) is None

    for malicious in (
        [r"C:\tools\bad&calc\mvn.cmd", "-version"],
        [r"C:\tools\mvn.cmd", "-version & echo PWNED"],
        [r"C:\tools\mvn.cmd", "-version|whoami"],
        [r"C:\tools\mvn.cmd", "%TEMP%"],
        [r"C:\tools\mvn.cmd", "-version\ncalc"],
    ):
        err = tc._validate_windows_batch_args(malicious)
        assert err is not None and "unsafe cmd.exe metacharacter" in err

    # Real invocation test for '+' in path (matching C:\tools\jdk-21.0.13.1+2 style)
    plus_jdk = _create_fake_java(tmp_path / "jdk-21.0.13.1+2", "21.0.13.1", include_jdeprscan=True)
    res = validate_java_installation(plus_jdk)
    assert res.valid is True
    assert res.major_version == 21


def test_unverified_maven_wrapper_never_produces_ready_full(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    jdk8 = _create_fake_java(tmp_path / "jdk8", "1.8.0_514")

    project_dir = tmp_path / "project_with_wrapper"
    props_file = project_dir / ".mvn" / "wrapper" / "maven-wrapper.properties"
    props_file.parent.mkdir(parents=True, exist_ok=True)
    props_file.write_text(
        "distributionUrl=https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.9/apache-maven-3.9.9-bin.zip\n",
        encoding="utf-8",
    )
    sentinel = project_dir / "WRAPPER_RAN.txt"
    wrapper_exe = _write_exec_script(
        project_dir / "mvnw",
        win_body=f'@echo off\r\necho RAN > "{sentinel}"\r\nexit /b 0\r\n',
        posix_body=f'echo RAN > "{sentinel}"\nexit 0\n',
    )

    mgr = ToolchainManager(
        storage_paths=resolve_app_storage_paths(
            config_dir_override=cfg_dir, data_dir_override=data_dir
        )
    )
    mgr.select_manual_java(jdk8, persist=True)
    mgr.select_manual_maven(wrapper_exe, persist=True, allow_execute_wrapper=False)
    mgr.save_profile(
        ToolchainProfile(
            name="Java 8 Wrapper",
            target_java_major=8,
            java_home=str(jdk8),
            maven_path=str(wrapper_exe),
            allow_project_wrapper=False,
        ),
        set_active=True,
    )

    profile_res = mgr.validate_named_profile("Java 8 Wrapper")
    assert profile_res.compatible is True
    assert profile_res.verified_for_execution is False
    assert not sentinel.exists()

    code = setup_cli.main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--project-root",
            str(project_dir),
            "--config-dir",
            str(cfg_dir),
            "--data-dir",
            str(data_dir),
            "--no-standard-locations",
            "--json",
            "--no-write-state",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["readiness_state"] == "ready_static_only"
    assert payload["profiles"]["Java 8 Wrapper"]["verified_for_execution"] is False
    assert any("Unverified Maven wrappers" in note for note in payload["diagnostics"])
    assert not sentinel.exists()
