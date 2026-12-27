"""Interactive Qt widgets for Artifacts/Code (Tab 4), Compatibility/WebLogic (Tab 5), and Snapshots/Reports (Tab 6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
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


class ArtifactsAndCodeWidget(QWidget):
    """Tab 4: Inspected JAR/WAR/EAR archives, bytecode summary, duplicates, source, and integrations."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)

        self.summary_label = QLabel(
            "Run Static Analysis on a Maven project to inspect built JAR/WAR/EAR archives, "
            "bytecode versions, duplicate classes, Java sources, and integration technologies."
        )
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        splitter = QSplitter(Qt.Orientation.Vertical)

        # Top: Artifacts table
        art_box = QGroupBox("Packaged Build Artifacts (JAR / WAR / EAR — Read-Only)")
        art_layout = QVBoxLayout(art_box)
        self.artifacts_table = QTableWidget(0, 6)
        self.artifacts_table.setHorizontalHeaderLabels(
            ["Archive", "Type", "Verified Coordinates", "Coord Source", "Classes", "Embedded JARs"]
        )
        self.artifacts_table.setSortingEnabled(True)
        art_layout.addWidget(self.artifacts_table)
        splitter.addWidget(art_box)

        # Bottom split: Duplicates + Integrations
        bottom_split = QSplitter(Qt.Orientation.Horizontal)

        dup_box = QGroupBox("Duplicate Classes Across Archives")
        dup_layout = QVBoxLayout(dup_box)
        self.duplicates_table = QTableWidget(0, 4)
        self.duplicates_table.setHorizontalHeaderLabels(
            ["Class (FQCN)", "Archives", "Identical Hashes", "Evidence Note"]
        )
        self.duplicates_table.setSortingEnabled(True)
        dup_layout.addWidget(self.duplicates_table)
        bottom_split.addWidget(dup_box)

        int_box = QGroupBox("Detected Integration Technologies (Static Evidence)")
        int_layout = QVBoxLayout(int_box)
        self.integrations_table = QTableWidget(0, 4)
        self.integrations_table.setHorizontalHeaderLabels(
            ["Technology", "Confidence", "Endpoints / Resources", "Summary"]
        )
        self.integrations_table.setSortingEnabled(True)
        int_layout.addWidget(self.integrations_table)
        bottom_split.addWidget(int_box)

        splitter.addWidget(bottom_split)
        layout.addWidget(splitter, stretch=1)

    def load_results(
        self,
        inventories: list[ArchiveInventory],
        bytecode: BytecodeSummary,
        source_analysis: JavaSourceAnalysis,
        integrations: tuple[IntegrationFinding, ...],
    ) -> None:
        majors_desc = ", ".join(
            f"{m} ({JAVA_MAJOR_VERSION_MAP.get(m, '?')}): {cnt}"
            for m, cnt in sorted(bytecode.major_version_counts.items())
        ) or "none"
        self.summary_label.setText(
            f"<b>Artifacts:</b> {len(inventories)} top-level | "
            f"<b>Classes scanned:</b> {bytecode.total_classes_scanned} | "
            f"<b>Duplicates:</b> {len(bytecode.duplicate_classes)} | "
            f"<b>Java source files:</b> {source_analysis.files_scanned} ({len(source_analysis.internal_packages)} packages) | "
            f"<b>Integrations:</b> {len(integrations)}<br/>"
            f"<b>Bytecode versions:</b> {majors_desc}"
        )

        # Populate artifacts table
        all_rows: list[ArchiveInventory] = []
        for top in inventories:
            all_rows.extend(top.all_nested_archives())
        self.artifacts_table.setSortingEnabled(False)
        self.artifacts_table.setRowCount(len(all_rows))
        for r, arch in enumerate(all_rows):
            vals = [
                arch.display_location,
                arch.archive_type,
                ", ".join(arch.maven_coordinates) or "<unverified>",
                arch.coordinate_source,
                str(len(arch.class_entries)),
                str(len(arch.embedded_archives)),
            ]
            for c, val in enumerate(vals):
                self.artifacts_table.setItem(r, c, QTableWidgetItem(val))
        self.artifacts_table.setSortingEnabled(True)

        # Populate duplicates table
        self.duplicates_table.setSortingEnabled(False)
        self.duplicates_table.setRowCount(len(bytecode.duplicate_classes))
        for r, dup in enumerate(bytecode.duplicate_classes):
            vals = [
                dup.fqcn,
                str(len(dup.occurrences)),
                "Yes" if dup.identical_hashes else "No (differs)",
                dup.note,
            ]
            for c, val in enumerate(vals):
                self.duplicates_table.setItem(r, c, QTableWidgetItem(val))
        self.duplicates_table.setSortingEnabled(True)

        # Populate integrations table
        self.integrations_table.setSortingEnabled(False)
        self.integrations_table.setRowCount(len(integrations))
        for r, item in enumerate(integrations):
            vals = [
                item.technology,
                item.confidence,
                ", ".join(item.endpoints_or_resources[:8]) or "-",
                item.summary,
            ]
            for c, val in enumerate(vals):
                self.integrations_table.setItem(r, c, QTableWidgetItem(val))
        self.integrations_table.setSortingEnabled(True)


class CompatibilityAndWebLogicWidget(QWidget):
    """Tab 5: Consent-gated Maven/JDK compatibility checks, WebLogic descriptors, and runtime import."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_run_maven: Callable[[], None] | None = None
        self._on_run_jdk_compat: Callable[[], None] | None = None
        self._on_import_runtime: Callable[[list[Path], list[Path]], None] | None = None

        layout = QVBoxLayout(self)

        btn_row = QHBoxLayout()
        self.run_maven_btn = QPushButton("Run Authorized Maven Resolution (-o)...")
        self.run_maven_btn.clicked.connect(self._handle_maven)

        self.run_jdk_btn = QPushButton("Run Authorized JDK Compatibility (jdeps/jdeprscan)...")
        self.run_jdk_btn.clicked.connect(self._handle_jdk)

        self.import_runtime_btn = QPushButton("Import Server Inventory / Runtime Logs...")
        self.import_runtime_btn.clicked.connect(self._handle_import_runtime)

        btn_row.addWidget(self.run_maven_btn)
        btn_row.addWidget(self.run_jdk_btn)
        btn_row.addWidget(self.import_runtime_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        wl_box = QGroupBox("WebLogic Deployment Descriptors && Provided APIs (Static)")
        wl_layout = QVBoxLayout(wl_box)
        self.weblogic_text = QTextEdit()
        self.weblogic_text.setReadOnly(True)
        self.weblogic_text.setPlainText("Run Static Analysis to inspect optional WebLogic descriptors.")
        wl_layout.addWidget(self.weblogic_text)
        splitter.addWidget(wl_box)

        compat_box = QGroupBox("Maven Resolution, JDK Compatibility && Imported Runtime Evidence")
        compat_layout = QVBoxLayout(compat_box)
        self.compat_text = QTextEdit()
        self.compat_text.setReadOnly(True)
        self.compat_text.setPlainText(
            "Maven and JDK tools require explicit approval via the buttons above.\n"
            "Missing evidence is reported as not_run / unknown rather than a pass."
        )
        compat_layout.addWidget(self.compat_text)
        splitter.addWidget(compat_box)

        layout.addWidget(splitter, stretch=1)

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

    def load_weblogic(self, result: WebLogicInspectionResult) -> None:
        if not result.is_weblogic_project and not result.descriptors_parsed:
            self.weblogic_text.setPlainText(
                "No WebLogic deployment descriptors detected (optional feature — non-WebLogic project unaffected)."
            )
            return
        lines = [
            f"WebLogic project detected : {'Yes' if result.is_weblogic_project else 'No (standard web.xml only)'}",
            f"Descriptors parsed        : {', '.join(result.descriptors_parsed) or 'none'}",
            f"Context roots             : {', '.join(result.context_roots) or 'none'}",
            f"prefer-web-inf-classes    : {result.prefer_web_inf_classes}",
            "",
            f"prefer-application-packages ({len(result.prefer_application_packages)}):",
            *[f"  - {p}" for p in result.prefer_application_packages],
            "",
            f"prefer-application-resources ({len(result.prefer_application_resources)}):",
            *[f"  - {r}" for r in result.prefer_application_resources],
            "",
            f"Shared library references ({len(result.library_refs)}):",
            *[f"  - {ref['library_name']} (spec={ref['specification_version']}, from {ref['provenance']})" for ref in result.library_refs],
            "",
            f"Configured JNDI / resources ({len(result.configured_resources)}):",
            *[f"  - {res}" for res in result.configured_resources],
            "",
            f"Server-supplied provided API candidates ({len(result.server_supplied_candidates)}):",
            *[f"  - {cand}" for cand in result.server_supplied_candidates],
        ]
        if result.warnings:
            lines.extend(["", "Warnings:", *[f"  - {w}" for w in result.warnings]])
        self.weblogic_text.setPlainText("\n".join(lines))

    def append_evidence_section(self, title: str, payload: dict[str, Any]) -> None:
        existing = self.compat_text.toPlainText().strip()
        block = f"=== {title} ===\n{json.dumps(payload, indent=2)}"
        self.compat_text.setPlainText((existing + "\n\n" + block).strip() if existing else block)

    def show_maven_result(self, result: MavenResolutionResult) -> None:
        self.append_evidence_section(
            f"Maven Resolution ({result.status.value}, offline={result.offline_mode})",
            {
                "maven_version": result.maven_version,
                "maven_jvm_version": result.maven_jvm_version,
                "commands": list(result.commands_executed),
                "diagnostics": list(result.diagnostics),
                "tree_preview": result.dependency_tree_raw[:2500],
            },
        )

    def show_jdk_report(self, report: JavaVersionInspectionReport) -> None:
        self.append_evidence_section(
            f"Java Compatibility Inspection ({report.profile_name})",
            report.to_dict(),
        )

    def show_runtime_report(self, report: RuntimeEvidenceReport) -> None:
        self.append_evidence_section(
            f"Imported Runtime Evidence ({report.run_label})",
            report.to_dict(),
        )


class SnapshotsAndReportsWidget(QWidget):
    """Tab 6: SQLite snapshot history, two-snapshot comparison, and HTML/JSON/CSV export."""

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

        layout = QVBoxLayout(self)

        action_row = QHBoxLayout()
        self.save_snap_btn = QPushButton("Save Current Snapshot")
        self.save_snap_btn.clicked.connect(self.save_current_snapshot)

        self.baseline_combo = QComboBox()
        self.target_combo = QComboBox()
        self.compare_btn = QPushButton("Compare Baseline vs Target")
        self.compare_btn.clicked.connect(self.compare_selected)

        self.export_html_btn = QPushButton("Export HTML...")
        self.export_html_btn.clicked.connect(lambda: self._export("html"))
        self.export_json_btn = QPushButton("Export JSON...")
        self.export_json_btn.clicked.connect(lambda: self._export("json"))
        self.export_csv_btn = QPushButton("Export CSV...")
        self.export_csv_btn.clicked.connect(lambda: self._export("csv"))
        self.delete_btn = QPushButton("Delete Selected")
        self.delete_btn.clicked.connect(self.delete_selected)

        action_row.addWidget(self.save_snap_btn)
        action_row.addWidget(QLabel("Baseline:"))
        action_row.addWidget(self.baseline_combo)
        action_row.addWidget(QLabel("Target:"))
        action_row.addWidget(self.target_combo)
        action_row.addWidget(self.compare_btn)
        action_row.addWidget(self.export_html_btn)
        action_row.addWidget(self.export_json_btn)
        action_row.addWidget(self.export_csv_btn)
        action_row.addWidget(self.delete_btn)
        layout.addLayout(action_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.snap_list = QListWidget()
        self.snap_list.currentRowChanged.connect(self._on_select_snapshot)
        splitter.addWidget(self.snap_list)

        self.output_text = QTextEdit()
        self.output_text.setReadOnly(True)
        self.output_text.setPlaceholderText("Saved snapshot details and comparison diffs appear here.")
        splitter.addWidget(self.output_text)
        splitter.setSizes([380, 760])
        layout.addWidget(splitter, stretch=1)

        self._snapshot_ids: list[str] = []
        self.refresh_snapshots()

    def refresh_snapshots(self) -> None:
        rows = self.store.list_snapshots()
        self._snapshot_ids = [r["snapshot_id"] for r in rows]
        self.snap_list.clear()
        self.baseline_combo.clear()
        self.target_combo.clear()
        for r in rows:
            label = f"{r['snapshot_id']} | {r['project_name']} | {r['profile_name']} | {r['run_state']}"
            self.snap_list.addItem(label)
            self.baseline_combo.addItem(label, r["snapshot_id"])
            self.target_combo.addItem(label, r["snapshot_id"])

    def save_current_snapshot(self) -> None:
        snap = self._get_current_snapshot()
        if snap is None:
            QMessageBox.information(
                self, "No Analysis Results", "Run Static Analysis on a project before saving a snapshot."
            )
            return
        self.store.save_snapshot(snap)
        self.refresh_snapshots()
        self.output_text.setPlainText(
            f"Saved snapshot '{snap.snapshot_id}' (fingerprint={snap.result_fingerprint[:16]}...) "
            f"to {self.store.db_path}."
        )

    def _on_select_snapshot(self, row: int) -> None:
        if row < 0 or row >= len(self._snapshot_ids):
            return
        snap = self.store.load_snapshot(self._snapshot_ids[row])
        if snap:
            self.output_text.setPlainText(json.dumps(snap.to_dict(), indent=2))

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
        self.output_text.setPlainText(json.dumps(comp.to_dict(), indent=2))

    def delete_selected(self) -> None:
        row = self.snap_list.currentRow()
        if row < 0 or row >= len(self._snapshot_ids):
            return
        sid = self._snapshot_ids[row]
        self.store.delete_snapshot(sid)
        self.refresh_snapshots()
        self.output_text.setPlainText(f"Deleted snapshot '{sid}'.")

    def _export(self, kind: str) -> None:
        snap = self._get_current_snapshot()
        if snap is None and self.snap_list.currentRow() >= 0:
            snap = self.store.load_snapshot(self._snapshot_ids[self.snap_list.currentRow()])
        if snap is None:
            QMessageBox.information(self, "Nothing to Export", "Run analysis or select a saved snapshot first.")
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
        self.output_text.setPlainText(f"Exported {kind.upper()} report to: {dest}")
