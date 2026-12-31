"""Deterministic view-model and offscreen PySide6 UI tests for the simplified progressive-disclosure UX."""

from __future__ import annotations

import pathlib
import time

import pytest

from java_architecture_explorer.analyzers.archive_inspector import ArchiveInventory
from java_architecture_explorer.analyzers.build_config import (
    CompilerSettings,
    ModuleBuildInventory,
)
from java_architecture_explorer.analyzers.bytecode_inspector import (
    BytecodeSummary,
    DuplicateClassFinding,
)
from java_architecture_explorer.analyzers.java_source_scanner import JavaSourceAnalysis
from java_architecture_explorer.analyzers.project_discovery import ProjectStructure
from java_architecture_explorer.analyzers.runtime_importer import RuntimeEvidenceReport
from java_architecture_explorer.analyzers.weblogic_inspector import WebLogicInspectionResult
from java_architecture_explorer.core.evidence import EvidenceSource, ObservationStatus
from java_architecture_explorer.setup import resolve_app_storage_paths
from java_architecture_explorer.setup.config_store import ToolchainProfile
from java_architecture_explorer.setup.toolchains import (
    JavaInstallation,
    MavenInstallation,
    ToolchainCompatibilityResult,
)
from java_architecture_explorer.ui.view_models import (
    build_grouped_duplicate_summary,
    build_migration_status_rows,
    build_overview_summary,
    build_simplified_graph_view,
    humanize_label,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"


def _make_validated_profile(
    major: int, raw_java: str, maven_ver: str
) -> tuple[ToolchainProfile, ToolchainCompatibilityResult]:
    prof = ToolchainProfile(
        name=f"Java {major}",
        target_java_major=major,
        java_home=f"/opt/jdk-{major}",
        maven_path="/opt/maven/bin/mvn",
    )
    java_cand = JavaInstallation(
        home_dir=f"/opt/jdk-{major}",
        java_executable=f"/opt/jdk-{major}/bin/java",
        javac_executable=f"/opt/jdk-{major}/bin/javac",
        jar_executable=None,
        jdeps_executable=None,
        jdeprscan_executable=None,
        kind="JDK",
        raw_version=raw_java,
        major_version=major,
        vendor_summary="Temurin",
        source="configured",
        valid=True,
    )
    mvn_cand = MavenInstallation(
        home_dir="/opt/maven",
        mvn_executable="/opt/maven/bin/mvn",
        version=maven_ver,
        major_minor=(3, 6),
        effective_java_version=raw_java,
        effective_java_major=major,
        effective_java_home=f"/opt/jdk-{major}",
        is_wrapper=False,
        trusted_for_execution=True,
        wrapper_properties_version=None,
        source="configured",
        valid=True,
    )
    val = ToolchainCompatibilityResult(
        compatible=True,
        verified_for_execution=True,
        java=java_cand,
        maven=mvn_cand,
        effective_java_executable=f"/opt/jdk-{major}/bin/java",
        effective_javac_executable=f"/opt/jdk-{major}/bin/javac",
        effective_mvn_executable="/opt/maven/bin/mvn",
        effective_maven_java_version=raw_java,
        effective_maven_java_major=major,
    )
    return prof, val


def _make_synthetic_1706_duplicates() -> tuple[list[ArchiveInventory], BytecodeSummary]:
    """Generate 1,706 duplicate classes across exactly 12 distinct libraries with mixed severities."""
    lib_names = [f"com.vendor:lib-{i:02d}:1.0.0" for i in range(1, 13)]
    inventories: list[ArchiveInventory] = []
    for idx, coord in enumerate(lib_names, start=1):
        art_name = f"lib-{idx:02d}-1.0.0.jar"
        locs = [f"app.war!/WEB-INF/lib/{art_name}"]
        if idx >= 9:
            locs.append(f"admin.war!/WEB-INF/lib/{art_name}")
        for loc in locs:
            inventories.append(
                ArchiveInventory(
                    archive_path=f"/tmp/{loc}",
                    display_location=loc,
                    archive_type="jar",
                    sha256=f"sha-{idx:02d}",
                    size_bytes=1024,
                    manifest={},
                    maven_coordinates=(coord,),
                    coordinate_source="pom_properties",
                    class_entries=(),
                    embedded_archives=(),
                    ear_modules=(),
                    web_inf_classes_count=0,
                    warnings=(),
                    errors=(),
                    evidence=(),
                )
            )

    dups: list[DuplicateClassFinding] = []
    # 100 Critical (different hashes across lib-01 & lib-02)
    for i in range(100):
        dups.append(
            DuplicateClassFinding(
                fqcn=f"com.conflict.CriticalClass{i}",
                multi_release_version=None,
                occurrences=(
                    {"archive_location": "app.war!/WEB-INF/lib/lib-01-1.0.0.jar", "entry_path": f"C{i}.class", "class_sha256": "aaa", "major_version": 52},
                    {"archive_location": "app.war!/WEB-INF/lib/lib-02-1.0.0.jar", "entry_path": f"C{i}.class", "class_sha256": "bbb", "major_version": 52},
                ),
                identical_hashes=False,
                note="Different hashes.",
                evidence=(),
            )
        )
    # 406 Important (identical hashes across distinct pairs covering lib-03..lib-08)
    for i in range(406):
        a = 3 + (i % 3) * 2
        b = a + 1
        dups.append(
            DuplicateClassFinding(
                fqcn=f"com.overlap.ImportantClass{i}",
                multi_release_version=None,
                occurrences=(
                    {"archive_location": f"app.war!/WEB-INF/lib/lib-{a:02d}-1.0.0.jar", "entry_path": f"I{i}.class", "class_sha256": "same", "major_version": 52},
                    {"archive_location": f"app.war!/WEB-INF/lib/lib-{b:02d}-1.0.0.jar", "entry_path": f"I{i}.class", "class_sha256": "same", "major_version": 52},
                ),
                identical_hashes=True,
                note="Identical hashes across libraries.",
                evidence=(),
            )
        )
    # 1,200 Informational (same library packaged in two WARs across lib-09..lib-12)
    for i in range(1200):
        lib_idx = 9 + (i % 4)
        dups.append(
            DuplicateClassFinding(
                fqcn=f"com.packaged.InfoClass{i}",
                multi_release_version=None,
                occurrences=(
                    {"archive_location": f"app.war!/WEB-INF/lib/lib-{lib_idx:02d}-1.0.0.jar", "entry_path": f"N{i}.class", "class_sha256": "same", "major_version": 52},
                    {"archive_location": f"admin.war!/WEB-INF/lib/lib-{lib_idx:02d}-1.0.0.jar", "entry_path": f"N{i}.class", "class_sha256": "same", "major_version": 52},
                ),
                identical_hashes=True,
                note="Identical hashes in same library.",
                evidence=(),
            )
        )

    assert len(dups) == 1706
    bc = BytecodeSummary(
        total_classes_scanned=8500,
        major_version_counts={52: 8000, 65: 500},
        major_version_labels={52: "Java 8", 65: "Java 21"},
        min_major_version=52,
        max_major_version=65,
        multi_release_entries_count=4,
        duplicate_classes=tuple(dups),
        status=ObservationStatus.VERIFIED,
    )
    return inventories, bc


# ---------------------------------------------------------------------------
# 1. Deterministic View-Model Tests (Grouped Duplicates, Graph Filtering, Status Table, Language)
# ---------------------------------------------------------------------------


def test_grouped_duplicate_summary_1706_across_12_libraries() -> None:
    inventories, bc = _make_synthetic_1706_duplicates()
    grouped = build_grouped_duplicate_summary(inventories, bc)

    assert grouped.total_duplicate_classes == 1706
    assert grouped.affected_library_count == 12
    assert grouped.summary_text == "1,706 duplicate classes found across 12 libraries."
    assert grouped.counts_by_severity == {
        "Critical": 100,
        "Important": 406,
        "Informational": 1200,
    }
    # Grouped by severity & library — compact summary rows instead of 1,706 class rows!
    assert len(grouped.groups) < 20
    assert grouped.groups[0].severity == "Critical"
    assert grouped.groups[0].duplicate_class_count == 100


def test_simplified_graph_view_model_defaults_to_modules_only_and_expands_progressively() -> None:
    full_elements = {
        "nodes": [
            {"data": {"id": "com.example:parent", "artifact_id": "parent", "node_type": "module"}},
            {"data": {"id": "com.example:core", "artifact_id": "core", "node_type": "module"}},
            {"data": {"id": "com.example:web", "artifact_id": "web", "node_type": "module"}},
            {"data": {"id": "commons-io:commons-io", "artifact_id": "commons-io", "version": "2.11.0", "node_type": "library"}},
            {"data": {"id": "org.slf4j:slf4j-api", "artifact_id": "slf4j-api", "version": "2.0.9", "node_type": "library"}},
        ],
        "edges": [
            {"data": {"id": "e1", "source": "com.example:parent", "target": "com.example:core", "edge_type": "reactor_child"}},
            {"data": {"id": "e2", "source": "com.example:web", "target": "com.example:core", "edge_type": "internal_module"}},
            {"data": {"id": "e3", "source": "com.example:core", "target": "commons-io:commons-io", "edge_type": "external_declared"}},
            {"data": {"id": "e4", "source": "com.example:web", "target": "org.slf4j:slf4j-api", "edge_type": "external_declared"}},
        ],
    }

    # Default: strictly Maven modules and module-to-module edges only!
    default_vm = build_simplified_graph_view(full_elements, mode="modules_only")
    assert default_vm.module_count == 3
    assert default_vm.visible_library_count == 0
    assert default_vm.total_library_count == 2
    assert len(default_vm.elements["nodes"]) == 3
    assert all(n["data"]["node_type"] == "module" for n in default_vm.elements["nodes"])
    assert len(default_vm.elements["edges"]) == 2
    # Readable node labels (short artifact names, not full groupId:artifactId)
    short_labels = {n["data"]["short_label"] for n in default_vm.elements["nodes"]}
    assert short_labels == {"parent", "core", "web"}
    # No technical provenance text in visible caption
    assert "not exhaustive transitive closure" not in default_vm.caption
    assert "rendered offline" not in default_vm.caption

    # Expand dependencies for a single module ('web') -> shows ONLY slf4j-api, not commons-io
    expanded_vm = build_simplified_graph_view(
        full_elements, mode="module_expanded", expanded_modules={"com.example:web"}
    )
    assert expanded_vm.visible_library_count == 1
    vis_ids = {n["data"]["id"] for n in expanded_vm.elements["nodes"]}
    assert "org.slf4j:slf4j-api" in vis_ids
    assert "commons-io:commons-io" not in vis_ids

    # Show all libraries (advanced action) -> shows all 3 modules + 2 libraries
    all_vm = build_simplified_graph_view(full_elements, mode="all_libraries")
    assert all_vm.visible_library_count == 2
    assert len(all_vm.elements["nodes"]) == 5
    assert len(all_vm.elements["edges"]) == 4


def test_migration_status_table_rows_java8_java21_weblogic_runtime() -> None:
    p8, v8 = _make_validated_profile(8, "1.8.0_514", "3.6.3")
    p21, v21 = _make_validated_profile(21, "21.0.13.1", "3.6.3")

    build_inv = {
        "com.example:web": ModuleBuildInventory(
            module_id="com.example:web",
            packaging="war",
            declared_compiler=CompilerSettings(
                source="1.8",
                target="1.8",
                release=None,
                evidence_source=EvidenceSource.DECLARED,
                provenance="pom.xml",
            ),
            effective_compiler=None,
            build_plugins=(),
            managed_plugins=(),
            plugin_dependencies=(),
            dependency_scope_counts={},
            active_profiles=(),
            evidence=(),
        )
    }
    wl = WebLogicInspectionResult(
        is_weblogic_project=True,
        descriptors_parsed=("web.xml", "weblogic.xml"),
        prefer_application_packages=("org.slf4j.*",),
        prefer_application_resources=(),
        prefer_web_inf_classes=True,
        library_refs=(),
        context_roots=("/app",),
        configured_resources=("jdbc/AppDS",),
        provided_dependencies=(),
        server_supplied_candidates=("javax.servlet:javax.servlet-api",),
        warnings=(),
        evidence=(),
    )

    rows = build_migration_status_rows(
        profiles={"Java 8": p8, "Java 21": p21},
        profile_validations={"Java 8": v8, "Java 21": v21},
        build_inv=build_inv,
        weblogic=wl,
        runtime_report=None,
        analyzed=True,
    )
    by_area = {r.area: r for r in rows}
    assert by_area["Java 8 profile"].status == "Ready"
    assert by_area["Java 8 profile"].explanation == "JDK and Maven validated"
    assert by_area["Java 21 profile"].status == "Ready"
    assert by_area["Java 21 profile"].explanation == "JDK and Maven validated"
    assert by_area["Compiler target"].status == "Attention"
    assert "Java 8" in by_area["Compiler target"].explanation
    assert by_area["WebLogic descriptors"].status == "Detected"
    assert by_area["WebLogic descriptors"].explanation == "Static descriptors found"
    assert by_area["Runtime evidence"].status == "Not imported"
    assert by_area["Runtime evidence"].explanation == "No runtime logs supplied"

    # Once runtime evidence is imported, status switches cleanly to Imported
    rt = RuntimeEvidenceReport(
        run_label="prod-log",
        java_version="21.0.13.1",
        weblogic_version=None,
        application_identity="web",
        server_libraries=(),
        server_vs_app_overlaps=(),
        observed_class_origins=(),
        runtime_errors=(),
        class_origin_status=ObservationStatus.VERIFIED,
        limitations=(),
        evidence=(),
    )
    rows_after = build_migration_status_rows(
        profiles={"Java 8": p8, "Java 21": p21},
        profile_validations={"Java 8": v8, "Java 21": v21},
        build_inv=build_inv,
        weblogic=wl,
        runtime_report=rt,
        analyzed=True,
    )
    assert {r.area: r for r in rows_after}["Runtime evidence"].status == "Imported"


def test_humanize_label_replaces_technical_enum_tokens() -> None:
    assert humanize_label("archive_observed") == "Found in built archive"
    assert humanize_label("statically_inferred") == "Inferred from project files"
    assert humanize_label("not_run") == "Not run yet"
    assert "archive_observed" not in humanize_label("archive_observed")
    assert "statically_inferred" not in humanize_label("statically_inferred")


def test_overview_summary_overall_status_variants() -> None:
    empty_struct = ProjectStructure(
        project_root="/tmp/empty",
        root_pom_path=None,
        reactor_modules=(),
        conditional_modules=(),
        unrelated_poms=(),
        module_edges=(),
        diagnostics=(),
    )
    empty_bc = BytecodeSummary(
        total_classes_scanned=0,
        major_version_counts={},
        major_version_labels={},
        min_major_version=None,
        max_major_version=None,
        multi_release_entries_count=0,
        duplicate_classes=(),
        status=ObservationStatus.NOT_RUN,
    )
    empty_src = JavaSourceAnalysis(
        files_scanned=0,
        units=(),
        internal_packages=(),
        package_edges=(),
        has_incomplete_wildcards=False,
        limitation=None,
    )
    no_wl = WebLogicInspectionResult(
        is_weblogic_project=False,
        descriptors_parsed=(),
        prefer_application_packages=(),
        prefer_application_resources=(),
        prefer_web_inf_classes=None,
        library_refs=(),
        context_roots=(),
        configured_resources=(),
        provided_dependencies=(),
        server_supplied_candidates=(),
        warnings=(),
        evidence=(),
    )
    incomplete_vm = build_overview_summary(
        project_name="empty",
        project_path="/tmp/empty",
        structure=empty_struct,
        parsed_poms={},
        build_inv={},
        inventories=[],
        bytecode=empty_bc,
        source_analysis=empty_src,
        integrations=(),
        weblogic=no_wl,
        java_profile_used="Java 21",
        cancelled=False,
    )
    assert incomplete_vm.overall_status == "Incomplete"


# ---------------------------------------------------------------------------
# 2. Offscreen PySide6 End-to-End UI Simplification Tests
# ---------------------------------------------------------------------------


def test_ui_4_sections_overview_module_graph_duplicates_migration_advanced_and_no_raw_json(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from java_architecture_explorer.ui import MainWindow

    app = QApplication.instance() or QApplication([])
    assert app is not None

    storage = resolve_app_storage_paths(
        config_dir_override=tmp_path / "ui_cfg",
        data_dir_override=tmp_path / "ui_data",
    )
    win = MainWindow(storage_paths=storage, include_standard_locations=False)
    try:
        # 1. Exactly 4 primary sections with required names
        assert win.tabs.count() == 4
        tab_names = [win.tabs.tabText(i) for i in range(win.tabs.count())]
        assert tab_names == [
            "Overview",
            "Dependencies",
            "Java/WebLogic Migration",
            "Reports",
        ]

        # 2. Simple first screen controls
        assert win.tabs.currentIndex() == 0
        assert win.run_static_btn.text() == "Analyze Project"
        assert win.advanced_settings_link.text() == "Advanced Settings"
        assert win.advanced_details_enabled is False
        assert win.overview_view.advanced_details_card.isVisible() is False
        assert win.graph_view.advanced_controls_widget.isVisible() is False
        assert win.compat_view.advanced_panel.isVisible() is False

        # Run static analysis synchronously for deterministic UI assertions
        win.set_project_root(FIXTURE_ROOT)
        win.run_static_analysis_for_project(FIXTURE_ROOT, synchronous=True)
        app.processEvents()

        # 3. Post-analysis Overview summary card populated with all key fields
        assert win.tabs.currentWidget() is win.overview_tab
        assert win.overview_view.summary_card.isHidden() is False
        vm = win.overview_view.summary_view_model
        assert vm is not None
        assert vm.module_count >= 3
        assert vm.dependency_count >= 5
        assert vm.overall_status in {"Ready", "Attention Required", "Incomplete"}
        assert win.overview_view.overall_status_badge.text() == vm.overall_status
        assert win.overview_view.tile_modules.value_label.text() == str(vm.module_count)
        assert win.overview_view.tile_dependencies.value_label.text() == str(vm.dependency_count)
        assert "1.8" in win.overview_view.tile_compiler.value_label.text()

        # 4. Simplified Graph: default view is module-only (zero external libraries!)
        assert win.graph_view.graph_mode == "modules_only"
        assert win.graph_view.current_view_model.module_count >= 3
        assert win.graph_view.current_view_model.visible_library_count == 0
        assert win.graph_view.current_view_model.total_library_count >= 1
        assert "not exhaustive transitive closure" not in win.graph_view.status_label.text()
        assert "rendered offline" not in win.graph_view.status_label.text()
        assert "addEventListener('resize'" in win.graph_view.last_rendered_html

        # Expand dependencies for a selected module that has external libraries (e.g. web-app)
        web_mod_id = next(
            n["data"]["id"]
            for n in win.graph_view._full_elements["nodes"]
            if n["data"].get("node_type") == "module" and "web-app" in n["data"]["id"]
        )
        win.graph_view.expand_selected_module(web_mod_id)
        assert win.graph_view.graph_mode == "module_expanded"
        assert win.graph_view.current_view_model.visible_library_count >= 1

        # Advanced Details reveals 'Show all libraries' and full expert drawers
        win.set_advanced_details_mode(True)
        assert win.advanced_details_enabled is True
        assert win.overview_view.advanced_details_card.isHidden() is False
        assert win.graph_view.advanced_controls_widget.isHidden() is False
        assert win.compat_view.advanced_panel.isHidden() is False

        win.graph_view.show_all_libraries()
        assert win.graph_view.graph_mode == "all_libraries"
        assert (
            win.graph_view.current_view_model.visible_library_count
            == win.graph_view.current_view_model.total_library_count
        )

        # Reset back to modules-only & default simple mode
        win.graph_view.show_modules_only()
        assert win.graph_view.current_view_model.visible_library_count == 0
        win.set_advanced_details_mode(False)

        # 5. Grouped duplicate classes (test with 1,706 duplicates across 12 libraries!)
        invs_1706, bc_1706 = _make_synthetic_1706_duplicates()
        win.artifacts_view.load_results(
            invs_1706,
            bc_1706,
            JavaSourceAnalysis(0, (), (), (), False, None),
            (),
        )
        assert win.artifacts_view.summary_label.text() == "1,706 duplicate classes found across 12 libraries."
        assert "100" in win.artifacts_view.critical_badge.text()
        assert "406" in win.artifacts_view.important_badge.text()
        assert "1,200" in win.artifacts_view.info_badge.text()
        # Does NOT dump 1,706 rows into the main UI table!
        assert 1 <= win.artifacts_view.grouped_table.rowCount() < 25

        # Clicking Details builds the full 1,706-class searchable dialog on demand
        details_dlg = win.artifacts_view.create_details_dialog()
        assert details_dlg is not None
        assert details_dlg.duplicates_table.rowCount() == 1706
        details_dlg.close()

        # 6. Java/WebLogic Migration status table has all 5 required rows
        assert win.compat_view.status_table.columnCount() == 3
        assert win.compat_view.status_table.rowCount() == 5
        areas = [win.compat_view.status_table.item(r, 0).text() for r in range(5)]
        assert areas == [
            "Java 8 profile",
            "Java 21 profile",
            "Compiler target",
            "WebLogic descriptors",
            "Runtime evidence",
        ]
        # Fixture has compiler target 1.8 and no weblogic.xml descriptor
        status_by_area = {
            win.compat_view.status_table.item(r, 0).text(): win.compat_view.status_table.item(r, 1).text()
            for r in range(5)
        }
        assert status_by_area["Compiler target"] == "Attention"
        assert status_by_area["WebLogic descriptors"] == "Not detected"
        assert status_by_area["Runtime evidence"] == "Not imported"

        # 7. No raw JSON visible by default across Explorer, Migration, and Reports
        top_mod = win.explorer_view.module_tree.topLevelItem(0)
        assert top_mod is not None
        win.explorer_view._on_module_clicked(top_mod, 0)
        mod_detail_txt = win.explorer_view.details_pane.toPlainText()
        assert "{" not in mod_detail_txt
        assert '"module_id"' not in mod_detail_txt
        assert "Maven Module Details" in mod_detail_txt
        assert win.explorer_view.view_evidence_json_btn.isEnabled() is True

        win.explorer_view.module_combo.setCurrentText("ALL MODULES")
        win.explorer_view.dep_table.selectRow(0)
        dep_detail_txt = win.explorer_view.details_pane.toPlainText()
        assert "{" not in dep_detail_txt
        assert '"version_source"' not in dep_detail_txt
        assert "Dependency Details" in dep_detail_txt

        # Migration cards contain readable text, no raw JSON
        assert "{" not in win.compat_view.weblogic_text.toPlainText()
        assert "{" not in win.compat_view.compat_text.toPlainText()

        # Reports snapshot & comparison render readable cards, no raw JSON
        win.snapshots_view.save_current_snapshot()
        snap_txt = win.snapshots_view.output_text.toPlainText()
        assert "{" not in snap_txt
        assert '"normalized_results"' not in snap_txt
        assert "Saved Snapshot" in snap_txt
        assert win.snapshots_view.view_evidence_json_btn.isEnabled() is True

        win.snapshots_view.compare_selected()
        cmp_txt = win.snapshots_view.output_text.toPlainText()
        assert "{" not in cmp_txt
        assert "Snapshot Comparison" in cmp_txt
    finally:
        win.close()
