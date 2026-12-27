"""Tests for T06 desktop GUI shell/wizard and T07 execution safety & evidence contract."""

from __future__ import annotations

import json
import os
import pathlib
import sys
import threading
import time

import pytest

from java_architecture_explorer.core import (
    AnalysisRunLogger,
    CancellationToken,
    ConsentGate,
    ConsentRequiredError,
    EvidenceRecord,
    EvidenceSource,
    Observation,
    ObservationStatus,
    REDACTED_TOKEN,
    RunState,
    SecretRedactor,
    UnsafeXMLError,
    compute_directory_sha256_manifest,
    run_safe_subprocess,
    safe_parse_xml_file,
    safe_parse_xml_string,
)
from java_architecture_explorer.setup import resolve_app_storage_paths


# --- T07 Execution Safety & Evidence Contract Tests ---


def test_evidence_and_observation_serialization_roundtrip() -> None:
    rec = EvidenceRecord(
        source=EvidenceSource.MAVEN_RESOLVED,
        provenance="pom.xml:42",
        status=ObservationStatus.VERIFIED,
        tool_version="Apache Maven 3.9.9 / Java 21.0.5",
        command="mvn -o dependency:tree",
        limitation="Offline local repository only",
    )
    obs = Observation(
        observation_id="dep-conflict-1",
        category="dependency_conflict",
        title="Version conflict on commons-io",
        summary="2.11.0 selected over 2.6",
        severity="warning",
        source=EvidenceSource.MAVEN_RESOLVED,
        status=ObservationStatus.VERIFIED,
        evidence=(rec,),
        attributes={"resolved": "2.11.0", "conflicting": ["2.6"]},
    )
    restored = Observation.from_dict(obs.to_dict())
    assert restored == obs
    assert restored.evidence[0].source == EvidenceSource.MAVEN_RESOLVED
    assert restored.evidence[0].status == ObservationStatus.VERIFIED


def test_consent_gate_blocks_unapproved_subprocess(tmp_path: pathlib.Path) -> None:
    sentinel = tmp_path / "should_not_exist.txt"
    gate = ConsentGate(tool_name="mvn", approved=False)
    with pytest.raises(ConsentRequiredError):
        run_safe_subprocess(
            [sys.executable, "-c", f"open(r'{sentinel}', 'w').write('ran')"],
            cwd=tmp_path,
            consent_gate=gate,
        )
    assert not sentinel.exists()


def test_safe_subprocess_timeout_cancellation_bounds_and_redaction(
    tmp_path: pathlib.Path,
) -> None:
    secret_val = "SuperSecretToken_987654321"
    redactor = SecretRedactor(extra_secrets=[secret_val])
    gate = ConsentGate(tool_name="python-test", approved=True)

    # 1. Bounded output + secret redaction
    res = run_safe_subprocess(
        [
            sys.executable,
            "-c",
            f"print('https://alice:mypass@repo.internal/m2 token={secret_val}'); print('X' * 5000)",
        ],
        cwd=tmp_path,
        max_output_bytes=2048,
        consent_gate=gate,
        redactor=redactor,
    )
    assert res.returncode == 0
    assert res.truncated is True
    assert secret_val not in res.stdout
    assert "mypass" not in res.stdout
    assert REDACTED_TOKEN in res.stdout

    # 2. Timeout enforcement
    timeout_res = run_safe_subprocess(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        cwd=tmp_path,
        timeout_seconds=0.3,
        consent_gate=gate,
    )
    assert timeout_res.timed_out is True

    # 3. Cooperative cancellation
    token = CancellationToken()

    def cancel_soon() -> None:
        time.sleep(0.2)
        token.cancel()

    threading.Thread(target=cancel_soon, daemon=True).start()
    cancel_res = run_safe_subprocess(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        cwd=tmp_path,
        timeout_seconds=10.0,
        cancel_token=token,
        consent_gate=gate,
    )
    assert cancel_res.cancelled is True


def test_safe_xml_blocks_xxe_and_billion_laughs(tmp_path: pathlib.Path) -> None:
    xxe = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        "<project><name>&xxe;</name></project>"
    )
    with pytest.raises(UnsafeXMLError):
        safe_parse_xml_string(xxe, "xxe.xml")

    billion_laughs = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE lolz ['
        '<!ENTITY lol "lol">'
        '<!ENTITY lol2 "&lol;&lol;&lol;&lol;">'
        "]><project>&lol2;</project>"
    )
    bad_file = tmp_path / "bomb.xml"
    bad_file.write_text(billion_laughs, encoding="utf-8")
    with pytest.raises(UnsafeXMLError):
        safe_parse_xml_file(bad_file)

    good_file = tmp_path / "good.xml"
    good_file.write_text("<project><artifactId>demo</artifactId></project>", encoding="utf-8")
    root = safe_parse_xml_file(good_file)
    assert root.tag == "project"


def test_redaction_and_local_run_logger_write_outside_source(tmp_path: pathlib.Path) -> None:
    source_repo = tmp_path / "analyzed_java_repo"
    source_repo.mkdir()
    (source_repo / "pom.xml").write_text("<project/>", encoding="utf-8")
    before_hashes = compute_directory_sha256_manifest(source_repo)

    storage = resolve_app_storage_paths(
        config_dir_override=tmp_path / "app_cfg",
        data_dir_override=tmp_path / "app_data",
    )
    redactor = SecretRedactor(extra_secrets=["SEEDED_SECRET_XYZ_123"])
    logger = AnalysisRunLogger(storage_paths=storage, redactor=redactor)
    logger.log_event(
        "INFO",
        "Using Authorization: Bearer abc.def.ghi and <password>topsecret</password> SEEDED_SECRET_XYZ_123",
        {"repo_url": "https://user:pass123@nexus.local/maven", "api_key": "k-99999"},
    )
    log_path = logger.finish(RunState.PARTIAL, "Static scan complete; Maven not run.")

    assert log_path.is_file()
    assert source_repo not in log_path.parents
    log_text = log_path.read_text(encoding="utf-8")
    for leaked in ("abc.def.ghi", "topsecret", "SEEDED_SECRET_XYZ_123", "pass123", "k-99999"):
        assert leaked not in log_text
    assert REDACTED_TOKEN in log_text
    lines = [json.loads(line) for line in log_text.splitlines() if line.strip()]
    assert lines[-1]["details"]["run_state"] == "partial"

    # Analyzed source repo hashes unchanged
    assert compute_directory_sha256_manifest(source_repo) == before_hashes


# --- T06 Desktop Shell & First-Run Wizard Offscreen Qt Smoke Tests ---


def test_t06_desktop_shell_starts_without_java_maven_and_persists_settings(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from java_architecture_explorer.ui import MainWindow, STATIC_ONLY_LABEL

    app = QApplication.instance() or QApplication([])
    assert app is not None

    storage = resolve_app_storage_paths(
        config_dir_override=tmp_path / "gui_cfg",
        data_dir_override=tmp_path / "gui_data",
    )

    # 1. Launches cleanly with no Java/Maven present -> static-only readiness
    win = MainWindow(storage_paths=storage, include_standard_locations=False)
    try:
        assert win.current_readiness_state == "ready_static_only"
        assert win.tabs.currentIndex() == 0  # Prerequisites wizard active on first run
        assert win.catalog_list.count() >= 1  # Uses shared catalog from ToolchainInstaller

        # 2. Proceed in static-only mode without CLI
        win.proceed_static_only()
        assert win.static_only_acknowledged is True
        assert win.profile_combo.currentText() == STATIC_ONLY_LABEL
        assert win.tabs.currentWidget() is win.explorer_tab

        # 3. Select project and save a profile via Settings tab
        fake_proj = tmp_path / "demo_proj"
        fake_proj.mkdir()
        win.set_project_root(fake_proj)

        win.settings_profile_name.setText("Java 21")
        win.settings_target_major.setCurrentText("21")
        win.settings_active_profiles.setText("dev,weblogic")
        win.save_profile_from_settings()

        # 4. Runtime distinction bar keeps Maven JVM, compiler, and bytecode separate
        win.update_runtime_distinction(
            maven_jvm_version="21.0.5",
            compiler_target="1.8",
            observed_bytecode_majors=(52, 65),
        )
        assert "21.0.5" in win.maven_jvm_label.text()
        assert "target=1.8" in win.compiler_target_label.text()
        assert "52, 65" in win.bytecode_label.text()
    finally:
        win.close()

    # 5. Reopen a second MainWindow -> persisted settings & last project restored!
    win2 = MainWindow(storage_paths=storage, include_standard_locations=False)
    try:
        assert pathlib.Path(win2.project_path_edit.text()).resolve() == fake_proj.resolve()
        assert "Java 21" in [
            win2.profile_combo.itemText(i) for i in range(win2.profile_combo.count())
        ]
    finally:
        win2.close()
