"""Pure-unittest tests for toolchain parsing, isolated Java 8/21 profiles, Maven/JDK consent, and env checks."""

from __future__ import annotations

import os
import pathlib
import stat
import sys
import tempfile
import unittest

from java_architecture_explorer.analyzers import (
    build_configuration_inventory,
    discover_jdk_capabilities,
    discover_maven_project,
    parse_pom_files,
    run_java_version_inspection,
    run_jdk_compatibility_analysis,
    run_maven_resolution,
)
from java_architecture_explorer.core import (
    ConsentGate,
    ConsentRequiredError,
    ObservationStatus,
    compute_directory_sha256_manifest,
)
from java_architecture_explorer.setup import (
    ProfileSwitchManager,
    ToolchainManager,
    evaluate_environment,
    minimum_java_for_maven,
    parse_java_version_output,
    parse_maven_version_output,
    resolve_app_storage_paths,
    validate_java_installation,
    validate_maven_installation,
    validate_toolchain_combination,
)
from tests.unit.test_archives_bytecode_integrations import make_class_bytes, make_jar_bytes

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"


def write_exec_script(path_base: pathlib.Path, *, win_body: str, posix_body: str) -> pathlib.Path:
    path_base.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        target = path_base.with_suffix(".cmd")
        target.write_text(win_body, encoding="utf-8")
        return target
    target = path_base
    target.write_text("#!/usr/bin/env bash\n" + posix_body, encoding="utf-8")
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return target


def create_fake_java(
    home_dir: pathlib.Path,
    version_str: str,
    *,
    include_javac: bool = True,
    include_jdeps: bool = False,
    include_jdeprscan: bool = False,
) -> pathlib.Path:
    bin_dir = home_dir / "bin"
    write_exec_script(
        bin_dir / "java",
        win_body=(
            "@echo off\r\n"
            f'echo openjdk version "{version_str}" 2024-10-15 1>&2\r\n'
            "echo OpenJDK Runtime Environment Temurin 1>&2\r\n"
            "exit /b 0\r\n"
        ),
        posix_body=(
            f'echo \'openjdk version "{version_str}" 2024-10-15\' >&2\n'
            "echo 'OpenJDK Runtime Environment Temurin' >&2\n"
            "exit 0\n"
        ),
    )
    if include_javac:
        write_exec_script(
            bin_dir / "javac",
            win_body=f"@echo off\r\necho javac {version_str}\r\nexit /b 0\r\n",
            posix_body=f"echo 'javac {version_str}'\nexit 0\n",
        )
    if include_jdeps:
        write_exec_script(
            bin_dir / "jdeps",
            win_body="@echo off\r\necho app.jar -> java.base\r\nexit /b 0\r\n",
            posix_body="echo 'app.jar -> java.base'\nexit 0\n",
        )
    if include_jdeprscan:
        write_exec_script(
            bin_dir / "jdeprscan",
            win_body="@echo off\r\necho Scanning jar app.jar\r\nexit /b 0\r\n",
            posix_body="echo 'Scanning jar app.jar'\nexit 0\n",
        )
    return home_dir


def create_fake_maven(home_dir: pathlib.Path, maven_ver: str) -> pathlib.Path:
    helper = home_dir / "_fake_mvn_ver.py"
    helper.parent.mkdir(parents=True, exist_ok=True)
    helper.write_text(
        f"import os\n"
        f"jh = os.environ.get('JAVA_HOME', '')\n"
        f"jver = '21.0.5' if '21' in jh else '1.8.0_432'\n"
        f"print('Apache Maven {maven_ver} (fake)')\n"
        f"print(r'Maven home: {home_dir}')\n"
        f"print(f'Java version: {{jver}}, vendor: Temurin, runtime: {{jh}}')\n",
        encoding="utf-8",
    )
    write_exec_script(
        home_dir / "bin" / "mvn",
        win_body=f'@echo off\r\n"{sys.executable}" "{helper}" %*\r\nexit /b 0\r\n',
        posix_body=f'"{sys.executable}" "{helper}" "$@"\nexit 0\n',
    )
    return home_dir


class TestToolchainsAndProfiles(unittest.TestCase):
    def test_environment_readiness_requires_only_python_stdlib(self) -> None:
        readiness = evaluate_environment(REPO_ROOT)
        self.assertEqual(readiness.readiness_state, "ready_static_only")
        self.assertTrue(readiness.python_supported)
        self.assertTrue(all(c.ok for c in readiness.import_checks))

    def test_version_parsers_and_minimum_java_for_maven(self) -> None:
        raw, major, _ = parse_java_version_output('openjdk version "1.8.0_514"\nOpenJDK')
        self.assertEqual((raw, major), ("1.8.0_514", 8))
        raw21, major21, _ = parse_java_version_output('openjdk version "21.0.5"\nOpenJDK')
        self.assertEqual((raw21, major21), ("21.0.5", 21))

        m_info = parse_maven_version_output(
            "Apache Maven 3.9.9\nMaven home: /opt/mvn\nJava version: 21.0.5, vendor: Temurin, runtime: /opt/jdk21\n"
        )
        self.assertEqual(m_info["version"], "3.9.9")
        self.assertEqual(m_info["effective_java_major"], 21)
        self.assertEqual(minimum_java_for_maven((3, 9)), 8)
        self.assertEqual(minimum_java_for_maven((4, 0)), 17)

    def test_wrapper_never_executed_and_isolated_java8_21_profile_switching(self) -> None:
        global_java_before = os.environ.get("JAVA_HOME")
        global_path_before = os.environ.get("PATH")

        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            # Non-executing Maven wrapper safety check
            sentinel = tmp / "wrapper_ran.txt"
            proj = tmp / "wrapped_proj"
            (proj / ".mvn" / "wrapper").mkdir(parents=True)
            (proj / ".mvn" / "wrapper" / "maven-wrapper.properties").write_text(
                "distributionUrl=https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.9/apache-maven-3.9.9-bin.zip\n",
                encoding="utf-8",
            )
            wrapper_exe = write_exec_script(
                proj / "mvnw",
                win_body=f'@echo off\r\necho ran > "{sentinel}"\r\nexit /b 0\r\n',
                posix_body=f'echo ran > "{sentinel}"\nexit 0\n',
            )
            w_res = validate_maven_installation(wrapper_exe, allow_execute_wrapper=False)
            self.assertTrue(w_res.is_wrapper)
            self.assertFalse(w_res.trusted_for_execution)
            self.assertFalse(sentinel.exists())

            # Isolated Java 8 -> Java 21 -> Java 8 switching
            jdk8 = create_fake_java(tmp / "jdk-8", "1.8.0_432", include_jdeps=True, include_jdeprscan=False)
            jdk21 = create_fake_java(tmp / "jdk-21", "21.0.5", include_jdeps=True, include_jdeprscan=True)
            mvn39 = create_fake_maven(tmp / "mvn-3.9.9", "3.9.9")

            # Verify JRE vs JDK detection
            jre_only = create_fake_java(tmp / "jre-only", "1.8.0_432", include_javac=False)
            self.assertEqual(validate_java_installation(jre_only).kind, "JRE")
            self.assertEqual(validate_java_installation(jdk8).kind, "JDK")

            paths = resolve_app_storage_paths(
                config_dir_override=tmp / "cfg",
                data_dir_override=tmp / "data",
            )
            mgr = ToolchainManager(storage_paths=paths)
            switcher = ProfileSwitchManager(mgr)
            switcher.configure_profile(name="Java 8", target_java_major=8, java_home=jdk8, maven_path=mvn39)
            switcher.configure_profile(name="Java 21", target_java_major=21, java_home=jdk21, maven_path=mvn39)

            ctx8 = switcher.switch_active_profile("Java 8", run_live_maven_check=True)
            self.assertEqual(ctx8.runtime_distinction.maven_jvm_major, 8)
            ctx21 = switcher.switch_active_profile("Java 21", run_live_maven_check=True)
            self.assertEqual(ctx21.runtime_distinction.maven_jvm_major, 21)
            ctx8_back = switcher.switch_active_profile("Java 8", run_live_maven_check=True)
            self.assertEqual(ctx8_back.runtime_distinction.maven_jvm_major, 8)

            self.assertEqual(os.environ.get("JAVA_HOME"), global_java_before)
            self.assertEqual(os.environ.get("PATH"), global_path_before)

            # JDK compatibility consent & Java 8 jdeprscan=not_supported check
            jar8 = tmp / "sample-j8.jar"
            jar8.write_bytes(make_jar_bytes({"com/example/App.class": make_class_bytes(52)}))
            with self.assertRaises(ConsentRequiredError):
                run_jdk_compatibility_analysis([jar8], ctx21, ConsentGate(tool_name="jdeps", approved=False))

            caps8 = discover_jdk_capabilities(ctx8.validation.java)
            self.assertTrue(caps8.supports_jdeps)
            self.assertFalse(caps8.supports_jdeprscan)

            res8 = run_jdk_compatibility_analysis([jar8], ctx8, ConsentGate(tool_name="jdeps", approved=True))
            self.assertEqual(res8.jdeps_status, ObservationStatus.VERIFIED)
            self.assertEqual(res8.jdeprscan_status, ObservationStatus.NOT_SUPPORTED)

            struct = discover_maven_project(FIXTURE_ROOT)
            parsed = parse_pom_files([pathlib.Path(m.pom_path) for m in struct.reactor_modules], FIXTURE_ROOT)
            build_inv = build_configuration_inventory(parsed)
            rep21 = run_java_version_inspection(
                context=ctx21,
                build_inventories=build_inv,
                artifact_paths=[jar8],
                jdk_consent_gate=ConsentGate(tool_name="jdeps/jdeprscan", approved=True),
            )
            self.assertTrue(any("never guarantees runtime compatibility" in o.summary.lower() for o in rep21.observations))

            # Maven resolution consent block
            with self.assertRaises(ConsentRequiredError):
                run_maven_resolution(
                    FIXTURE_ROOT, ctx21, ConsentGate(tool_name="mvn", approved=False), storage_paths=paths
                )

            # Maven 4 + Java 8 incompatibility check
            mvn4 = create_fake_maven(tmp / "mvn-4.0.0", "4.0.0")
            incompat = validate_toolchain_combination(
                java=validate_java_installation(jdk8),
                maven=validate_maven_installation(mvn4),
                run_live_maven_check=False,
            )
            self.assertFalse(incompat.compatible)
            self.assertEqual(compute_directory_sha256_manifest(FIXTURE_ROOT), compute_directory_sha256_manifest(FIXTURE_ROOT))


if __name__ == "__main__":
    unittest.main()
