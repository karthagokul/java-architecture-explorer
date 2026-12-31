"""Simplified 4-section PySide6 MainWindow with progressive disclosure & Light Theme."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from java_architecture_explorer import __version__
from java_architecture_explorer.analyzers.archive_inspector import ArchiveInventory
from java_architecture_explorer.analyzers.build_config import ModuleBuildInventory
from java_architecture_explorer.analyzers.bytecode_inspector import BytecodeSummary
from java_architecture_explorer.analyzers.java_version_workflow import run_java_version_inspection
from java_architecture_explorer.analyzers.maven_resolver import (
    MAVEN_NON_SANDBOX_WARNING,
    run_maven_resolution,
)
from java_architecture_explorer.analyzers.pom_parser import ParsedPom
from java_architecture_explorer.analyzers.project_discovery import ProjectStructure
from java_architecture_explorer.analyzers.runtime_importer import (
    RuntimeEvidenceReport,
    import_runtime_evidence,
)
from java_architecture_explorer.analyzers.weblogic_inspector import WebLogicInspectionResult
from java_architecture_explorer.core.subprocess_runner import CancellationToken, ConsentGate
from java_architecture_explorer.setup.catalog import (
    ToolchainArtifact,
    manual_installation_instructions,
)
from java_architecture_explorer.setup.environment import evaluate_environment
from java_architecture_explorer.setup.installer import (
    InstallConsentRequest,
    ToolchainInstaller,
)
from java_architecture_explorer.setup.manager import ToolchainManager
from java_architecture_explorer.setup.paths import AppStoragePaths, resolve_app_storage_paths
from java_architecture_explorer.setup.profiles import (
    ProfileExecutionContext,
    ProfileSwitchManager,
    RuntimeVersionDistinction,
)
from java_architecture_explorer.setup.toolchains import ToolchainCompatibilityResult
from java_architecture_explorer.storage.snapshot_store import AnalysisSnapshot, SnapshotStore
from java_architecture_explorer.ui.analysis_views import (
    CompatibilityAndWebLogicWidget,
    SnapshotsAndReportsWidget,
)
from java_architecture_explorer.ui.dialogs import AdvancedSettingsDialog
from java_architecture_explorer.ui.explorer_views import ProjectExplorerWidget
from java_architecture_explorer.ui.graph_view import GraphExplorerWidget
from java_architecture_explorer.ui.overview_view import OverviewWidget
from java_architecture_explorer.ui.view_models import (
    OverviewSummaryViewModel,
    build_migration_status_rows,
    build_overview_summary,
)
from java_architecture_explorer.ui.workers import (
    BackgroundTaskWorker,
    StaticAnalysisBundle,
    StaticAnalysisWorker,
    execute_static_analysis_pipeline,
)

STATIC_ONLY_LABEL = "Static-Only (No Java/Maven)"


class MainWindow(QMainWindow):
    """4-section progressive-disclosure desktop UI for Java Architecture Explorer."""

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        storage_paths: AppStoragePaths | None = None,
        include_standard_locations: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.repo_root = (repo_root or Path(__file__).resolve().parents[3]).resolve()
        self.storage_paths = storage_paths or resolve_app_storage_paths()
        self.include_standard_locations = include_standard_locations

        self.toolchain_manager = ToolchainManager(storage_paths=self.storage_paths)
        self.installer = ToolchainInstaller(self.toolchain_manager)
        self.profile_manager = ProfileSwitchManager(self.toolchain_manager)
        self.snapshot_store = SnapshotStore(storage_paths=self.storage_paths)

        self.static_only_acknowledged: bool = False
        self.current_readiness_state: str = "ready_static_only"
        self.current_context: ProfileExecutionContext | None = None
        self.current_runtime_distinction = RuntimeVersionDistinction(
            maven_jvm_version=None,
            maven_jvm_major=None,
            maven_jvm_runtime_path=None,
        )
        self._profile_validations: dict[str, ToolchainCompatibilityResult] = {}
        self._analysis_callbacks: dict[str, Callable[[], None]] = {}
        self._last_project_root: Path | None = None
        self._last_structure: ProjectStructure | None = None
        self._last_parsed_poms: dict[str, ParsedPom] = {}
        self._last_build_inv: dict[str, ModuleBuildInventory] = {}
        self._last_artifact_paths: tuple[Path, ...] = ()
        self._last_inventories: list[ArchiveInventory] = []
        self._last_bytecode: BytecodeSummary | None = None
        self._last_weblogic: WebLogicInspectionResult | None = None
        self._last_runtime_report: RuntimeEvidenceReport | None = None
        self._last_snapshot: AnalysisSnapshot | None = None
        self._last_overview_model: OverviewSummaryViewModel | None = None
        self._active_worker: Any = None
        self._active_cancel_token: CancellationToken | None = None
        self._last_worker_thread_id: int | None = None
        self.advanced_details_enabled: bool = False

        self.setWindowTitle(f"Java Architecture Explorer {__version__}")
        self.resize(1280, 840)

        self._build_settings_dialog()
        self._build_menu_bar()
        self._build_central_ui()
        self._build_status_bar()
        self.refresh_environment_and_profiles()

        cfg = self.toolchain_manager.load_config()
        if cfg.last_project_root:
            self.project_path_edit.setText(cfg.last_project_root)

        self.tabs.setCurrentIndex(0)  # Always land cleanly on Overview

    def _build_settings_dialog(self) -> None:
        self.settings_dialog = AdvancedSettingsDialog(
            manual_guidance=manual_installation_instructions(self.installer.system_name),
            config_file_label=str(self.storage_paths.config_file),
            parent=self,
        )
        # Expose dialog controls directly on MainWindow for seamless API/test compatibility
        self.readiness_banner = self.settings_dialog.readiness_banner
        self.setup_summary_text = self.settings_dialog.setup_summary_text
        self.catalog_list = self.settings_dialog.catalog_list
        self.settings_profile_name = self.settings_dialog.settings_profile_name
        self.settings_target_major = self.settings_dialog.settings_target_major
        self.settings_java_home = self.settings_dialog.settings_java_home
        self.settings_maven_path = self.settings_dialog.settings_maven_path
        self.settings_maven_settings = self.settings_dialog.settings_maven_settings
        self.settings_maven_repo = self.settings_dialog.settings_maven_repo
        self.settings_active_profiles = self.settings_dialog.settings_active_profiles
        self.settings_extra_dir = self.settings_dialog.settings_extra_dir
        self.settings_status_label = self.settings_dialog.settings_status_label

        self.settings_dialog.retry_setup_btn.clicked.connect(self.refresh_environment_and_profiles)
        self.settings_dialog.locate_java_btn.clicked.connect(self.locate_java_manually)
        self.settings_dialog.locate_maven_btn.clicked.connect(self.locate_maven_manually)
        self.settings_dialog.install_catalog_btn.clicked.connect(self.install_selected_catalog_artifact)
        self.settings_dialog.proceed_static_btn.clicked.connect(self.proceed_static_only)
        self.settings_dialog.save_profile_btn.clicked.connect(self.save_profile_from_settings)
        self.settings_dialog.load_profile_btn.clicked.connect(self.load_active_profile_into_settings)

    def _build_menu_bar(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("&File")
        open_act = QAction("&Select Project Folder...", self)
        open_act.setShortcut(QKeySequence("Ctrl+O"))
        open_act.triggered.connect(self.browse_project_folder)
        file_menu.addAction(open_act)

        file_menu.addSeparator()
        exit_act = QAction("E&xit", self)
        exit_act.setShortcut(QKeySequence("Ctrl+Q"))
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        view_menu = menu_bar.addMenu("&View")
        self.advanced_menu_action = QAction("&Advanced Details Mode", self)
        self.advanced_menu_action.setCheckable(True)
        self.advanced_menu_action.toggled.connect(self.set_advanced_details_mode)
        view_menu.addAction(self.advanced_menu_action)

        settings_act = QAction("Advanced &Settings...", self)
        settings_act.setShortcut(QKeySequence("Ctrl+,"))
        settings_act.triggered.connect(self.open_advanced_settings)
        view_menu.addAction(settings_act)

    def _build_central_ui(self) -> None:
        central = QWidget(self)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(10, 8, 10, 8)
        root_layout.setSpacing(6)

        # Exactly FOUR primary sections: Overview, Dependencies, Java/WebLogic Migration, Reports
        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.TabPosition.North)

        # Subtle right-corner toggle for Advanced Details mode (progressive disclosure)
        corner_host = QWidget()
        corner_layout = QHBoxLayout(corner_host)
        corner_layout.setContentsMargins(0, 0, 8, 2)
        self.advanced_toggle = QCheckBox("Advanced Details")
        self.advanced_toggle.setToolTip(
            "Show expert controls: full library graph, Evidence JSON viewers, Maven/JDK command outputs, and runtime provenance."
        )
        self.advanced_toggle.toggled.connect(self.set_advanced_details_mode)
        corner_layout.addWidget(self.advanced_toggle)
        self.tabs.setCornerWidget(corner_host, Qt.Corner.TopRightCorner)

        # 1. Overview (Simple first screen + post-analysis summary card + grouped duplicates)
        self.overview_view = OverviewWidget(self)
        self.overview_tab = self.overview_view
        self.overview_tab = self.overview_view
        self.project_path_edit = self.overview_view.project_path_edit
        self.browse_project_btn = self.overview_view.browse_project_btn
        self.profile_combo = self.overview_view.profile_combo
        self.run_static_btn = self.overview_view.run_static_btn
        self.cancel_btn = self.overview_view.cancel_btn
        self.advanced_settings_link = self.overview_view.advanced_settings_link
        self.artifacts_view = self.overview_view.artifacts_widget
        self.maven_jvm_label = self.overview_view.maven_jvm_label
        self.compiler_target_label = self.overview_view.compiler_target_label
        self.bytecode_label = self.overview_view.bytecode_label

        self.project_path_edit.returnPressed.connect(self._trigger_static_analysis)
        self.browse_project_btn.clicked.connect(self.browse_project_folder)
        self.profile_combo.currentTextChanged.connect(self._on_profile_selected)
        self.run_static_btn.clicked.connect(self._trigger_static_analysis)
        self.cancel_btn.clicked.connect(self.cancel_active_task)
        self.overview_view.openAdvancedSettingsRequested.connect(self.open_advanced_settings)
        self.overview_view.openDependenciesRequested.connect(lambda: self.tabs.setCurrentIndex(1))
        self.overview_view.openMigrationRequested.connect(lambda: self.tabs.setCurrentIndex(2))
        self.overview_view.openReportsRequested.connect(lambda: self.tabs.setCurrentIndex(3))

        # 2. Dependencies (Module-only default graph + readable Dependency Tree & Table)
        self.dependencies_tab = QTabWidget(self)
        self.graph_view = GraphExplorerWidget(self)
        self.explorer_view = ProjectExplorerWidget(self)
        self.explorer_view.dependencySelected.connect(self.graph_view.highlight_library_paths)
        self.explorer_view.moduleExpandRequested.connect(self._expand_module_in_graph)
        self.dependencies_tab.addTab(self.graph_view, "Module Graph")
        self.dependencies_tab.addTab(self.explorer_view, "Dependency Tree && Table")
        self.explorer_tab = self.dependencies_tab  # Back-compat reference

        # 3. Java/WebLogic Migration
        self.compat_view = CompatibilityAndWebLogicWidget(self)
        self.compat_view.bind_handlers(
            on_run_maven=self.run_authorized_maven_resolution,
            on_run_jdk_compat=self.run_authorized_jdk_compatibility,
            on_import_runtime=self.import_runtime_evidence_files,
        )
        self.compat_tab = self.compat_view

        # 4. Reports
        self.snapshots_view = SnapshotsAndReportsWidget(
            self.snapshot_store,
            get_current_snapshot=lambda: self._last_snapshot,
            parent=self,
        )
        self.snapshots_tab = self.snapshots_view

        self.tabs.addTab(self.overview_view, "Overview")
        self.tabs.addTab(self.dependencies_tab, "Dependencies")
        self.tabs.addTab(self.compat_view, "Java/WebLogic Migration")
        self.tabs.addTab(self.snapshots_view, "Reports")

        root_layout.addWidget(self.tabs, stretch=1)
        self.setCentralWidget(central)

    def _build_status_bar(self) -> None:
        status = QStatusBar(self)
        self.setStatusBar(status)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setMaximumWidth(220)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)
        status.addPermanentWidget(self.progress_bar)
        status.showMessage("Ready (read-only analysis)")

    def _expand_module_in_graph(self, module_id: str) -> None:
        self.graph_view.select_module(module_id)
        self.graph_view.expand_selected_module(module_id)
        self.tabs.setCurrentWidget(self.dependencies_tab)
        self.dependencies_tab.setCurrentWidget(self.graph_view)

    def set_advanced_details_mode(self, enabled: bool) -> None:
        """Progressive disclosure toggle exposing expert views, full graph, and Evidence JSON."""
        self.advanced_details_enabled = bool(enabled)
        self.advanced_toggle.blockSignals(True)
        self.advanced_toggle.setChecked(self.advanced_details_enabled)
        self.advanced_toggle.blockSignals(False)
        self.advanced_menu_action.blockSignals(True)
        self.advanced_menu_action.setChecked(self.advanced_details_enabled)
        self.advanced_menu_action.blockSignals(False)

        self.overview_view.set_advanced_mode(self.advanced_details_enabled)
        self.graph_view.set_advanced_mode(self.advanced_details_enabled)
        self.explorer_view.set_advanced_mode(self.advanced_details_enabled)
        self.compat_view.set_advanced_mode(self.advanced_details_enabled)
        self.snapshots_view.set_advanced_mode(self.advanced_details_enabled)

    def open_advanced_settings(self) -> None:
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def register_static_analysis_handler(self, handler: Callable[[], None]) -> None:
        self._analysis_callbacks["static"] = handler

    def set_project_root(self, project_root: str | Path) -> None:
        resolved = str(Path(project_root).expanduser().resolve())
        self.project_path_edit.setText(resolved)
        cfg = self.toolchain_manager.load_config()
        updated = dataclasses.replace(cfg, last_project_root=resolved)
        self.toolchain_manager.store.save(updated)
        self.statusBar().showMessage(f"Selected project (read-only): {resolved}")

    def browse_project_folder(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Select Java/Maven Project Folder (Read-Only)", self.project_path_edit.text()
        )
        if selected:
            self.set_project_root(selected)
            self.run_static_analysis_for_project(Path(selected))

    def update_runtime_distinction(
        self,
        *,
        maven_jvm_version: str | None = None,
        maven_jvm_major: int | None = None,
        maven_jvm_runtime_path: str | None = None,
        compiler_source: str | None = None,
        compiler_target: str | None = None,
        compiler_release: str | None = None,
        observed_bytecode_majors: tuple[int, ...] = (),
    ) -> None:
        self.current_runtime_distinction = RuntimeVersionDistinction(
            maven_jvm_version=maven_jvm_version,
            maven_jvm_major=maven_jvm_major,
            maven_jvm_runtime_path=maven_jvm_runtime_path,
            compiler_source=compiler_source,
            compiler_target=compiler_target,
            compiler_release=compiler_release,
            observed_bytecode_majors=observed_bytecode_majors,
        )
        jvm_txt = maven_jvm_version or "Static-only"
        self.maven_jvm_label.setText(f"Maven JVM: {jvm_txt}")

        comp_parts = [
            f"source={compiler_source}" if compiler_source else "",
            f"target={compiler_target}" if compiler_target else "",
            f"release={compiler_release}" if compiler_release else "",
        ]
        comp_txt = ", ".join(p for p in comp_parts if p) or "Not analyzed"
        self.compiler_target_label.setText(f"Compiler config: {comp_txt}")

        bc_txt = (
            ", ".join(str(m) for m in sorted(set(observed_bytecode_majors)))
            if observed_bytecode_majors
            else "Not analyzed"
        )
        self.bytecode_label.setText(f"Observed bytecode: {bc_txt}")

    def _refresh_migration_status_table(self) -> None:
        cfg = self.toolchain_manager.load_config()
        rows = build_migration_status_rows(
            profiles=cfg.profiles,
            profile_validations=self._profile_validations,
            build_inv=self._last_build_inv,
            weblogic=self._last_weblogic,
            runtime_report=self._last_runtime_report,
            analyzed=self._last_structure is not None,
        )
        self.compat_view.set_status_rows(rows)

    def refresh_environment_and_profiles(self) -> None:
        env_readiness = evaluate_environment(self.repo_root)
        discovery = self.toolchain_manager.discover(
            include_standard_locations=self.include_standard_locations
        )
        cfg = self.toolchain_manager.load_config()

        profile_results = {
            name: self.toolchain_manager.validate_profile(prof, run_live_maven_check=False)
            for name, prof in cfg.profiles.items()
        }
        self._profile_validations = profile_results

        has_verified_profile = any(
            res.compatible and res.verified_for_execution for res in profile_results.values()
        )
        verified_mavens = [
            m
            for m in discovery.maven_candidates
            if not (m.is_wrapper and not m.trusted_for_execution) and m.version
        ]
        if env_readiness.readiness_state == "blocked":
            self.current_readiness_state = "blocked"
        elif has_verified_profile or (discovery.java_candidates and verified_mavens):
            self.current_readiness_state = "ready_full"
        else:
            self.current_readiness_state = "ready_static_only"

        self.readiness_banner.setText(
            f"<b>Readiness:</b> {self.current_readiness_state} | "
            f"<b>Python:</b> {env_readiness.python_version} | "
            f"<b>Java found:</b> {len(discovery.java_candidates)} | "
            f"<b>Maven found:</b> {len(verified_mavens)}"
        )

        lines = [
            f"User config     : {self.storage_paths.config_file}",
            f"Managed tools   : {self.storage_paths.tools_dir}",
            f"Readiness state : {self.current_readiness_state}",
            "",
            f"Valid Java installations ({len(discovery.java_candidates)}):",
        ]
        if discovery.java_candidates:
            for item in discovery.java_candidates:
                lines.append(
                    f"  - [{item.kind} {item.raw_version} | Java {item.major_version}] {item.java_executable}"
                )
        else:
            lines.append("  (none detected — static-only analysis remains available)")

        lines.append("")
        lines.append(f"Valid Maven installations ({len(discovery.maven_candidates)}):")
        if discovery.maven_candidates:
            for item in discovery.maven_candidates:
                ver = item.version or item.wrapper_properties_version or "unverified"
                lines.append(f"  - [Maven {ver}] {item.mvn_executable}")
        else:
            lines.append("  (none detected — static-only analysis remains available)")

        if profile_results:
            lines.append("")
            lines.append("Configured Profiles:")
            for pname, pres in sorted(profile_results.items()):
                lines.append(ToolchainManager.format_effective_executables(pname, pres))

        self.setup_summary_text.setPlainText("\n".join(lines))

        self.catalog_list.clear()
        for art in self.installer.available_catalog():
            self.catalog_list.addItem(
                f"{art.artifact_id} — {art.distribution} {art.version} (~{art.estimated_size_mb:.1f} MiB)"
            )

        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem(STATIC_ONLY_LABEL)
        for pname in sorted(cfg.profiles.keys()):
            self.profile_combo.addItem(pname)
        if cfg.active_profile and cfg.active_profile in cfg.profiles:
            self.profile_combo.setCurrentText(cfg.active_profile)
        else:
            self.profile_combo.setCurrentText(STATIC_ONLY_LABEL)
        self.profile_combo.blockSignals(False)

        self._on_profile_selected(self.profile_combo.currentText())
        self.load_active_profile_into_settings()
        self._refresh_migration_status_table()

    def _on_profile_selected(self, selected_text: str) -> None:
        if not selected_text or selected_text == STATIC_ONLY_LABEL:
            self.current_context = None
            self.update_runtime_distinction(maven_jvm_version="Static-only")
            return
        cfg = self.toolchain_manager.load_config()
        if selected_text not in cfg.profiles:
            return
        ctx = self.profile_manager.switch_active_profile(selected_text, run_live_maven_check=False)
        self.current_context = ctx
        jvm_ver = (
            ctx.validation.effective_maven_java_version
            or (ctx.validation.java.raw_version if ctx.validation.java else None)
            or "Not configured"
        )
        self.update_runtime_distinction(
            maven_jvm_version=jvm_ver,
            maven_jvm_major=ctx.validation.java.major_version if ctx.validation.java else None,
            maven_jvm_runtime_path=ctx.validation.java.home_dir if ctx.validation.java else None,
        )

    def proceed_static_only(self) -> None:
        self.static_only_acknowledged = True
        self.profile_combo.setCurrentText(STATIC_ONLY_LABEL)
        self.settings_dialog.close()
        self.tabs.setCurrentWidget(self.overview_tab)
        self.statusBar().showMessage("Static-only mode active (Java/Maven not required).")

    def locate_java_manually(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select JDK Home Folder")
        if not selected:
            return
        res = self.toolchain_manager.select_manual_java(selected, persist=True)
        if res.valid:
            self.refresh_environment_and_profiles()
            self.statusBar().showMessage(f"Registered {res.kind} {res.raw_version}: {res.home_dir}")
        else:
            QMessageBox.warning(
                self,
                "Invalid Java Directory",
                "\n".join(res.diagnostics) or "Selected folder does not contain a valid Java binary.",
            )

    def locate_maven_manually(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select Maven Home Folder")
        if not selected:
            return
        res = self.toolchain_manager.select_manual_maven(
            selected, persist=True, allow_execute_wrapper=False
        )
        if res.valid:
            self.refresh_environment_and_profiles()
            self.statusBar().showMessage(
                f"Registered Maven ({res.version or 'wrapper'}): {res.mvn_executable}"
            )
        else:
            QMessageBox.warning(
                self,
                "Invalid Maven Directory",
                "\n".join(res.diagnostics) or "Selected folder does not contain a valid Maven binary.",
            )

    def _qt_install_consent(self, req: InstallConsentRequest) -> bool:
        reply = QMessageBox.question(
            self,
            "Approve Toolchain Installation",
            (
                f"Distribution: {req.artifact.distribution}\n"
                f"Version: {req.artifact.version}\n"
                f"License: {req.artifact.license_name}\n"
                f"Source: {req.source_location}\n"
                f"Destination: {req.destination_dir}\n"
                f"Estimated size: ~{req.estimated_size_mb:.1f} MiB\n\n"
                "Global PATH / JAVA_HOME / MAVEN_HOME will NOT be modified.\n"
                "Approve download and verified extraction?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def install_selected_catalog_artifact(self) -> None:
        row = self.catalog_list.currentRow()
        catalog: tuple[ToolchainArtifact, ...] = self.installer.available_catalog()
        if row < 0 or row >= len(catalog):
            QMessageBox.information(
                self, "Select Catalog Entry", "Select a JDK or Maven item from the catalog list first."
            )
            return
        artifact = catalog[row]
        result = self.installer.install_artifact(
            artifact, consent_callback=self._qt_install_consent
        )
        if result.status in {"installed", "already_installed"}:
            self.installer.auto_configure_profiles(
                include_standard_locations=self.include_standard_locations
            )
            self.refresh_environment_and_profiles()
            QMessageBox.information(self, "Toolchain Ready", "\n".join(result.diagnostics))
        elif result.status == "declined":
            self.statusBar().showMessage("Toolchain installation declined; existing tools untouched.")
        else:
            QMessageBox.warning(
                self,
                "Installation Incomplete",
                "\n".join(result.diagnostics)
                + (f"\n\n{result.manual_instructions}" if result.manual_instructions else ""),
            )

    def load_active_profile_into_settings(self) -> None:
        cfg = self.toolchain_manager.load_config()
        target_name = cfg.active_profile or next(iter(cfg.profiles.keys()), None)
        if not target_name or target_name not in cfg.profiles:
            return
        prof = cfg.profiles[target_name]
        self.settings_profile_name.setText(prof.name)
        if prof.target_java_major in (8, 21):
            self.settings_target_major.setCurrentText(str(prof.target_java_major))
        else:
            self.settings_target_major.setCurrentText("Custom")
        self.settings_java_home.setText(prof.java_home or "")
        self.settings_maven_path.setText(prof.maven_path or "")
        self.settings_maven_settings.setText(prof.maven_settings_file or "")
        self.settings_maven_repo.setText(prof.maven_local_repo or "")
        self.settings_active_profiles.setText(",".join(prof.active_maven_profiles))

    def save_profile_from_settings(self) -> None:
        name = self.settings_profile_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Missing Profile Name", "Enter a non-empty profile name.")
            return
        major_txt = self.settings_target_major.currentText()
        target_major = int(major_txt) if major_txt.isdigit() else None
        active_profs = tuple(
            p.strip() for p in self.settings_active_profiles.text().split(",") if p.strip()
        )
        extra_dir = self.settings_extra_dir.text().strip()
        if extra_dir and Path(extra_dir).expanduser().is_dir():
            self.toolchain_manager.add_discovery_dir(extra_dir)
            self.settings_extra_dir.clear()

        self.profile_manager.configure_profile(
            name=name,
            target_java_major=target_major,
            java_home=self.settings_java_home.text().strip() or None,
            maven_path=self.settings_maven_path.text().strip() or None,
            maven_settings_file=self.settings_maven_settings.text().strip() or None,
            maven_local_repo=self.settings_maven_repo.text().strip() or None,
            active_maven_profiles=active_profs,
            set_active=True,
        )
        self.refresh_environment_and_profiles()
        self.settings_status_label.setText(
            f"Saved profile '{name}' to {self.storage_paths.config_file}."
        )

    # --- Background Worker Lifecycle & Analysis Actions ---

    def _set_busy(self, busy: bool, message: str = "", indeterminate: bool = False) -> None:
        self.run_static_btn.setEnabled(not busy)
        self.browse_project_btn.setEnabled(not busy)
        self.compat_view.run_maven_btn.setEnabled(not busy)
        self.compat_view.run_jdk_btn.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self.cancel_btn.setEnabled(busy)
        self.progress_bar.setVisible(busy)
        if busy:
            self.progress_bar.setRange(0, 0 if indeterminate else 100)
            if not indeterminate:
                self.progress_bar.setValue(0)
        if message:
            self.statusBar().showMessage(message)

    def cancel_active_task(self) -> None:
        if self._active_cancel_token is not None:
            self._active_cancel_token.cancel()
            self.cancel_btn.setEnabled(False)
            self.statusBar().showMessage("Cancelling analysis... partial results will be preserved.")

    def _on_worker_progress(self, message: str, percent: int) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(max(0, min(100, percent)))
        self.explorer_view.set_view_state("loading", f"{message} ({percent}%)")
        self.statusBar().showMessage(message)

    def _apply_static_analysis_bundle(self, bundle: StaticAnalysisBundle) -> None:
        self._last_project_root = bundle.project_root
        self._last_worker_thread_id = bundle.worker_thread_id
        self._last_structure = bundle.structure
        self._last_parsed_poms = bundle.parsed_poms
        self._last_build_inv = bundle.build_inv
        self._last_artifact_paths = bundle.artifact_paths
        self._last_inventories = bundle.inventories
        self._last_bytecode = bundle.bytecode
        self._last_weblogic = bundle.weblogic
        self._last_snapshot = bundle.snapshot

        target_major = (
            self.current_context.profile.target_java_major
            if self.current_context is not None
            else None
        )
        overview_vm = build_overview_summary(
            project_name=bundle.project_root.name,
            project_path=str(bundle.project_root),
            structure=bundle.structure,
            parsed_poms=bundle.parsed_poms,
            build_inv=bundle.build_inv,
            inventories=bundle.inventories,
            bytecode=bundle.bytecode,
            source_analysis=bundle.source_analysis,
            integrations=bundle.integrations,
            weblogic=bundle.weblogic,
            java_profile_used=self.profile_combo.currentText(),
            profile_target_major=target_major,
            cancelled=bundle.cancelled,
        )
        self._last_overview_model = overview_vm
        self.overview_view.set_summary(
            overview_vm,
            raw_payload=bundle.snapshot.to_dict() if bundle.snapshot else {},
        )
        self.overview_view.artifacts_widget.load_results(
            bundle.inventories,
            bundle.bytecode,
            bundle.source_analysis,
            bundle.integrations,
        )

        state_label = "cancelled" if bundle.cancelled else ("complete" if overview_vm.module_count else "partial")
        state_note = (
            f"Analysis cancelled; partial results shown ({overview_vm.module_count} modules, "
            f"{overview_vm.dependency_count} dependencies)."
            if bundle.cancelled
            else f"Analyzed {overview_vm.module_count} modules, {overview_vm.dependency_count} dependencies, "
            f"{overview_vm.artifact_count} artifacts, and {overview_vm.java_file_count} Java files."
        )

        self.explorer_view.load_project_data(
            bundle.structure, bundle.parsed_poms, state=state_label, state_note=state_note
        )
        self.graph_view.set_graph_elements(
            bundle.dep_graph.to_cytoscape_elements(), is_static_only=True
        )
        self.compat_view.load_weblogic(bundle.weblogic)
        self.compat_view.load_bytecode_summary(bundle.bytecode)
        self._refresh_migration_status_table()

        self.update_runtime_distinction(
            maven_jvm_version=self.current_runtime_distinction.maven_jvm_version,
            maven_jvm_major=self.current_runtime_distinction.maven_jvm_major,
            maven_jvm_runtime_path=self.current_runtime_distinction.maven_jvm_runtime_path,
            compiler_source=overview_vm.compiler_source,
            compiler_target=overview_vm.compiler_target,
            compiler_release=overview_vm.compiler_release,
            observed_bytecode_majors=overview_vm.observed_bytecode_majors,
        )
        self._active_worker = None
        self._active_cancel_token = None
        self._set_busy(False, state_note)
        self.tabs.setCurrentWidget(self.overview_view)

    def _on_worker_failed(self, error_text: str) -> None:
        self._active_worker = None
        self._active_cancel_token = None
        self._set_busy(False, f"Analysis failed: {error_text}")
        self.explorer_view.set_view_state("failed", error_text)
        QMessageBox.warning(self, "Analysis Error", error_text)

    def _trigger_static_analysis(self) -> None:
        handler = self._analysis_callbacks.get("static")
        if handler is not None:
            handler()
            return
        proj_txt = self.project_path_edit.text().strip()
        if not proj_txt or not Path(proj_txt).is_dir():
            QMessageBox.warning(
                self,
                "Invalid Project Folder",
                f"The selected folder does not exist:\n{proj_txt or '(empty)'}",
            )
            return
        self.set_project_root(proj_txt)
        self.run_static_analysis_for_project(Path(proj_txt))

    def run_static_analysis_for_project(
        self, project_root: Path, *, synchronous: bool = False
    ) -> None:
        if self._active_worker is not None and self._active_worker.isRunning():
            self.statusBar().showMessage("Analysis is already running. Click Cancel to stop it first.")
            return

        resolved_root = project_root.expanduser().resolve()
        self._last_project_root = resolved_root
        self.tabs.setCurrentWidget(self.overview_view)

        active_profs = (
            self.current_context.profile.active_maven_profiles
            if self.current_context is not None
            else ()
        )
        prof_name = self.profile_combo.currentText()
        jvm_ver = self.current_runtime_distinction.maven_jvm_version

        if synchronous:
            bundle = execute_static_analysis_pipeline(
                resolved_root,
                active_profiles=active_profs,
                profile_name=prof_name,
                maven_jvm_version=jvm_ver,
            )
            self._apply_static_analysis_bundle(bundle)
            return

        cancel_token = CancellationToken()
        self._active_cancel_token = cancel_token
        self._set_busy(True, f"Analyzing '{resolved_root.name}'...")

        worker = StaticAnalysisWorker(
            resolved_root,
            active_profiles=active_profs,
            profile_name=prof_name,
            maven_jvm_version=jvm_ver,
            cancel_token=cancel_token,
            parent=self,
        )
        worker.progress.connect(self._on_worker_progress)
        worker.finished_result.connect(self._apply_static_analysis_bundle)
        worker.failed.connect(self._on_worker_failed)
        self._active_worker = worker
        worker.start()

    def run_authorized_maven_resolution(self) -> None:
        if self._active_worker is not None and self._active_worker.isRunning():
            return
        if self._last_project_root is None:
            QMessageBox.information(
                self, "Analyze Project First", "Click Analyze Project before running Maven verification."
            )
            return
        if self.current_context is None:
            QMessageBox.warning(
                self,
                "Java Profile Required",
                "Select a configured Java profile (Java 8 or Java 21) on the Overview screen first.",
            )
            return
        reply = QMessageBox.question(
            self,
            "Approve Maven Dependency Verification",
            f"Run Maven offline (-o) using profile '{self.current_context.profile.name}'?\n\n{MAVEN_NON_SANDBOX_WARNING}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        profile_name = self.current_context.profile.name
        project_root = self._last_project_root
        cancel_token = CancellationToken()
        self._active_cancel_token = cancel_token
        self._set_busy(True, f"Verifying dependencies with Maven ({profile_name})...", indeterminate=True)

        def _work() -> Any:
            live_ctx = self.profile_manager.switch_active_profile(
                profile_name, run_live_maven_check=True
            )
            return run_maven_resolution(
                project_root,
                live_ctx,
                ConsentGate(tool_name="mvn", approved=True),
                allow_online=False,
                use_temp_workspace=True,
                storage_paths=self.storage_paths,
                cancel_token=cancel_token,
            )

        worker = BackgroundTaskWorker(_work, parent=self)

        def _done(res: Any) -> None:
            self._active_worker = None
            self._active_cancel_token = None
            self._set_busy(False, f"Maven verification finished ({res.status.value}).")
            self.compat_view.show_maven_result(res)
            self.tabs.setCurrentWidget(self.compat_view)

        worker.finished_result.connect(_done)
        worker.failed.connect(self._on_worker_failed)
        self._active_worker = worker
        worker.start()

    def run_authorized_jdk_compatibility(self) -> None:
        if self._active_worker is not None and self._active_worker.isRunning():
            return
        if self._last_project_root is None:
            QMessageBox.information(
                self, "Analyze Project First", "Click Analyze Project before checking Java API compatibility."
            )
            return
        if self.current_context is None:
            QMessageBox.warning(
                self,
                "Java Profile Required",
                "Select a configured Java profile (Java 8 or Java 21) on the Overview screen first.",
            )
            return
        reply = QMessageBox.question(
            self,
            "Approve Java API Compatibility Check",
            f"Run JDK compatibility checks on {len(self._last_artifact_paths)} artifact(s) using '{self.current_context.profile.name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        ctx = self.current_context
        build_inv = dict(self._last_build_inv)
        art_paths = self._last_artifact_paths
        invs = list(self._last_inventories)
        cancel_token = CancellationToken()
        self._active_cancel_token = cancel_token
        self._set_busy(True, f"Checking Java API compatibility ({ctx.profile.name})...", indeterminate=True)

        def _work() -> Any:
            return run_java_version_inspection(
                context=ctx,
                build_inventories=build_inv,
                artifact_paths=art_paths,
                archive_inventories=invs,
                jdk_consent_gate=ConsentGate(tool_name="jdeps/jdeprscan", approved=True),
            )

        worker = BackgroundTaskWorker(_work, parent=self)

        def _done(report: Any) -> None:
            self._active_worker = None
            self._active_cancel_token = None
            self._set_busy(False, f"Java API compatibility check finished ({report.profile_name}).")
            self.compat_view.show_jdk_report(report)
            self.tabs.setCurrentWidget(self.compat_view)

        worker.finished_result.connect(_done)
        worker.failed.connect(self._on_worker_failed)
        self._active_worker = worker
        worker.start()

    def import_runtime_evidence_files(
        self, server_inventories: list[Path], log_paths: list[Path]
    ) -> None:
        report = import_runtime_evidence(
            run_label="imported-runtime",
            java_version=self.current_runtime_distinction.maven_jvm_version,
            application_identity=self._last_project_root.name if self._last_project_root else None,
            server_inventory_paths=server_inventories,
            log_paths=log_paths,
            app_archives=self._last_inventories,
        )
        self._last_runtime_report = report
        self.compat_view.show_runtime_report(report)
        self._refresh_migration_status_table()
        self.tabs.setCurrentWidget(self.compat_view)

    def closeEvent(self, event: Any) -> None:
        if self._active_worker is not None and self._active_worker.isRunning():
            self.cancel_active_task()
            self._active_worker.wait(3000)
        self.settings_dialog.close()
        super().closeEvent(event)
