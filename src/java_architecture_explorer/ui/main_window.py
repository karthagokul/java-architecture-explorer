"""PySide6 desktop shell, first-run setup wizard, profile switcher, and settings UI (T06)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from java_architecture_explorer import __version__
from java_architecture_explorer.analyzers.archive_inspector import (
    ArchiveInventory,
    discover_project_artifacts,
    inspect_archive_file,
)
from java_architecture_explorer.analyzers.build_config import (
    ModuleBuildInventory,
    build_configuration_inventory,
)
from java_architecture_explorer.analyzers.bytecode_inspector import (
    BytecodeSummary,
    analyze_bytecode_and_duplicates,
)
from java_architecture_explorer.analyzers.integration_scanner import (
    discover_integration_technologies,
)
from java_architecture_explorer.analyzers.java_source_scanner import scan_java_sources
from java_architecture_explorer.analyzers.java_version_workflow import run_java_version_inspection
from java_architecture_explorer.analyzers.maven_resolver import (
    MAVEN_NON_SANDBOX_WARNING,
    run_maven_resolution,
)
from java_architecture_explorer.analyzers.pom_parser import ParsedPom, parse_pom_files
from java_architecture_explorer.analyzers.project_discovery import (
    ProjectStructure,
    discover_maven_project,
)
from java_architecture_explorer.analyzers.runtime_importer import import_runtime_evidence
from java_architecture_explorer.analyzers.weblogic_inspector import inspect_weblogic_descriptors
from java_architecture_explorer.core.evidence import (
    ObservationStatus,
    RunState,
    compute_source_fingerprint,
)
from java_architecture_explorer.core.subprocess_runner import CancellationToken, ConsentGate
from java_architecture_explorer.graph.dependency_graph import DeclaredDependencyGraph
from java_architecture_explorer.setup.catalog import (
    ToolchainArtifact,
    manual_installation_instructions,
)
from java_architecture_explorer.storage.snapshot_store import (
    AnalysisSnapshot,
    SnapshotStore,
)
from java_architecture_explorer.ui.analysis_views import (
    ArtifactsAndCodeWidget,
    CompatibilityAndWebLogicWidget,
    SnapshotsAndReportsWidget,
)
from java_architecture_explorer.ui.explorer_views import ProjectExplorerWidget
from java_architecture_explorer.ui.graph_view import GraphExplorerWidget
from java_architecture_explorer.ui.workers import (
    BackgroundTaskWorker,
    StaticAnalysisBundle,
    StaticAnalysisWorker,
    execute_static_analysis_pipeline,
)
from java_architecture_explorer.setup.config_store import ToolchainProfile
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

STATIC_ONLY_LABEL = "Static-Only (No Java/Maven)"


class MainWindow(QMainWindow):
    """Primary desktop window integrating shared setup, project analysis, and views."""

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
        self._analysis_callbacks: dict[str, Callable[[], None]] = {}
        self._last_project_root: Path | None = None
        self._last_structure: ProjectStructure | None = None
        self._last_parsed_poms: dict[str, ParsedPom] = {}
        self._last_build_inv: dict[str, ModuleBuildInventory] = {}
        self._last_artifact_paths: tuple[Path, ...] = ()
        self._last_inventories: list[ArchiveInventory] = []
        self._last_bytecode: BytecodeSummary | None = None
        self._last_snapshot: AnalysisSnapshot | None = None
        self._active_worker: Any = None
        self._active_cancel_token: CancellationToken | None = None
        self._last_worker_thread_id: int | None = None

        self.setWindowTitle(f"Java Architecture Explorer {__version__}")
        self.resize(1280, 820)

        self._build_menu_bar()
        self._build_central_ui()
        self._build_status_bar()
        self.refresh_environment_and_profiles()

        # Select persisted last project root if present
        cfg = self.toolchain_manager.load_config()
        if cfg.last_project_root:
            self.project_path_edit.setText(cfg.last_project_root)

        # Open Prerequisites wizard tab automatically when not yet fully configured
        if self.current_readiness_state != "ready_full":
            self.tabs.setCurrentIndex(0)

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

        tools_menu = menu_bar.addMenu("&Tools")
        refresh_act = QAction("&Refresh Toolchains", self)
        refresh_act.setShortcut(QKeySequence("F5"))
        refresh_act.triggered.connect(self.refresh_environment_and_profiles)
        tools_menu.addAction(refresh_act)

        static_act = QAction("Proceed in &Static-Only Mode", self)
        static_act.setShortcut(QKeySequence("Ctrl+Shift+S"))
        static_act.triggered.connect(self.proceed_static_only)
        tools_menu.addAction(static_act)

        view_menu = menu_bar.addMenu("&View")
        settings_act = QAction("&Settings", self)
        settings_act.setShortcut(QKeySequence("Ctrl+,"))
        settings_act.triggered.connect(lambda: self.tabs.setCurrentWidget(self.settings_tab))
        view_menu.addAction(settings_act)

    def _build_central_ui(self) -> None:
        central = QWidget(self)
        root_layout = QVBoxLayout(central)

        # Top toolbar bar: Project picker + Profile selector + Runtime distinction banner
        top_box = QGroupBox("Project and Analysis Profile")
        top_layout = QVBoxLayout(top_box)

        proj_row = QHBoxLayout()
        proj_label = QLabel("&Project Root:")
        self.project_path_edit = QLineEdit()
        self.project_path_edit.setPlaceholderText("Select root folder of a Java/Maven project (read-only)")
        self.project_path_edit.returnPressed.connect(self._trigger_static_analysis)
        proj_label.setBuddy(self.project_path_edit)
        self.browse_project_btn = QPushButton("&Browse...")
        self.browse_project_btn.clicked.connect(self.browse_project_folder)

        prof_label = QLabel("Analysis &Profile:")
        self.profile_combo = QComboBox()
        prof_label.setBuddy(self.profile_combo)
        self.profile_combo.currentTextChanged.connect(self._on_profile_selected)

        self.run_static_btn = QPushButton("Run Static Analysis")
        self.run_static_btn.setObjectName("primaryButton")
        self.run_static_btn.clicked.connect(self._trigger_static_analysis)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_active_task)

        proj_row.addWidget(proj_label)
        proj_row.addWidget(self.project_path_edit, stretch=3)
        proj_row.addWidget(self.browse_project_btn)
        proj_row.addWidget(prof_label)
        proj_row.addWidget(self.profile_combo, stretch=1)
        proj_row.addWidget(self.run_static_btn)
        proj_row.addWidget(self.cancel_btn)
        top_layout.addLayout(proj_row)

        # Explicit T05 three-way runtime distinction bar
        distinction_row = QHBoxLayout()
        self.maven_jvm_label = QLabel("Maven JVM: Not configured")
        self.compiler_target_label = QLabel("Compiler target/release: Not analyzed")
        self.bytecode_label = QLabel("Observed bytecode: Not analyzed")
        for lbl in (self.maven_jvm_label, self.compiler_target_label, self.bytecode_label):
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            distinction_row.addWidget(lbl, stretch=1)
        top_layout.addLayout(distinction_row)

        root_layout.addWidget(top_box)

        # Main workspace tabs (accessible via keyboard Ctrl+Tab / Alt+letter)
        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.TabPosition.North)

        self.wizard_tab = self._build_setup_wizard_tab()
        self.explorer_view = ProjectExplorerWidget(self)
        self.explorer_tab = self.explorer_view
        self.graph_view = GraphExplorerWidget(self)
        self.graph_tab = self.graph_view
        self.explorer_view.dependencySelected.connect(self.graph_view.highlight_library_paths)

        self.artifacts_view = ArtifactsAndCodeWidget(self)
        self.artifacts_tab = self.artifacts_view

        self.compat_view = CompatibilityAndWebLogicWidget(self)
        self.compat_view.bind_handlers(
            on_run_maven=self.run_authorized_maven_resolution,
            on_run_jdk_compat=self.run_authorized_jdk_compatibility,
            on_import_runtime=self.import_runtime_evidence_files,
        )
        self.compat_tab = self.compat_view

        self.snapshots_view = SnapshotsAndReportsWidget(
            self.snapshot_store,
            get_current_snapshot=lambda: self._last_snapshot,
            parent=self,
        )
        self.snapshots_tab = self.snapshots_view
        self.settings_tab = self._build_settings_tab()

        self.tabs.addTab(self.wizard_tab, "1. Setup && Readiness")
        self.tabs.addTab(self.explorer_tab, "2. Project && Dependencies")
        self.tabs.addTab(self.graph_tab, "3. Graph")
        self.tabs.addTab(self.artifacts_tab, "4. Artifacts && Code")
        self.tabs.addTab(self.compat_tab, "5. Compatibility && WebLogic")
        self.tabs.addTab(self.snapshots_tab, "6. Snapshots && Reports")
        self.tabs.addTab(self.settings_tab, "7. Settings")

        root_layout.addWidget(self.tabs, stretch=1)
        self.setCentralWidget(central)

    def _build_placeholder_tab(self, title: str, subtitle: str) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        header = QLabel(f"<b>{title}</b>")
        desc = QLabel(subtitle)
        desc.setWordWrap(True)
        layout.addWidget(header)
        layout.addWidget(desc)
        layout.addStretch(1)
        return widget

    def _build_setup_wizard_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.readiness_banner = QLabel("Readiness: checking...")
        self.readiness_banner.setWordWrap(True)
        layout.addWidget(self.readiness_banner)

        btn_row = QHBoxLayout()
        self.retry_setup_btn = QPushButton("&Retry Discovery")
        self.retry_setup_btn.clicked.connect(self.refresh_environment_and_profiles)

        self.locate_java_btn = QPushButton("Locate &Java Folder...")
        self.locate_java_btn.clicked.connect(self.locate_java_manually)

        self.locate_maven_btn = QPushButton("Locate &Maven Folder...")
        self.locate_maven_btn.clicked.connect(self.locate_maven_manually)

        self.install_catalog_btn = QPushButton("&Install from Catalog...")
        self.install_catalog_btn.clicked.connect(self.install_selected_catalog_artifact)

        self.proceed_static_btn = QPushButton("Proceed in Static-&Only Mode")
        self.proceed_static_btn.clicked.connect(self.proceed_static_only)

        for btn in (
            self.retry_setup_btn,
            self.locate_java_btn,
            self.locate_maven_btn,
            self.install_catalog_btn,
            self.proceed_static_btn,
        ):
            btn_row.addWidget(btn)
        layout.addLayout(btn_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_box = QGroupBox("Discovered Toolchains && Readiness Details")
        left_layout = QVBoxLayout(left_box)
        self.setup_summary_text = QTextEdit()
        self.setup_summary_text.setReadOnly(True)
        left_layout.addWidget(self.setup_summary_text)
        splitter.addWidget(left_box)

        right_box = QGroupBox("Approved Portable Toolchain Catalog (Shared Setup Engine)")
        right_layout = QVBoxLayout(right_box)
        self.catalog_list = QListWidget()
        right_layout.addWidget(self.catalog_list)
        self.manual_guidance_text = QTextEdit()
        self.manual_guidance_text.setReadOnly(True)
        self.manual_guidance_text.setPlainText(
            manual_installation_instructions(self.installer.system_name)
        )
        right_layout.addWidget(self.manual_guidance_text)
        splitter.addWidget(right_box)

        layout.addWidget(splitter, stretch=1)
        return tab

    def _build_settings_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        form_box = QGroupBox("Configure Named Analysis Profile (Per-User Local Config)")
        form = QFormLayout(form_box)

        self.settings_profile_name = QLineEdit("Java 8")
        self.settings_target_major = QComboBox()
        self.settings_target_major.addItems(["8", "21", "Custom"])
        self.settings_java_home = QLineEdit()
        self.settings_maven_path = QLineEdit()
        self.settings_maven_settings = QLineEdit()
        self.settings_maven_repo = QLineEdit()
        self.settings_active_profiles = QLineEdit()
        self.settings_active_profiles.setPlaceholderText("Comma-separated Maven profiles, e.g. dev,weblogic")
        self.settings_extra_dir = QLineEdit()
        self.settings_extra_dir.setPlaceholderText("Optional bounded search directory (depth <= 2)")

        form.addRow("Profile &Name:", self.settings_profile_name)
        form.addRow("Target Java Major:", self.settings_target_major)
        form.addRow("JDK Home:", self.settings_java_home)
        form.addRow("Maven Path:", self.settings_maven_path)
        form.addRow("Maven settings.xml:", self.settings_maven_settings)
        form.addRow("Maven Local Repo:", self.settings_maven_repo)
        form.addRow("Active Maven Profiles:", self.settings_active_profiles)
        form.addRow("Add Discovery Dir:", self.settings_extra_dir)

        action_row = QHBoxLayout()
        self.save_profile_btn = QPushButton("&Save Profile")
        self.save_profile_btn.clicked.connect(self.save_profile_from_settings)
        self.load_profile_btn = QPushButton("&Load Active Profile")
        self.load_profile_btn.clicked.connect(self.load_active_profile_into_settings)
        action_row.addWidget(self.save_profile_btn)
        action_row.addWidget(self.load_profile_btn)
        form.addRow(action_row)

        layout.addWidget(form_box)

        self.settings_status_label = QLabel(
            f"Config file: {self.storage_paths.config_file} (global PATH/JAVA_HOME untouched)"
        )
        self.settings_status_label.setWordWrap(True)
        layout.addWidget(self.settings_status_label)
        layout.addStretch(1)
        return tab

    def _build_status_bar(self) -> None:
        status = QStatusBar(self)
        self.setStatusBar(status)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setMaximumWidth(220)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)
        status.addPermanentWidget(self.progress_bar)
        status.showMessage("Ready (read-only mode against analyzed projects)")

    def register_static_analysis_handler(self, handler: Callable[[], None]) -> None:
        """Allow higher-level controllers (M1+) to bind to the Run Static Analysis button."""
        self._analysis_callbacks["static"] = handler

    def _trigger_static_analysis(self) -> None:
        handler = self._analysis_callbacks.get("static")
        if handler is not None:
            handler()
            return
        proj_txt = self.project_path_edit.text().strip()
        if not proj_txt or not Path(proj_txt).is_dir():
            self.tabs.setCurrentWidget(self.explorer_tab)
            self.explorer_view.set_view_state(
                "empty", f"Folder not found: '{proj_txt or '(empty)'}'. Select a valid Maven project folder."
            )
            QMessageBox.warning(
                self,
                "Invalid Project Folder",
                f"The specified project folder does not exist:\n{proj_txt or '(empty)'}",
            )
            return
        self.set_project_root(proj_txt)
        self.run_static_analysis_for_project(Path(proj_txt))

    def _set_busy(self, busy: bool, message: str = "", indeterminate: bool = False) -> None:
        self.run_static_btn.setEnabled(not busy)
        self.browse_project_btn.setEnabled(not busy)
        self.compat_view.run_maven_btn.setEnabled(not busy)
        self.compat_view.run_jdk_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)
        self.progress_bar.setVisible(busy)
        if busy:
            self.progress_bar.setRange(0, 0 if indeterminate else 100)
            if not indeterminate:
                self.progress_bar.setValue(0)
        if message:
            self.statusBar().showMessage(message)

    def cancel_active_task(self) -> None:
        """Request cooperative cancellation of the active background analysis or subprocess."""
        if self._active_cancel_token is not None:
            self._active_cancel_token.cancel()
            self.cancel_btn.setEnabled(False)
            self.statusBar().showMessage("Cancelling active task... partial results will be preserved.")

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
        self._last_snapshot = bundle.snapshot

        modules_to_parse = (
            bundle.structure.reactor_modules
            if bundle.structure.reactor_modules
            else bundle.structure.all_modules()
        )
        mod_count = len(modules_to_parse)
        dep_count = sum(len(p.dependencies) for p in bundle.parsed_poms.values())

        if bundle.cancelled:
            state_label = "cancelled"
            state_note = (
                f"Static scan cancelled; partial results retained ({mod_count} modules, "
                f"{dep_count} dependencies, {len(bundle.inventories)} artifacts inspected)."
            )
        elif modules_to_parse:
            state_label = "complete"
            state_note = (
                f"Static scan finished: {mod_count} modules, {dep_count} declared dependencies, "
                f"{len(bundle.inventories)} artifacts, {bundle.source_analysis.files_scanned} Java files."
            )
        else:
            state_label = "partial"
            state_note = (
                f"No Maven pom.xml files found under '{bundle.project_root}' "
                f"({len(bundle.inventories)} artifacts, {bundle.source_analysis.files_scanned} Java files)."
            )

        self.explorer_view.load_project_data(
            bundle.structure, bundle.parsed_poms, state=state_label, state_note=state_note
        )
        self.graph_view.set_graph_elements(
            bundle.dep_graph.to_cytoscape_elements(), is_static_only=True
        )
        self.artifacts_view.load_results(
            bundle.inventories, bundle.bytecode, bundle.source_analysis, bundle.integrations
        )
        self.compat_view.load_weblogic(bundle.weblogic)

        chosen_comp = next(
            (
                inv.declared_compiler
                for inv in bundle.build_inv.values()
                if inv.declared_compiler.source
                or inv.declared_compiler.target
                or inv.declared_compiler.release
            ),
            None,
        )
        self.update_runtime_distinction(
            maven_jvm_version=self.current_runtime_distinction.maven_jvm_version,
            maven_jvm_major=self.current_runtime_distinction.maven_jvm_major,
            maven_jvm_runtime_path=self.current_runtime_distinction.maven_jvm_runtime_path,
            compiler_source=chosen_comp.source if chosen_comp else None,
            compiler_target=chosen_comp.target if chosen_comp else None,
            compiler_release=chosen_comp.release if chosen_comp else None,
            observed_bytecode_majors=tuple(sorted(bundle.bytecode.major_version_counts.keys())),
        )
        self._active_worker = None
        self._active_cancel_token = None
        self._set_busy(False, state_note)

    def _on_worker_failed(self, error_text: str) -> None:
        self._active_worker = None
        self._active_cancel_token = None
        self._set_busy(False, f"Analysis failed: {error_text}")
        self.explorer_view.set_view_state("failed", error_text)
        QMessageBox.warning(self, "Analysis Error", error_text)

    def run_static_analysis_for_project(
        self, project_root: Path, *, synchronous: bool = False
    ) -> None:
        """Execute read-only static analysis in a background QThread so the UI never freezes."""
        if self._active_worker is not None and self._active_worker.isRunning():
            self.statusBar().showMessage("An analysis task is already running. Click Cancel to stop it first.")
            return

        resolved_root = project_root.expanduser().resolve()
        self._last_project_root = resolved_root
        self.tabs.setCurrentWidget(self.explorer_tab)
        self.explorer_view.set_view_state("loading", f"Starting background scan of '{resolved_root}'...")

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
        self._set_busy(True, f"Scanning '{resolved_root}' in background...")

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
            self.statusBar().showMessage("Another background task is already running.")
            return
        if self._last_project_root is None:
            QMessageBox.information(self, "Select Project", "Run Static Analysis on a project first.")
            return
        if self.current_context is None:
            QMessageBox.warning(
                self,
                "Profile Required",
                "Select a verified Java/Maven profile (e.g. Java 8 or Java 21) in the top bar first.",
            )
            return
        reply = QMessageBox.question(
            self,
            "Approve Maven Resolution",
            f"Run Maven dependency:tree (-Dverbose) and effective-pom offline (-o) using profile '{self.current_context.profile.name}'?\n\n{MAVEN_NON_SANDBOX_WARNING}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        profile_name = self.current_context.profile.name
        project_root = self._last_project_root
        cancel_token = CancellationToken()
        self._active_cancel_token = cancel_token
        self._set_busy(True, f"Running authorized offline Maven resolution ({profile_name})...", indeterminate=True)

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
            self._set_busy(False, f"Maven resolution finished ({res.status.value}).")
            self.compat_view.show_maven_result(res)
            self.tabs.setCurrentWidget(self.compat_tab)

        worker.finished_result.connect(_done)
        worker.failed.connect(self._on_worker_failed)
        self._active_worker = worker
        worker.start()

    def run_authorized_jdk_compatibility(self) -> None:
        if self._active_worker is not None and self._active_worker.isRunning():
            self.statusBar().showMessage("Another background task is already running.")
            return
        if self._last_project_root is None:
            QMessageBox.information(self, "Select Project", "Run Static Analysis on a project first.")
            return
        if self.current_context is None:
            QMessageBox.warning(
                self,
                "Profile Required",
                "Select a verified Java/Maven profile (e.g. Java 8 or Java 21) in the top bar first.",
            )
            return
        reply = QMessageBox.question(
            self,
            "Approve JDK Compatibility Analysis",
            f"Run jdeps / jdeprscan (where supported) on {len(self._last_artifact_paths)} artifact(s) using profile '{self.current_context.profile.name}'?",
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
        self._set_busy(True, f"Running JDK compatibility checks ({ctx.profile.name})...", indeterminate=True)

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
            self._set_busy(False, f"JDK compatibility check complete ({report.profile_name}).")
            self.compat_view.show_jdk_report(report)
            self.tabs.setCurrentWidget(self.compat_tab)

        worker.finished_result.connect(_done)
        worker.failed.connect(self._on_worker_failed)
        self._active_worker = worker
        worker.start()

    def closeEvent(self, event: Any) -> None:
        if self._active_worker is not None and self._active_worker.isRunning():
            self.cancel_active_task()
            self._active_worker.wait(3000)
        super().closeEvent(event)

    def import_runtime_evidence_files(
        self, server_inventories: list[Path], log_paths: list[Path]
    ) -> None:
        report = import_runtime_evidence(
            run_label="gui-imported-runtime",
            java_version=self.current_runtime_distinction.maven_jvm_version,
            application_identity=self._last_project_root.name if self._last_project_root else None,
            server_inventory_paths=server_inventories,
            log_paths=log_paths,
            app_archives=self._last_inventories,
        )
        self.compat_view.show_runtime_report(report)
        self.tabs.setCurrentWidget(self.compat_tab)

    def set_project_root(self, project_root: str | Path) -> None:
        """Select a project root path and persist it as last_project_root."""
        resolved = str(Path(project_root).expanduser().resolve())
        self.project_path_edit.setText(resolved)
        cfg = self.toolchain_manager.load_config()
        updated = dataclasses.replace(cfg, last_project_root=resolved)
        self.toolchain_manager.store.save(updated)
        self.statusBar().showMessage(f"Selected project (read-only): {resolved}")

    def browse_project_folder(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Select Java/Maven Project Root (Read-Only)", self.project_path_edit.text()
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
        """Update the explicit 3-way runtime/compiler/bytecode readout in the UI."""
        self.current_runtime_distinction = RuntimeVersionDistinction(
            maven_jvm_version=maven_jvm_version,
            maven_jvm_major=maven_jvm_major,
            maven_jvm_runtime_path=maven_jvm_runtime_path,
            compiler_source=compiler_source,
            compiler_target=compiler_target,
            compiler_release=compiler_release,
            observed_bytecode_majors=observed_bytecode_majors,
        )
        jvm_txt = maven_jvm_version or "Not configured / Static-only"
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

    def refresh_environment_and_profiles(self) -> None:
        """Synchronize GUI readiness and discovered toolchains using the shared setup engine."""
        env_readiness = evaluate_environment(self.repo_root)
        discovery = self.toolchain_manager.discover(
            include_standard_locations=self.include_standard_locations
        )
        cfg = self.toolchain_manager.load_config()

        profile_results = {
            name: self.toolchain_manager.validate_profile(prof, run_live_maven_check=False)
            for name, prof in cfg.profiles.items()
        }
        has_verified_profile = any(
            res.compatible and res.verified_for_execution for res in profile_results.values()
        )
        verified_mavens = [
            m for m in discovery.maven_candidates if not (m.is_wrapper and not m.trusted_for_execution) and m.version
        ]
        if env_readiness.readiness_state == "blocked":
            self.current_readiness_state = "blocked"
        elif has_verified_profile or (discovery.java_candidates and verified_mavens):
            self.current_readiness_state = "ready_full"
        else:
            self.current_readiness_state = "ready_static_only"

        self.readiness_banner.setText(
            f"<b>Readiness state:</b> {self.current_readiness_state} | "
            f"<b>Python:</b> {env_readiness.python_version} (.venv={'yes' if env_readiness.in_project_venv else 'no'}) | "
            f"<b>Java found:</b> {len(discovery.java_candidates)} | "
            f"<b>Maven found:</b> {len(verified_mavens)}"
        )

        lines = [
            f"Repository root : {env_readiness.repo_root}",
            f"User config     : {self.storage_paths.config_file}",
            f"Managed tools   : {self.storage_paths.tools_dir}",
            f"Readiness state : {self.current_readiness_state}",
            "",
            f"Valid Java installations ({len(discovery.java_candidates)}):",
        ]
        if discovery.java_candidates:
            for item in discovery.java_candidates:
                lines.append(
                    f"  - [{item.kind} {item.raw_version} | Java {item.major_version} | {item.source}] {item.java_executable}"
                )
        else:
            lines.append("  (none detected — static-only analysis remains available)")

        lines.append("")
        lines.append(f"Valid Maven installations ({len(discovery.maven_candidates)}):")
        if discovery.maven_candidates:
            for item in discovery.maven_candidates:
                ver = item.version or item.wrapper_properties_version or "unverified"
                lines.append(f"  - [Maven {ver} | {item.source}] {item.mvn_executable}")
        else:
            lines.append("  (none detected — static-only analysis remains available)")

        if profile_results:
            lines.append("")
            lines.append("Configured Profiles:")
            for pname, pres in sorted(profile_results.items()):
                lines.append(ToolchainManager.format_effective_executables(pname, pres))

        self.setup_summary_text.setPlainText("\n".join(lines))

        # Populate approved portable catalog
        self.catalog_list.clear()
        for art in self.installer.available_catalog():
            self.catalog_list.addItem(
                f"{art.artifact_id} — {art.distribution} {art.version} (~{art.estimated_size_mb:.1f} MiB)"
            )

        # Populate profile selector combo without firing spurious switches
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

    def _on_profile_selected(self, selected_text: str) -> None:
        if not selected_text or selected_text == STATIC_ONLY_LABEL:
            self.current_context = None
            self.update_runtime_distinction(maven_jvm_version="Static-only (no Maven JVM)")
            return
        cfg = self.toolchain_manager.load_config()
        if selected_text not in cfg.profiles:
            return
        ctx = self.profile_manager.switch_active_profile(selected_text, run_live_maven_check=False)
        self.current_context = ctx
        jvm_ver = (
            ctx.validation.effective_maven_java_version
            or (ctx.validation.java.raw_version if ctx.validation.java else None)
            or "Invalid / Unconfigured"
        )
        self.update_runtime_distinction(
            maven_jvm_version=jvm_ver,
            maven_jvm_major=ctx.validation.java.major_version if ctx.validation.java else None,
            maven_jvm_runtime_path=ctx.validation.java.home_dir if ctx.validation.java else None,
        )

    def proceed_static_only(self) -> None:
        """Allow user to skip missing Java/Maven and proceed immediately in static-only mode."""
        self.static_only_acknowledged = True
        self.profile_combo.setCurrentText(STATIC_ONLY_LABEL)
        self.tabs.setCurrentWidget(self.explorer_tab)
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
        """Invoke shared ToolchainInstaller for the selected catalog item (not a second installer)."""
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
