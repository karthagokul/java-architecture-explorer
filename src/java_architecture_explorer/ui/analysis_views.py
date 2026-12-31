"""Simplified UI widgets for Grouped Artifacts/Duplicates, Java/WebLogic Migration, and Reports."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from java_architecture_explorer.analyzers.archive_inspector import (
    ArchiveInventory,
    JAVA_MAJOR_VERSION_MAP,
)
from java_architecture_explorer.analyzers.bytecode_inspector import BytecodeSummary
from java_architecture_explorer.analyzers.integration_scanner import IntegrationFinding
from java_architecture_explorer.analyzers.java_source_scanner import JavaSourceAnalysis
from java_architecture_explorer.analyzers.java_version_workflow import JavaVersionInspectionReport
from java_architecture_explorer.analyzers.maven_resolver import MavenResolutionResult
from java_architecture_explorer.analyzers.runtime_importer import RuntimeEvidenceReport
from java_architecture_explorer.analyzers.weblogic_inspector import WebLogicInspectionResult
from java_architecture_explorer.reporting.exporters import (
    export_csv_dependencies,
    export_html_report,
    export_json_report,
)
from java_architecture_explorer.storage.snapshot_comparator import compare_snapshots
from java_architecture_explorer.storage.snapshot_store import AnalysisSnapshot, SnapshotStore
from java_architecture_explorer.ui.dialogs import (
    DuplicateAndArtifactDetailsDialog,
    EvidenceJsonDialog,
)
from java_architecture_explorer.ui.view_models import (
    DetailCardSection,
    GroupedDuplicateSummary,
    MigrationStatusRow,
    build_comparison_detail_card,
    build_grouped_duplicate_summary,
    build_snapshot_detail_card,
    humanize_label,
)


class ArtifactsAndCodeWidget(QFrame):
    """Simplified grouped Duplicate Classes & Artifacts card with on-demand Details dialog."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cardFrame")
        self._inventories: list[ArchiveInventory] = []
        self._bytecode: BytecodeSummary | None = None
        self._source_analysis: JavaSourceAnalysis | None = None
        self._integrations: tuple[IntegrationFinding, ...] = ()
        self._grouped_summary: GroupedDuplicateSummary | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        header_row = QHBoxLayout()
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Duplicate Classes & Packaged Artifacts")
        title.setObjectName("cardTitle")
        self.summary_label = QLabel("Analyze a project to inspect built archives and duplicate classes.")
        self.summary_label.setObjectName("mutedText")
        self.summary_label.setWordWrap(True)
        header_col.addWidget(title)
        header_col.addWidget(self.summary_label)
        header_row.addLayout(header_col, stretch=1)

        self.details_btn = QPushButton("Details...")
        self.details_btn.setToolTip("Open the full class-level duplicate list, packaged artifacts, and bytecode breakdown.")
        self.details_btn.setEnabled(False)
        self.details_btn.clicked.connect(self.open_full_details)
        header_row.addWidget(self.details_btn, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header_row)

        # Severity pill strip (Critical / Important / Informational)
        pill_row = QHBoxLayout()
        self.critical_badge = QLabel("Critical: 0")
        self.important_badge = QLabel("Important: 0")
        self.info_badge = QLabel("Informational: 0")
        self.critical_badge.setStyleSheet(
            "background:#fee2e2;color:#991b1b;border:1px solid #fca5a5;border-radius:10px;padding:3px 10px;font-weight:600;font-size:12px;"
        )
        self.important_badge.setStyleSheet(
            "background:#fef3c7;color:#92400e;border:1px solid #fcd34d;border-radius:10px;padding:3px 10px;font-weight:600;font-size:12px;"
        )
        self.info_badge.setStyleSheet(
            "background:#f1f5f9;color:#334155;border:1px solid #cbd5e1;border-radius:10px;padding:3px 10px;font-weight:600;font-size:12px;"
        )
        pill_row.addWidget(self.critical_badge)
        pill_row.addWidget(self.important_badge)
        pill_row.addWidget(self.info_badge)
        pill_row.addStretch(1)
        layout.addLayout(pill_row)

        # Compact grouped table (grouped by severity & library — NEVER thousands of class rows!)
        self.grouped_table = QTableWidget(0, 4)
        self.grouped_table.setHorizontalHeaderLabels(
            ["Severity", "Library", "Duplicate Classes", "Summary"]
        )
        self.grouped_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.grouped_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.grouped_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.grouped_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.grouped_table.setMaximumHeight(230)
        self.grouped_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.grouped_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.grouped_table)

    @property
    def grouped_summary(self) -> GroupedDuplicateSummary | None:
        return self._grouped_summary

    def load_results(
        self,
        inventories: list[ArchiveInventory],
        bytecode: BytecodeSummary,
        source_analysis: JavaSourceAnalysis,
        integrations: tuple[IntegrationFinding, ...],
    ) -> None:
        self._inventories = inventories
        self._bytecode = bytecode
        self._source_analysis = source_analysis
        self._integrations = integrations

        grouped = build_grouped_duplicate_summary(inventories, bytecode)
        self._grouped_summary = grouped

        self.summary_label.setText(grouped.summary_text)
        self.critical_badge.setText(f"Critical: {grouped.counts_by_severity.get('Critical', 0):,}")
        self.important_badge.setText(f"Important: {grouped.counts_by_severity.get('Important', 0):,}")
        self.info_badge.setText(f"Informational: {grouped.counts_by_severity.get('Informational', 0):,}")

        self.details_btn.setEnabled(bool(inventories or bytecode.duplicate_classes or integrations))

        # Populate ONLY grouped library rows (capped for cleanliness; full list via Details button)
        display_groups = grouped.groups[:50]
        self.grouped_table.setVisible(len(display_groups) > 0)
        self.grouped_table.setSortingEnabled(False)
        self.grouped_table.setRowCount(len(display_groups))
        for r, grp in enumerate(display_groups):
            vals = [
                grp.severity,
                grp.library_label,
                f"{grp.duplicate_class_count:,}",
                grp.explanation,
            ]
            for c, val in enumerate(vals):
                cell = QTableWidgetItem(val)
                if c == 0:
                    if grp.severity == "Critical":
                        cell.setForeground(QColor("#b91c1c"))
                    elif grp.severity == "Important":
                        cell.setForeground(QColor("#b45309"))
                    else:
                        cell.setForeground(QColor("#475569"))
                elif c == 1 and grp.sample_classes:
                    cell.setToolTip("Sample classes: " + ", ".join(grp.sample_classes))
                self.grouped_table.setItem(r, c, cell)
        self.grouped_table.setSortingEnabled(True)

    def create_details_dialog(self) -> DuplicateAndArtifactDetailsDialog | None:
        """Instantiate the full class-level details dialog (used by both UI and tests)."""
        if self._bytecode is None:
            return None
        return DuplicateAndArtifactDetailsDialog(
            self._inventories,
            self._bytecode,
            source_analysis=self._source_analysis,
            integrations=self._integrations,
            parent=self,
        )

    def open_full_details(self) -> None:
        dlg = self.create_details_dialog()
        if dlg is not None:
            dlg.exec()


class CompatibilityAndWebLogicWidget(QWidget):
    """Tab 3: Simplified Java/WebLogic Migration screen with status table, readable cards, and Advanced Details."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_run_maven: Callable[[], None] | None = None
        self._on_run_jdk_compat: Callable[[], None] | None = None
        self._on_import_runtime: Callable[[list[Path], list[Path]], None] | None = None

        self._status_rows: tuple[MigrationStatusRow, ...] = ()
        self._weblogic_result: WebLogicInspectionResult | None = None
        self._maven_result: MavenResolutionResult | None = None
        self._jdk_report: JavaVersionInspectionReport | None = None
        self._runtime_report: RuntimeEvidenceReport | None = None
        self._bytecode_summary: BytecodeSummary | None = None
        self._advanced_mode: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)

        # ------------------------------------------------------------------
        # 1. Clear Status Table (Area | Status | Explanation)
        # ------------------------------------------------------------------
        status_card = QFrame()
        status_card.setObjectName("cardFrame")
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(14, 12, 14, 12)
        status_layout.setSpacing(8)

        status_header = QHBoxLayout()
        status_title = QLabel("Java & WebLogic Migration Readiness")
        status_title.setObjectName("cardTitle")
        status_header.addWidget(status_title)
        status_header.addStretch(1)
        self.view_evidence_json_btn = QPushButton("View Evidence JSON")
        self.view_evidence_json_btn.setVisible(False)
        self.view_evidence_json_btn.clicked.connect(self.open_evidence_json)
        status_header.addWidget(self.view_evidence_json_btn)
        status_layout.addLayout(status_header)

        self.status_table = QTableWidget(0, 3)
        self.status_table.setHorizontalHeaderLabels(["Area", "Status", "Explanation"])
        self.status_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.status_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.status_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.status_table.verticalHeader().setVisible(False)
        self.status_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.status_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.status_table.setFixedHeight(190)
        status_layout.addWidget(self.status_table)
        layout.addWidget(status_card)

        # ------------------------------------------------------------------
        # 2. Optional Verification Actions
        # ------------------------------------------------------------------
        btn_row = QHBoxLayout()
        self.run_maven_btn = QPushButton("Verify Maven Dependencies (Offline)")
        self.run_maven_btn.clicked.connect(self._handle_maven)

        self.run_jdk_btn = QPushButton("Check Java API Compatibility")
        self.run_jdk_btn.clicked.connect(self._handle_jdk)

        self.import_runtime_btn = QPushButton("Import Runtime Logs...")
        self.import_runtime_btn.clicked.connect(self._handle_import_runtime)

        btn_row.addWidget(self.run_maven_btn)
        btn_row.addWidget(self.run_jdk_btn)
        btn_row.addWidget(self.import_runtime_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        # ------------------------------------------------------------------
        # 3. Readable Detail Cards (NO raw JSON by default!)
        # ------------------------------------------------------------------
        splitter = QSplitter(Qt.Orientation.Horizontal)

        wl_card = QFrame()
        wl_card.setObjectName("cardFrame")
        wl_layout = QVBoxLayout(wl_card)
        wl_layout.setContentsMargins(12, 10, 12, 10)
        wl_title = QLabel("WebLogic & Deployment Summary")
        wl_title.setObjectName("cardTitle")
        wl_layout.addWidget(wl_title)
        self.weblogic_text = QTextBrowser()
        self.weblogic_text.setOpenExternalLinks(False)
        self.weblogic_text.setHtml(
            "<div style='color:#64748b;'>Analyze a project to inspect optional WebLogic deployment descriptors.</div>"
        )
        wl_layout.addWidget(self.weblogic_text)
        splitter.addWidget(wl_card)

        compat_card = QFrame()
        compat_card.setObjectName("cardFrame")
        compat_layout = QVBoxLayout(compat_card)
        compat_layout.setContentsMargins(12, 10, 12, 10)
        compat_title = QLabel("Compatibility & Runtime Findings")
        compat_title.setObjectName("cardTitle")
        compat_layout.addWidget(compat_title)
        self.compat_text = QTextBrowser()
        self.compat_text.setOpenExternalLinks(False)
        self.compat_text.setHtml(
            "<div style='color:#64748b;'>Optional Maven dependency verification, Java API checks (jdeps / jdeprscan), "
            "and imported server runtime logs will appear here as readable cards.</div>"
        )
        compat_layout.addWidget(self.compat_text)
        splitter.addWidget(compat_card)

        layout.addWidget(splitter, stretch=1)

        # ------------------------------------------------------------------
        # 4. Advanced Details Drawer (Classloader evidence, Bytecode, Command Output)
        # ------------------------------------------------------------------
        self.advanced_panel = QFrame()
        self.advanced_panel.setObjectName("cardFrame")
        self.advanced_panel.setVisible(False)
        adv_layout = QVBoxLayout(self.advanced_panel)
        adv_layout.setContentsMargins(12, 10, 12, 10)
        adv_title = QLabel("Advanced Evidence: WebLogic Classloader, Bytecode & Command Output")
        adv_title.setObjectName("cardTitle")
        adv_layout.addWidget(adv_title)

        self.advanced_evidence_output = QPlainTextEdit()
        self.advanced_evidence_output.setReadOnly(True)
        self.advanced_evidence_output.setMaximumHeight(170)
        self.advanced_evidence_output.setPlaceholderText(
            "WebLogic classloader rules, bytecode major versions, and full Maven/JDK command outputs appear here."
        )
        adv_layout.addWidget(self.advanced_evidence_output)
        layout.addWidget(self.advanced_panel)

    @property
    def status_rows(self) -> tuple[MigrationStatusRow, ...]:
        return self._status_rows

    def set_advanced_mode(self, enabled: bool) -> None:
        self._advanced_mode = bool(enabled)
        self.advanced_panel.setVisible(self._advanced_mode)
        self.view_evidence_json_btn.setVisible(self._advanced_mode)
        if self._advanced_mode:
            self._refresh_advanced_evidence_text()

    def set_status_rows(self, rows: tuple[MigrationStatusRow, ...]) -> None:
        """Render the clean 3-column migration readiness status table."""
        self._status_rows = rows
        self.status_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            area_item = QTableWidgetItem(row.area)
            status_item = QTableWidgetItem(row.status)
            expl_item = QTableWidgetItem(row.explanation)

            if row.status in {"Ready", "Imported"}:
                status_item.setForeground(QColor("#15803d"))
            elif row.status in {"Attention", "Detected"}:
                status_item.setForeground(QColor("#b45309"))
            else:
                status_item.setForeground(QColor("#64748b"))

            if row.tooltip:
                area_item.setToolTip(row.tooltip)
                status_item.setToolTip(row.tooltip)
                expl_item.setToolTip(row.tooltip)

            self.status_table.setItem(r, 0, area_item)
            self.status_table.setItem(r, 1, status_item)
            self.status_table.setItem(r, 2, expl_item)

    def bind_handlers(
        self,
        *,
        on_run_maven: Callable[[], None],
        on_run_jdk_compat: Callable[[], None],
        on_import_runtime: Callable[[list[Path], list[Path]], None],
    ) -> None:
        self._on_run_maven = on_run_maven
        self._on_run_jdk_compat = on_run_jdk_compat
        self._on_import_runtime = on_import_runtime

    def _handle_maven(self) -> None:
        if self._on_run_maven:
            self._on_run_maven()

    def _handle_jdk(self) -> None:
        if self._on_run_jdk_compat:
            self._on_run_jdk_compat()

    def _handle_import_runtime(self) -> None:
        if not self._on_import_runtime:
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Server Library Inventory or Runtime/Classloading Log Files (Read-Only)",
            "",
            "Logs and Inventories (*.log *.txt *.out);;All Files (*)",
        )
        if not files:
            return
        log_paths = [Path(f) for f in files]
        self._on_import_runtime([], log_paths)

    def load_bytecode_summary(self, bytecode: BytecodeSummary | None) -> None:
        self._bytecode_summary = bytecode
        if self._advanced_mode:
            self._refresh_advanced_evidence_text()

    def load_weblogic(self, result: WebLogicInspectionResult) -> None:
        self._weblogic_result = result
        if not result.is_weblogic_project and not result.descriptors_parsed:
            card = DetailCardSection(
                title="No WebLogic Descriptors Detected",
                subtitle="Standard Java / Maven project",
                fields=(("Status", "No WebLogic-specific deployment descriptors were found."),),
                raw_json_payload=result.to_dict(),
            )
        else:
            fields = [
                ("WebLogic project", "Yes" if result.is_weblogic_project else "No (standard web.xml only)"),
                ("Descriptors found", ", ".join(result.descriptors_parsed) or "None"),
                ("Context roots", ", ".join(result.context_roots) or "None"),
                ("Shared library references", str(len(result.library_refs))),
                ("Configured JNDI / resources", ", ".join(result.configured_resources[:6]) or "None"),
                ("Classloader overrides", f"{len(result.prefer_application_packages)} package rule(s), {len(result.prefer_application_resources)} resource rule(s)"),
            ]
            notes = list(result.warnings[:5])
            if result.library_refs:
                notes.append(
                    "Shared libraries: " + ", ".join(ref.get("library_name", "") for ref in result.library_refs[:6])
                )
            card = DetailCardSection(
                title="WebLogic Deployment Descriptors",
                subtitle="Static descriptor analysis",
                fields=tuple(fields),
                notes=tuple(notes),
                raw_json_payload=result.to_dict(),
            )
        self.weblogic_text.setHtml(card.to_html())
        if self._advanced_mode:
            self._refresh_advanced_evidence_text()

    def _render_compat_cards(self) -> None:
        sections: list[str] = []
        if self._maven_result is not None:
            res = self._maven_result
            card = DetailCardSection(
                title="Maven Dependency Verification",
                subtitle=f"Status: {humanize_label(res.status.value)}",
                fields=(
                    ("Mode", "Offline (-o)" if res.offline_mode else "Online"),
                    ("Maven version", res.maven_version or "Unknown"),
                    ("Java runtime used", res.maven_jvm_version or "Unknown"),
                    ("Commands executed", str(len(res.commands_executed))),
                ),
                notes=tuple(res.diagnostics[:4]),
            )
            sections.append(card.to_html())

        if self._jdk_report is not None:
            rep = self._jdk_report
            jdk_c = rep.jdk_compatibility
            jdeps_st = humanize_label(jdk_c.jdeps_status.value) if jdk_c else "Not run"
            jdepr_st = humanize_label(jdk_c.jdeprscan_status.value) if jdk_c else "Not run"
            findings_cnt = len(jdk_c.findings) if jdk_c else 0
            notes = [o.summary for o in rep.observations[:4]] + list(rep.limitations[:3])
            card = DetailCardSection(
                title=f"Java API Compatibility ({rep.profile_name})",
                subtitle="JDK tool inspection results",
                fields=(
                    ("jdeps status", jdeps_st),
                    ("jdeprscan status", jdepr_st),
                    ("API findings", str(findings_cnt)),
                    ("Observations", str(len(rep.observations))),
                ),
                notes=tuple(notes),
            )
            sections.append(card.to_html())

        if self._runtime_report is not None:
            rt = self._runtime_report
            card = DetailCardSection(
                title="Imported Runtime Evidence",
                subtitle=rt.run_label,
                fields=(
                    ("Observed errors", str(len(rt.runtime_errors))),
                    ("Classloading entries", str(len(rt.observed_class_origins))),
                    ("Server library overlaps", str(len(rt.server_vs_app_overlaps))),
                ),
                notes=tuple(rt.limitations[:5]),
            )
            sections.append(card.to_html())

        if sections:
            self.compat_text.setHtml("<hr style='border:none;border-top:1px solid #e2e8f0;margin:12px 0;'/>".join(sections))
        if self._advanced_mode:
            self._refresh_advanced_evidence_text()

    def _refresh_advanced_evidence_text(self) -> None:
        lines: list[str] = []
        if self._weblogic_result is not None and self._weblogic_result.is_weblogic_project:
            wl = self._weblogic_result
            lines.append("[WebLogic Classloader Evidence]")
            lines.append(f"  prefer-web-inf-classes: {wl.prefer_web_inf_classes}")
            if wl.prefer_application_packages:
                lines.append("  prefer-application-packages: " + ", ".join(wl.prefer_application_packages))
            if wl.prefer_application_resources:
                lines.append("  prefer-application-resources: " + ", ".join(wl.prefer_application_resources))
            if wl.server_supplied_candidates:
                lines.append("  server-supplied provided API candidates: " + ", ".join(wl.server_supplied_candidates))
            lines.append("")

        if self._bytecode_summary is not None and self._bytecode_summary.major_version_counts:
            lines.append("[Observed Bytecode Versions]")
            for maj, cnt in sorted(self._bytecode_summary.major_version_counts.items()):
                lines.append(f"  major {maj} ({JAVA_MAJOR_VERSION_MAP.get(maj, '?')}): {cnt:,} class(es)")
            lines.append("")

        if self._maven_result is not None:
            lines.append("[Maven Command Output]")
            for cmd in self._maven_result.commands_executed:
                lines.append(f"  $ {cmd}")
            if self._maven_result.dependency_tree_raw:
                lines.append(self._maven_result.dependency_tree_raw[:4000])
            lines.append("")

        if self._jdk_report is not None:
            lines.append("[JDK Tool Findings]")
            jdk_c = self._jdk_report.jdk_compatibility
            if jdk_c is not None:
                for cmd in jdk_c.commands_executed:
                    lines.append(f"  $ {cmd}")
                for finding in jdk_c.findings[:40]:
                    lines.append(f"  - [{finding.tool}] {finding.symbol}: {finding.detail}")
            for obs in self._jdk_report.observations[:20]:
                lines.append(f"  - {obs.title}: {obs.summary}")
            lines.append("")

        self.advanced_evidence_output.setPlainText(
            "\n".join(lines).strip() or "No advanced migration evidence recorded yet."
        )

    def show_maven_result(self, result: MavenResolutionResult) -> None:
        self._maven_result = result
        self._render_compat_cards()

    def show_jdk_report(self, report: JavaVersionInspectionReport) -> None:
        self._jdk_report = report
        self._render_compat_cards()

    def show_runtime_report(self, report: RuntimeEvidenceReport) -> None:
        self._runtime_report = report
        self._render_compat_cards()

    def open_evidence_json(self) -> None:
        payload: dict[str, Any] = {
            "status_table": [
                {"area": r.area, "status": r.status, "explanation": r.explanation}
                for r in self._status_rows
            ],
            "weblogic": self._weblogic_result.to_dict() if self._weblogic_result else None,
            "maven_resolution": (
                {
                    "status": self._maven_result.status.value,
                    "offline_mode": self._maven_result.offline_mode,
                    "maven_version": self._maven_result.maven_version,
                    "maven_jvm_version": self._maven_result.maven_jvm_version,
                    "commands_executed": list(self._maven_result.commands_executed),
                    "diagnostics": list(self._maven_result.diagnostics),
                }
                if self._maven_result
                else None
            ),
            "jdk_compatibility": self._jdk_report.to_dict() if self._jdk_report else None,
            "runtime_evidence": self._runtime_report.to_dict() if self._runtime_report else None,
        }
        dlg = EvidenceJsonDialog("Java & WebLogic Migration", payload, parent=self)
        dlg.exec()


class SnapshotsAndReportsWidget(QWidget):
    """Tab 4: Saved snapshots, readable comparison cards (no raw JSON by default), and HTML/JSON/CSV export."""

    def __init__(
        self,
        store: SnapshotStore,
        get_current_snapshot: Callable[[], AnalysisSnapshot | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self._get_current_snapshot = get_current_snapshot
        self._last_comparison: Any = None
        self._current_detail_card: DetailCardSection | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        # Export & Snapshot primary bar
        export_row = QHBoxLayout()
        self.save_snap_btn = QPushButton("Save Snapshot")
        self.save_snap_btn.setObjectName("primaryButton")
        self.save_snap_btn.clicked.connect(self.save_current_snapshot)

        self.export_html_btn = QPushButton("Export HTML Report...")
        self.export_html_btn.clicked.connect(lambda: self._export("html"))
        self.export_json_btn = QPushButton("Export JSON Data...")
        self.export_json_btn.clicked.connect(lambda: self._export("json"))
        self.export_csv_btn = QPushButton("Export Dependencies CSV...")
        self.export_csv_btn.clicked.connect(lambda: self._export("csv"))

        export_row.addWidget(self.save_snap_btn)
        export_row.addSpacing(10)
        export_row.addWidget(self.export_html_btn)
        export_row.addWidget(self.export_json_btn)
        export_row.addWidget(self.export_csv_btn)
        export_row.addStretch(1)
        layout.addLayout(export_row)

        # Compare bar
        cmp_row = QHBoxLayout()
        self.baseline_combo = QComboBox()
        self.target_combo = QComboBox()
        self.compare_btn = QPushButton("Compare Snapshots")
        self.compare_btn.clicked.connect(self.compare_selected)
        self.delete_btn = QPushButton("Delete Selected")
        self.delete_btn.clicked.connect(self.delete_selected)

        cmp_row.addWidget(QLabel("Baseline:"))
        cmp_row.addWidget(self.baseline_combo, stretch=1)
        cmp_row.addWidget(QLabel("Target:"))
        cmp_row.addWidget(self.target_combo, stretch=1)
        cmp_row.addWidget(self.compare_btn)
        cmp_row.addWidget(self.delete_btn)
        layout.addLayout(cmp_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.snap_list = QListWidget()
        self.snap_list.currentRowChanged.connect(self._on_select_snapshot)
        splitter.addWidget(self.snap_list)

        right_card = QFrame()
        right_card.setObjectName("cardFrame")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(12, 10, 12, 10)

        self.output_text = QTextBrowser()
        self.output_text.setOpenExternalLinks(False)
        self.output_text.setHtml(
            "<div style='color:#64748b;'>Save a snapshot after analysis to review history, compare Java 8 vs Java 21 runs, or export reports.</div>"
        )
        right_layout.addWidget(self.output_text, stretch=1)

        right_footer = QHBoxLayout()
        right_footer.addStretch(1)
        self.view_evidence_json_btn = QPushButton("View Evidence JSON")
        self.view_evidence_json_btn.setEnabled(False)
        self.view_evidence_json_btn.setVisible(False)
        self.view_evidence_json_btn.clicked.connect(self.open_evidence_json)
        right_footer.addWidget(self.view_evidence_json_btn)
        right_layout.addLayout(right_footer)

        splitter.addWidget(right_card)
        splitter.setSizes([360, 780])
        layout.addWidget(splitter, stretch=1)

        self._snapshot_ids: list[str] = []
        self.refresh_snapshots()

    def set_advanced_mode(self, enabled: bool) -> None:
        """Show or hide the optional View Evidence JSON action."""
        self.view_evidence_json_btn.setVisible(bool(enabled))

    @property
    def current_detail_card(self) -> DetailCardSection | None:
        return self._current_detail_card

    def _set_card(self, card: DetailCardSection) -> None:
        self._current_detail_card = card
        self.output_text.setHtml(card.to_html())
        self.view_evidence_json_btn.setEnabled(bool(card.raw_json_payload))

    def refresh_snapshots(self) -> None:
        rows = self.store.list_snapshots()
        self._snapshot_ids = [r["snapshot_id"] for r in rows]
        self.snap_list.clear()
        self.baseline_combo.clear()
        self.target_combo.clear()
        for r in rows:
            status_label = humanize_label(r["run_state"])
            label = f"{r['project_name']} — {r['profile_name']} ({status_label})"
            self.snap_list.addItem(label)
            self.baseline_combo.addItem(label, r["snapshot_id"])
            self.target_combo.addItem(label, r["snapshot_id"])

    def save_current_snapshot(self) -> None:
        snap = self._get_current_snapshot()
        if snap is None:
            QMessageBox.information(
                self, "No Analysis Results", "Analyze a project before saving a snapshot."
            )
            return
        self.store.save_snapshot(snap)
        self.refresh_snapshots()
        self._set_card(build_snapshot_detail_card(snap))

    def _on_select_snapshot(self, row: int) -> None:
        if row < 0 or row >= len(self._snapshot_ids):
            return
        snap = self.store.load_snapshot(self._snapshot_ids[row])
        if snap:
            self._set_card(build_snapshot_detail_card(snap))

    def compare_selected(self) -> None:
        b_id = self.baseline_combo.currentData()
        t_id = self.target_combo.currentData()
        if not b_id or not t_id:
            QMessageBox.information(self, "Compare Snapshots", "Save at least one snapshot first.")
            return
        base = self.store.load_snapshot(b_id)
        targ = self.store.load_snapshot(t_id)
        if base is None or targ is None:
            return
        comp = compare_snapshots(base, targ)
        self._last_comparison = comp
        self._set_card(build_comparison_detail_card(comp))

    def delete_selected(self) -> None:
        row = self.snap_list.currentRow()
        if row < 0 or row >= len(self._snapshot_ids):
            return
        sid = self._snapshot_ids[row]
        self.store.delete_snapshot(sid)
        self.refresh_snapshots()
        self._current_detail_card = None
        self.view_evidence_json_btn.setEnabled(False)
        self.output_text.setHtml(f"<div style='color:#475569;'>Deleted saved snapshot.</div>")

    def open_evidence_json(self) -> None:
        if self._current_detail_card is None:
            return
        dlg = EvidenceJsonDialog(
            self._current_detail_card.title,
            self._current_detail_card.raw_json_payload,
            parent=self,
        )
        dlg.exec()

    def _export(self, kind: str) -> None:
        snap = self._get_current_snapshot()
        if snap is None and self.snap_list.currentRow() >= 0:
            snap = self.store.load_snapshot(self._snapshot_ids[self.snap_list.currentRow()])
        if snap is None:
            QMessageBox.information(self, "Nothing to Export", "Analyze a project or select a saved snapshot first.")
            return
        ext_map = {"html": "HTML Report (*.html)", "json": "JSON Report (*.json)", "csv": "CSV Inventory (*.csv)"}
        dest_str, _ = QFileDialog.getSaveFileName(
            self, f"Export {kind.upper()} Report", f"{snap.project_name}_report.{kind}", ext_map[kind]
        )
        if not dest_str:
            return
        dest = Path(dest_str)
        if kind == "html":
            export_html_report(snap, dest, comparison=self._last_comparison)
        elif kind == "json":
            export_json_report(snap, dest, comparison=self._last_comparison)
        else:
            export_csv_dependencies(snap, dest)
        self.output_text.setHtml(
            f"<div style='color:#15803d;font-weight:600;'>Exported {kind.upper()} report successfully.</div>"
            f"<div style='color:#475569;margin-top:4px;'>Saved to: {dest}</div>"
        )
