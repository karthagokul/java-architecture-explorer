"""Tests for T04 guided toolchain installer and T05 switchable Java 8/21 profiles."""

from __future__ import annotations

import os
import pathlib
import tarfile
import zipfile

import pytest

from java_architecture_explorer.setup import (
    ArchiveSafetyError,
    InstallConsentRequest,
    ProfileSwitchManager,
    RuntimeVersionDistinction,
    ToolchainArtifact,
    ToolchainInstaller,
    ToolchainManager,
    compute_checksum,
    get_catalog_for_platform,
    parse_checksum_file,
    resolve_app_storage_paths,
    safe_extract_archive,
    verify_archive_checksum,
)
from tests.unit.test_t03_toolchains import _create_fake_java, _create_fake_maven


def _zip_directory(source_dir: pathlib.Path, zip_path: pathlib.Path) -> pathlib.Path:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(source_dir.rglob("*")):
            if item.is_file():
                arcname = f"{source_dir.name}/{item.relative_to(source_dir).as_posix()}"
                zf.write(item, arcname)
    return zip_path


def _make_local_artifact(
    artifact_id: str,
    tool_kind: str,
    java_major: int | None,
    version: str,
    install_subdir: str,
    os_name: str,
) -> ToolchainArtifact:
    return ToolchainArtifact(
        artifact_id=artifact_id,
        tool_kind=tool_kind,
        java_major=java_major,
        distribution=f"Test {tool_kind.upper()}",
        version=version,
        license_name="Test License",
        os_name=os_name,
        architecture="x86_64",
        archive_format="zip",
        url=f"https://example.invalid/{artifact_id}.zip",
        fallback_urls=(),
        checksum_url=f"https://example.invalid/{artifact_id}.zip.sha256.txt",
        checksum_algorithm="sha256",
        expected_checksum=None,
        estimated_size_mb=1.0,
        install_subdir=install_subdir,
    )


def test_catalog_filters_platform_and_rejects_unsupported_arch() -> None:
    win_cat = get_catalog_for_platform("Windows", "AMD64")
    lin_cat = get_catalog_for_platform("Linux", "x86_64")
    assert len(win_cat) == 3
    assert len(lin_cat) == 3
    assert get_catalog_for_platform("Linux", "aarch64") == ()
    assert get_catalog_for_platform("Darwin", "x86_64") == ()


def test_checksum_parsing_and_verification(tmp_path: pathlib.Path) -> None:
    sample = tmp_path / "tool.zip"
    sample.write_bytes(b"deterministic archive payload")
    digest = compute_checksum(sample, "sha256")

    parsed = parse_checksum_file(f"{digest}  tool.zip\n", target_filename="tool.zip")
    assert parsed == digest

    ok, actual = verify_archive_checksum(sample, "sha256", digest)
    assert ok is True
    assert actual == digest

    bad_ok, _ = verify_archive_checksum(sample, "sha256", "0" * 64)
    assert bad_ok is False


def test_safe_extract_rejects_zip_slip_and_escaping_tar_symlinks(tmp_path: pathlib.Path) -> None:
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../../outside.txt", "pwned")

    with pytest.raises(ArchiveSafetyError, match="path traversal"):
        safe_extract_archive(evil_zip, tmp_path / "stage_zip", "zip")

    evil_tar = tmp_path / "evil.tar.gz"
    with tarfile.open(evil_tar, "w:gz") as tf:
        info = tarfile.TarInfo(name="dir/escape_link")
        info.type = tarfile.SYMTYPE
        info.linkname = "../../../etc/passwd"
        tf.addfile(info)

    with pytest.raises(ArchiveSafetyError, match="Escaping symlink"):
        safe_extract_archive(evil_tar, tmp_path / "stage_tar", "tar.gz")


def test_installer_full_lifecycle_consent_checksum_cancel_idempotency_and_autoprofiles(
    tmp_path: pathlib.Path,
) -> None:
    paths = resolve_app_storage_paths(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    isolated_env = {
        "PATH": "",
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "COMSPEC": os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
    }
    mgr = ToolchainManager(storage_paths=paths, env=isolated_env)
    installer = ToolchainInstaller(mgr, architecture="x86_64")
    host_os = installer.system_name

    # Build deterministic fake JDK 8, JDK 21, and Maven 3.9.9 ZIP archives
    jdk8_zip = _zip_directory(
        _create_fake_java(tmp_path / "src_jdk8", "1.8.0_432"), tmp_path / "jdk8.zip"
    )
    jdk21_zip = _zip_directory(
        _create_fake_java(tmp_path / "src_jdk21", "21.0.5", include_jdeprscan=True),
        tmp_path / "jdk21.zip",
    )
    mvn_zip = _zip_directory(
        _create_fake_maven(tmp_path / "src_mvn39", "3.9.9"), tmp_path / "mvn39.zip"
    )

    art_j8 = _make_local_artifact("jdk8-local", "jdk", 8, "8u432-b06", "jdk-8", host_os)
    art_j21 = _make_local_artifact("jdk21-local", "jdk", 21, "21.0.5+11", "jdk-21", host_os)
    art_mvn = _make_local_artifact("mvn39-local", "maven", None, "3.9.9", "maven-3.9.9", host_os)

    # 1. Denied install -> declined, nothing created
    seen_reqs: list[InstallConsentRequest] = []

    def deny(req: InstallConsentRequest) -> bool:
        seen_reqs.append(req)
        return False

    res_deny = installer.install_artifact(
        art_j8,
        consent_callback=deny,
        local_archive_path=jdk8_zip,
        expected_checksum_override=compute_checksum(jdk8_zip, "sha256"),
        offline=True,
    )
    assert res_deny.status == "declined"
    assert len(seen_reqs) == 1
    assert seen_reqs[0].artifact.version == "8u432-b06"
    assert not (paths.tools_dir / "jdk-8").exists()

    # 2. Failed checksum -> rejected before extraction
    res_bad_hash = installer.install_artifact(
        art_j8,
        consent_callback=lambda _: True,
        local_archive_path=jdk8_zip,
        expected_checksum_override="a" * 64,
        offline=True,
    )
    assert res_bad_hash.status == "failed"
    assert any("Checksum verification failed" in d for d in res_bad_hash.diagnostics)
    assert not (paths.tools_dir / "jdk-8").exists()

    # 3. Cancelled install -> cancelled cleanly
    res_cancel = installer.install_artifact(
        art_j8,
        consent_callback=lambda _: True,
        local_archive_path=jdk8_zip,
        expected_checksum_override=compute_checksum(jdk8_zip, "sha256"),
        offline=True,
        is_cancelled=lambda: True,
    )
    assert res_cancel.status == "cancelled"
    assert not (paths.tools_dir / "jdk-8").exists()

    # 4. Offline without local archive -> failed with manual instructions
    res_offline_missing = installer.install_artifact(
        art_j8,
        consent_callback=lambda _: True,
        offline=True,
    )
    assert res_offline_missing.status == "failed"
    assert res_offline_missing.manual_instructions is not None

    # 5. Approved verified installs of JDK 8, JDK 21, and Maven 3.9.9
    before_path = os.environ.get("PATH", "")
    r8 = installer.install_artifact(
        art_j8,
        consent_callback=lambda _: True,
        local_archive_path=jdk8_zip,
        expected_checksum_override=compute_checksum(jdk8_zip, "sha256"),
        offline=True,
    )
    assert r8.status == "installed"
    assert r8.java_info is not None and r8.java_info.major_version == 8

    # 6. Idempotent re-run -> already_installed without asking consent again!
    consent_called_again = False

    def should_not_prompt(_: InstallConsentRequest) -> bool:
        nonlocal consent_called_again
        consent_called_again = True
        return True

    r8_again = installer.install_artifact(
        art_j8,
        consent_callback=should_not_prompt,
        local_archive_path=jdk8_zip,
        expected_checksum_override=compute_checksum(jdk8_zip, "sha256"),
        offline=True,
    )
    assert r8_again.status == "already_installed"
    assert consent_called_again is False

    r21 = installer.install_artifact(
        art_j21,
        consent_callback=lambda _: True,
        local_archive_path=jdk21_zip,
        expected_checksum_override=compute_checksum(jdk21_zip, "sha256"),
        offline=True,
    )
    assert r21.status == "installed"
    assert r21.java_info is not None and r21.java_info.major_version == 21

    rmvn = installer.install_artifact(
        art_mvn,
        consent_callback=lambda _: True,
        local_archive_path=mvn_zip,
        expected_checksum_override=compute_checksum(mvn_zip, "sha256"),
        offline=True,
    )
    assert rmvn.status == "installed"
    assert rmvn.maven_info is not None and rmvn.maven_info.version == "3.9.9"

    # Global PATH was never modified
    assert os.environ.get("PATH", "") == before_path

    # 7. Auto-configure Java 8 and Java 21 profiles
    configured = installer.auto_configure_profiles(include_standard_locations=False)
    assert set(configured.keys()) == {"Java 8", "Java 21"}
    assert mgr.validate_named_profile("Java 8").verified_for_execution is True
    assert mgr.validate_named_profile("Java 21").verified_for_execution is True


def test_t05_consecutive_profile_switching_java8_java21_java8_preserves_settings_and_global_env(
    tmp_path: pathlib.Path,
) -> None:
    paths = resolve_app_storage_paths(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    jdk8 = _create_fake_java(tmp_path / "jdk8", "1.8.0_432")
    jdk21 = _create_fake_java(tmp_path / "jdk21", "21.0.5", include_jdeprscan=True)
    mvn39 = _create_fake_maven(tmp_path / "maven-3.9.9", "3.9.9")
    mvn40 = _create_fake_maven(tmp_path / "maven-4.0.0", "4.0.0")

    mgr = ToolchainManager(storage_paths=paths)
    switcher = ProfileSwitchManager(mgr)

    settings8 = tmp_path / "settings-j8.xml"
    settings21 = tmp_path / "settings-j21.xml"
    repo8 = tmp_path / "m2-j8"
    repo21 = tmp_path / "m2-j21"

    switcher.configure_profile(
        name="Java 8",
        target_java_major=8,
        java_home=jdk8,
        maven_path=mvn39,
        maven_settings_file=settings8,
        maven_local_repo=repo8,
        active_maven_profiles=("weblogic-12c", "legacy"),
        set_active=True,
    )
    switcher.configure_profile(
        name="Java 21",
        target_java_major=21,
        java_home=jdk21,
        maven_path=mvn39,
        maven_settings_file=settings21,
        maven_local_repo=repo21,
        active_maven_profiles=("jakarta-ee",),
        set_active=False,
    )

    global_java_before = os.environ.get("JAVA_HOME")
    global_path_before = os.environ.get("PATH")

    # Consecutive switching: Java 8 -> Java 21 -> Java 8
    ctx_run1 = switcher.switch_active_profile("Java 8", run_live_maven_check=True)
    ctx_run2 = switcher.switch_active_profile("Java 21", run_live_maven_check=True)
    ctx_run3 = switcher.switch_active_profile("Java 8", run_live_maven_check=True)

    assert ctx_run1.ready_for_maven is True
    assert ctx_run1.runtime_distinction.maven_jvm_major == 8
    assert ctx_run1.subprocess_env["JAVA_HOME"] == str(jdk8.resolve())
    assert "-P" in ctx_run1.maven_base_args and "weblogic-12c,legacy" in ctx_run1.maven_base_args
    assert f"-Dmaven.repo.local={repo8}" in ctx_run1.maven_base_args

    assert ctx_run2.ready_for_maven is True
    assert ctx_run2.runtime_distinction.maven_jvm_major == 21
    assert ctx_run2.subprocess_env["JAVA_HOME"] == str(jdk21.resolve())
    assert "jakarta-ee" in ctx_run2.maven_base_args
    assert f"-Dmaven.repo.local={repo21}" in ctx_run2.maven_base_args

    assert ctx_run3.ready_for_maven is True
    assert ctx_run3.runtime_distinction.maven_jvm_major == 8
    assert ctx_run3.subprocess_env["JAVA_HOME"] == str(jdk8.resolve())
    assert switcher.get_active_profile_name() == "Java 8"

    # Global machine environment untouched
    assert os.environ.get("JAVA_HOME") == global_java_before
    assert os.environ.get("PATH") == global_path_before

    # Java 8 profile must reject Maven 4.0.0
    switcher.configure_profile(
        name="Bad Java 8",
        target_java_major=8,
        java_home=jdk8,
        maven_path=mvn40,
    )
    bad_ctx = switcher.switch_active_profile("Bad Java 8", run_live_maven_check=True)
    assert bad_ctx.ready_for_maven is False
    assert any("requires Java 17+" in err for err in bad_ctx.validation.errors)

    # RuntimeVersionDistinction keeps Maven JVM, compiler config, and bytecode distinct
    dist = RuntimeVersionDistinction(
        maven_jvm_version="21.0.5",
        maven_jvm_major=21,
        maven_jvm_runtime_path=str(jdk21),
        compiler_source="1.8",
        compiler_target="1.8",
        observed_bytecode_majors=(52, 65),
    )
    as_dict = dist.to_dict()
    assert as_dict["maven_jvm_major"] == 21
    assert as_dict["compiler_target"] == "1.8"
    assert as_dict["observed_bytecode_majors"] == [52, 65]
