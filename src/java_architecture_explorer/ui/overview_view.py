"""Simplified Overview screen: first-screen launcher, executive summary card, and grouped findings."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from java_architecture_explorer.analyzers.archive_inspector import JAVA_MAJOR_VERSION_MAP
from java_architecture_explorer.ui.analysis_views import ArtifactsAndCodeWidget
from java_architecture_explorer.ui.dialogs import EvidenceJsonDialog
from java_architecture_explorer.ui.view_models import OverviewSummaryViewModel


class _MetricTile(QFrame):
    """Compact metric card with label and prominent value."""

    def __init__(self, title: str, initial_value: str = "—", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("metricTile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(3)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("metricTitle")
        self.value_label = QLabel(initial_value)
        self.value_label.setObjectName("metricValue")
        self.value_label.setWordWrap(True)
        self.value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)

    def set_value(self, text: str, tooltip: str = "") -> None:
        self.value_label.setText(text)
        if tooltip:
            self.setToolTip(tooltip)
            self.value_label.setToolTip(tooltip)


class OverviewWidget(QWidget):
    """Tab 1: Clean first screen + post-analysis executive summary card + grouped duplicates card."""

    openDependenciesRequested = Signal()
    openMigrationRequested = Signal()
    openReportsRequested = Signal()
    openAdvancedSettingsRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._summary_vm: OverviewSummaryViewModel | None = None
        self._raw_overview_payload: dict[str, Any] = {}
        self._advanced_mode: bool = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        container = QWidget()
        self._main_layout = QVBoxLayout(container)
        self._main_layout.setContentsMargins(18, 16, 18, 18)
        self._main_layout.setSpacing(14)
        scroll.setWidget(container)

        # ------------------------------------------------------------------
        # 1. Simple First Screen Card (Project selector + Java profile + Analyze Project + Advanced Settings)
        # ------------------------------------------------------------------
        self.launcher_card = QFrame()
        self.launcher_card.setObjectName("cardFrame")
        launcher_layout = QVBoxLayout(self.launcher_card)
        launcher_layout.setContentsMargins(18, 16, 18, 16)
        launcher_layout.setSpacing(10)

        title_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.hero_title = QLabel("Analyze a Java / Maven Project")
        self.hero_title.setObjectName("sectionTitle")
        self.hero_subtitle = QLabel(
            "Read-only analysis of Maven modules, dependencies, packaged artifacts, duplicate classes, and Java 8 / 21 migration readiness."
        )
        self.hero_subtitle.setObjectName("mutedText")
        self.hero_subtitle.setWordWrap(True)
        title_col.addWidget(self.hero_title)
        title_col.addWidget(self.hero_subtitle)
        title_row.addLayout(title_col, stretch=1)

        self.advanced_settings_link = QPushButton("Advanced Settings")
        self.advanced_settings_link.setObjectName("linkButton")
        self.advanced_settings_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.advanced_settings_link.clicked.connect(self.openAdvancedSettingsRequested.emit)
        title_row.addWidget(self.advanced_settings_link, alignment=Qt.AlignmentFlag.AlignTop)
        launcher_layout.addLayout(title_row)

        # Row: Project folder selector
        folder_row = QHBoxLayout()
        folder_lbl = QLabel("Project folder:")
        folder_lbl.setMinimumWidth(100)
        self.project_path_edit = QLineEdit()
        self.project_path_edit.setPlaceholderText("Choose a Maven project folder (analyzed read-only)...")
        self.browse_project_btn = QPushButton("Browse...")
        folder_row.addWidget(folder_lbl)
        folder_row.addWidget(self.project_path_edit, stretch=1)
        folder_row.addWidget(self.browse_project_btn)
        launcher_layout.addLayout(folder_row)

        # Row: Java profile selector + primary Analyze Project CTA
        action_row = QHBoxLayout()
        prof_lbl = QLabel("Java profile:")
        prof_lbl.setMinimumWidth(100)
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(220)

        self.run_static_btn = QPushButton("Analyze Project")
        self.run_static_btn.setObjectName("primaryButton")
        self.run_static_btn.setMinimumHeight(34)
        self.run_static_btn.setMinimumWidth(160)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.setEnabled(False)

        action_row.addWidget(prof_lbl)
        action_row.addWidget(self.profile_combo)
        action_row.addSpacing(12)
        action_row.addWidget(self.run_static_btn)
        action_row.addWidget(self.cancel_btn)
        action_row.addStretch(1)
        launcher_layout.addLayout(action_row)

        self._main_layout.addWidget(self.launcher_card)

        # ------------------------------------------------------------------
        # 2. Post-Analysis Project Summary Card (hidden until first analysis)
        # ------------------------------------------------------------------
        self.summary_card = QFrame()
        self.summary_card.setObjectName("cardFrame")
        self.summary_card.setVisible(False)
        sum_layout = QVBoxLayout(self.summary_card)
        sum_layout.setContentsMargins(18, 16, 18, 16)
        sum_layout.setSpacing(12)

        header_row = QHBoxLayout()
        header_text_col = QVBoxLayout()
        header_text_col.setSpacing(2)
        self.summary_project_title = QLabel("Project Summary")
        self.summary_project_title.setObjectName("sectionTitle")
        self.summary_status_reason = QLabel("")
        self.summary_status_reason.setObjectName("mutedText")
        self.summary_status_reason.setWordWrap(True)
        header_text_col.addWidget(self.summary_project_title)
        header_text_col.addWidget(self.summary_status_reason)
        header_row.addLayout(header_text_col, stretch=1)

        self.overall_status_badge = QLabel("Ready")
        self.overall_status_badge.setObjectName("statusBadge")
        self.overall_status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_row.addWidget(self.overall_status_badge, alignment=Qt.AlignmentFlag.AlignTop)
        sum_layout.addLayout(header_row)

        # 4x2 grid of crisp summary metrics (all 8 required fields!)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        self.tile_modules = _MetricTile("Modules")
        self.tile_dependencies = _MetricTile("Dependencies")
        self.tile_artifacts = _MetricTile("Artifacts")
        self.tile_java_files = _MetricTile("Java files")
        self.tile_duplicates = _MetricTile("Duplicate classes")
        self.tile_profile = _MetricTile("Java profile used")
        self.tile_compiler = _MetricTile("Compiler source / target")
        self.tile_bytecode = _MetricTile("Bytecode versions")

        grid.addWidget(self.tile_modules, 0, 0)
        grid.addWidget(self.tile_dependencies, 0, 1)
        grid.addWidget(self.tile_artifacts, 0, 2)
        grid.addWidget(self.tile_java_files, 0, 3)
        grid.addWidget(self.tile_duplicates, 1, 0)
        grid.addWidget(self.tile_profile, 1, 1)
        grid.addWidget(self.tile_compiler, 1, 2)
        grid.addWidget(self.tile_bytecode, 1, 3)
        sum_layout.addLayout(grid)

        # Integrations + quick navigation row
        nav_row = QHBoxLayout()
        self.integrations_summary_label = QLabel("")
        self.integrations_summary_label.setObjectName("mutedText")
        self.integrations_summary_label.setWordWrap(True)
        nav_row.addWidget(self.integrations_summary_label, stretch=1)

        self.goto_deps_btn = QPushButton("View Module Graph")
        self.goto_deps_btn.clicked.connect(self.openDependenciesRequested.emit)
        self.goto_migration_btn = QPushButton("Java / WebLogic Status")
        self.goto_migration_btn.clicked.connect(self.openMigrationRequested.emit)
        self.goto_reports_btn = QPushButton("Export Report")
        self.goto_reports_btn.clicked.connect(self.openReportsRequested.emit)

        nav_row.addWidget(self.goto_deps_btn)
        nav_row.addWidget(self.goto_migration_btn)
        nav_row.addWidget(self.goto_reports_btn)
        sum_layout.addLayout(nav_row)

        self._main_layout.addWidget(self.summary_card)

        # ------------------------------------------------------------------
        # 3. Grouped Duplicate Classes & Artifacts Card (hidden until analysis)
        # ------------------------------------------------------------------
        self.artifacts_widget = ArtifactsAndCodeWidget(self)
        self.artifacts_widget.setVisible(False)
        self._main_layout.addWidget(self.artifacts_widget)

        # ------------------------------------------------------------------
        # 4. Advanced Details Card (hidden by default; toggled via Advanced Details mode)
        # ------------------------------------------------------------------
        self.advanced_details_card = QFrame()
        self.advanced_details_card.setObjectName("cardFrame")
        self.advanced_details_card.setVisible(False)
        adv_layout = QVBoxLayout(self.advanced_details_card)
        adv_layout.setContentsMargins(16, 14, 16, 14)
        adv_layout.setSpacing(8)

        adv_header = QHBoxLayout()
        adv_title = QLabel("Advanced Runtime & Provenance Details")
        adv_title.setObjectName("cardTitle")
        self.view_overview_json_btn = QPushButton("View Evidence JSON")
        self.view_overview_json_btn.clicked.connect(self.open_overview_json)
        adv_header.addWidget(adv_title)
        adv_header.addStretch(1)
        adv_header.addWidget(self.view_overview_json_btn)
        adv_layout.addLayout(adv_header)

        # Explicit 3-way runtime/compiler/bytecode labels (also referenced by T06/M2 tests)
        self.maven_jvm_label = QLabel("Maven JVM: Not configured")
        self.compiler_target_label = QLabel("Compiler config: Not analyzed")
        self.bytecode_label = QLabel("Observed bytecode: Not analyzed")
        for lbl in (self.maven_jvm_label, self.compiler_target_label, self.bytecode_label):
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl.setStyleSheet("color: #334155;")
            adv_layout.addWidget(lbl)

        self._main_layout.addWidget(self.advanced_details_card)
        self._main_layout.addStretch(1)

    @property
    def summary_view_model(self) -> OverviewSummaryViewModel | None:
        return self._summary_vm

    def set_advanced_mode(self, enabled: bool) -> None:
        self._advanced_mode = bool(enabled)
        self.advanced_details_card.setVisible(self._advanced_mode)

    def set_summary(
        self,
        vm: OverviewSummaryViewModel,
        *,
        raw_payload: dict[str, Any] | None = None,
    ) -> None:
        """Render the executive post-analysis summary card."""
        self._summary_vm = vm
        self._raw_overview_payload = raw_payload or {}
        self.summary_card.setVisible(True)
        self.artifacts_widget.setVisible(True)

        self.summary_project_title.setText(f"{vm.project_name} — Project Overview")
        self.summary_status_reason.setText(vm.status_reason)

        # Badge styling by overall status
        self.overall_status_badge.setText(vm.overall_status)
        if vm.overall_status == "Ready":
            style = "background-color:#dcfce7;color:#166534;border:1px solid #86efac;border-radius:12px;padding:4px 12px;font-weight:700;"
        elif vm.overall_status == "Attention Required":
            style = "background-color:#fef3c7;color:#92400e;border:1px solid #fcd34d;border-radius:12px;padding:4px 12px;font-weight:700;"
        else:
            style = "background-color:#f1f5f9;color:#334155;border:1px solid #cbd5e1;border-radius:12px;padding:4px 12px;font-weight:700;"
        self.overall_status_badge.setStyleSheet(style)

        self.tile_modules.set_value(f"{vm.module_count:,}")
        self.tile_dependencies.set_value(f"{vm.dependency_count:,}")
        art_tip = (
            f"{vm.top_level_artifact_count} top-level archive(s), {vm.artifact_count} total including nested JARs."
            if vm.artifact_count
            else "No built JAR/WAR/EAR archives found."
        )
        self.tile_artifacts.set_value(f"{vm.artifact_count:,}", tooltip=art_tip)
        self.tile_java_files.set_value(f"{vm.java_file_count:,}")
        self.tile_duplicates.set_value(f"{vm.duplicate_class_count:,}")
        self.tile_profile.set_value(vm.java_profile_used)
        self.tile_compiler.set_value(vm.compiler_source_target)
        bc_tip = (
            "Observed class file major versions: "
            + ", ".join(f"{m} ({JAVA_MAJOR_VERSION_MAP.get(m, '?')})" for m in vm.observed_bytecode_majors)
            if vm.observed_bytecode_majors
            else "No built classes inspected."
        )
        self.tile_bytecode.set_value(vm.bytecode_versions_summary, tooltip=bc_tip)

        if vm.integrations_summary:
            self.integrations_summary_label.setText(
                "Detected technologies: " + ", ".join(vm.integrations_summary)
            )
        else:
            self.integrations_summary_label.setText("No integration technologies detected statically.")

    def open_overview_json(self) -> None:
        if not self._raw_overview_payload and self._summary_vm is None:
            return
        payload = self._raw_overview_payload or {
            "project_name": self._summary_vm.project_name if self._summary_vm else "",
            "overall_status": self._summary_vm.overall_status if self._summary_vm else "",
        }
        dlg = EvidenceJsonDialog("Project Overview", payload, parent=self)
        dlg.exec()
