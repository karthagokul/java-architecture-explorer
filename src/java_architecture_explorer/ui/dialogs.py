"""Shared progressive-disclosure dialogs: Evidence JSON viewer and Full Duplicate/Artifacts Details."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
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
from java_architecture_explorer.ui.view_models import humanize_label, technical_tooltip


class EvidenceJsonDialog(QDialog):
    """Optional advanced dialog showing raw JSON evidence on demand."""

    def __init__(
        self,
        title: str,
        payload: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Evidence JSON — {title}")
        self.resize(760, 540)

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Technical evidence payload (read-only). This view is intended for advanced verification and export debugging."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(hint)

        self.json_editor = QPlainTextEdit()
        self.json_editor.setReadOnly(True)
        if isinstance(payload, str):
            self.json_editor.setPlainText(payload)
        else:
            self.json_editor.setPlainText(json.dumps(payload, indent=2, default=str))
        layout.addWidget(self.json_editor, stretch=1)

        btn_row = QHBoxLayout()
        self.copy_btn = QPushButton("Copy JSON")
        self.copy_btn.clicked.connect(self._copy_json)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.copy_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

    def _copy_json(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.json_editor.toPlainText())


class DuplicateAndArtifactDetailsDialog(QDialog):
    """On-demand full details viewer for class-level duplicates, archives, bytecode versions, and integrations."""

    def __init__(
        self,
        inventories: list[ArchiveInventory],
        bytecode: BytecodeSummary,
        source_analysis: JavaSourceAnalysis | None = None,
        integrations: tuple[IntegrationFinding, ...] = (),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Artifacts, Duplicate Classes & Bytecode Details")
        self.resize(1020, 660)
        self._inventories = inventories
        self._bytecode = bytecode
        self._source_analysis = source_analysis
        self._integrations = integrations

        layout = QVBoxLayout(self)

        self.tabs = QTabWidget()

        # Tab 1: Full Class-Level Duplicate Classes (searchable)
        dup_tab = QWidget()
        dup_layout = QVBoxLayout(dup_tab)
        filter_row = QHBoxLayout()
        self.dup_search = QLineEdit()
        self.dup_search.setPlaceholderText("Filter by class name or archive...")
        self.dup_search.textChanged.connect(self._filter_duplicates)
        self.dup_count_label = QLabel(f"{len(bytecode.duplicate_classes):,} duplicate class(es)")
        filter_row.addWidget(QLabel("Search:"))
        filter_row.addWidget(self.dup_search, stretch=1)
        filter_row.addWidget(self.dup_count_label)
        dup_layout.addLayout(filter_row)

        self.duplicates_table = QTableWidget(0, 4)
        self.duplicates_table.setHorizontalHeaderLabels(
            ["Class Name", "Archives Count", "Bytecode Match", "Details"]
        )
        self.duplicates_table.horizontalHeader().setStretchLastSection(True)
        dup_layout.addWidget(self.duplicates_table)
        self.tabs.addTab(dup_tab, f"Class-Level Duplicates ({len(bytecode.duplicate_classes):,})")

        # Tab 2: Packaged Artifacts
        art_tab = QWidget()
        art_layout = QVBoxLayout(art_tab)
        self.artifacts_table = QTableWidget(0, 6)
        self.artifacts_table.setHorizontalHeaderLabels(
            ["Archive", "Type", "Maven Coordinate", "Identification", "Classes", "Nested JARs"]
        )
        self.artifacts_table.horizontalHeader().setStretchLastSection(True)
        art_layout.addWidget(self.artifacts_table)
        all_rows = [arch for top in inventories for arch in top.all_nested_archives()]
        self.tabs.addTab(art_tab, f"Packaged Artifacts ({len(all_rows):,})")

        # Tab 3: Bytecode Versions
        bc_tab = QWidget()
        bc_layout = QVBoxLayout(bc_tab)
        self.bytecode_table = QTableWidget(0, 3)
        self.bytecode_table.setHorizontalHeaderLabels(
            ["Java Version", "Class File Major", "Class Count"]
        )
        self.bytecode_table.horizontalHeader().setStretchLastSection(True)
        bc_layout.addWidget(self.bytecode_table)
        mr_note = QLabel(
            f"Multi-release JAR entries observed: {bytecode.multi_release_entries_count:,} | "
            f"Total classes scanned: {bytecode.total_classes_scanned:,}"
        )
        mr_note.setStyleSheet("color: #475569;")
        bc_layout.addWidget(mr_note)
        self.tabs.addTab(bc_tab, "Bytecode Versions")

        # Tab 4: Integrations
        int_tab = QWidget()
        int_layout = QVBoxLayout(int_tab)
        self.integrations_table = QTableWidget(0, 4)
        self.integrations_table.setHorizontalHeaderLabels(
            ["Technology", "Evidence Basis", "Endpoints / Resources", "Summary"]
        )
        self.integrations_table.horizontalHeader().setStretchLastSection(True)
        int_layout.addWidget(self.integrations_table)
        self.tabs.addTab(int_tab, f"Integrations ({len(integrations)})")

        layout.addWidget(self.tabs, stretch=1)

        footer = QHBoxLayout()
        self.view_json_btn = QPushButton("View Evidence JSON")
        self.view_json_btn.clicked.connect(self._open_json)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.accept)
        footer.addWidget(self.view_json_btn)
        footer.addStretch(1)
        footer.addWidget(self.close_btn)
        layout.addLayout(footer)

        self._populate_all()

    def _populate_all(self) -> None:
        self._filter_duplicates("")

        all_rows = [arch for top in self._inventories for arch in top.all_nested_archives()]
        self.artifacts_table.setSortingEnabled(False)
        self.artifacts_table.setRowCount(len(all_rows))
        for r, arch in enumerate(all_rows):
            vals = [
                arch.display_location,
                arch.archive_type.upper(),
                ", ".join(arch.maven_coordinates) or "Not identified",
                humanize_label(arch.coordinate_source),
                f"{len(arch.class_entries):,}",
                str(len(arch.embedded_archives)),
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if c == 3:
                    item.setToolTip(technical_tooltip(arch.coordinate_source))
                self.artifacts_table.setItem(r, c, item)
        self.artifacts_table.setSortingEnabled(True)

        majors = sorted(self._bytecode.major_version_counts.items())
        self.bytecode_table.setRowCount(len(majors))
        for r, (major, count) in enumerate(majors):
            self.bytecode_table.setItem(r, 0, QTableWidgetItem(JAVA_MAJOR_VERSION_MAP.get(major, f"Java (major {major})")))
            self.bytecode_table.setItem(r, 1, QTableWidgetItem(str(major)))
            self.bytecode_table.setItem(r, 2, QTableWidgetItem(f"{count:,}"))

        self.integrations_table.setSortingEnabled(False)
        self.integrations_table.setRowCount(len(self._integrations))
        for r, item in enumerate(self._integrations):
            vals = [
                item.technology,
                humanize_label(item.confidence),
                ", ".join(item.endpoints_or_resources[:8]) or "—",
                item.summary,
            ]
            for c, val in enumerate(vals):
                cell = QTableWidgetItem(val)
                if c == 1:
                    cell.setToolTip(technical_tooltip(item.confidence))
                self.integrations_table.setItem(r, c, cell)
        self.integrations_table.setSortingEnabled(True)

    def _filter_duplicates(self, query: str) -> None:
        q = query.strip().lower()
        dups = self._bytecode.duplicate_classes
        if q:
            filtered = [
                d
                for d in dups
                if q in d.fqcn.lower()
                or any(q in str(o.get("archive_location", "")).lower() for o in d.occurrences)
            ]
        else:
            filtered = list(dups)

        self.dup_count_label.setText(f"Showing {len(filtered):,} of {len(dups):,} duplicate class(es)")
        self.duplicates_table.setSortingEnabled(False)
        self.duplicates_table.setRowCount(len(filtered))
        for r, dup in enumerate(filtered):
            match_text = "Identical bytecode" if dup.identical_hashes else "Differs (conflict risk)"
            locs = ", ".join(str(o.get("archive_location", "")) for o in dup.occurrences[:4])
            vals = [dup.fqcn, str(len(dup.occurrences)), match_text, locs]
            for c, val in enumerate(vals):
                cell = QTableWidgetItem(val)
                if c == 3:
                    cell.setToolTip(dup.note)
                self.duplicates_table.setItem(r, c, cell)
        self.duplicates_table.setSortingEnabled(True)

    def _open_json(self) -> None:
        dlg = EvidenceJsonDialog(
            "Artifacts & Bytecode",
            {
                "bytecode": self._bytecode.to_dict(),
                "artifacts": [a.to_dict() for a in self._inventories],
                "integrations": [i.to_dict() for i in self._integrations],
            },
            parent=self,
        )
        dlg.exec()


class AdvancedSettingsDialog(QDialog):
    """Modal dialog hosting Java/Maven toolchain setup, approved catalog, and profile settings."""

    def __init__(
        self,
        *,
        manual_guidance: str,
        config_file_label: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Advanced Settings — Toolchains & Java Profiles")
        self.resize(920, 620)

        layout = QVBoxLayout(self)

        self.readiness_banner = QLabel("Checking environment...")
        self.readiness_banner.setWordWrap(True)
        layout.addWidget(self.readiness_banner)

        self.tabs = QTabWidget()

        # Tab 1: Java & Maven Profiles
        prof_tab = QWidget()
        prof_layout = QVBoxLayout(prof_tab)

        form_box = QGroupBox("Configure Java / Maven Profile (App-Local, No Global PATH Edits)")
        form = QFormLayout(form_box)
        self.settings_profile_name = QLineEdit()
        self.settings_target_major = QComboBox()
        self.settings_target_major.addItems(["8", "21", "Custom"])
        self.settings_java_home = QLineEdit()
        self.settings_maven_path = QLineEdit()
        self.settings_maven_settings = QLineEdit()
        self.settings_maven_repo = QLineEdit()
        self.settings_active_profiles = QLineEdit()
        self.settings_active_profiles.setPlaceholderText("Comma-separated Maven profiles, e.g. dev,weblogic")
        self.settings_extra_dir = QLineEdit()
        self.settings_extra_dir.setPlaceholderText("Optional extra toolchain folder (e.g. C:\\tools or /opt)")

        form.addRow("Profile Name:", self.settings_profile_name)
        form.addRow("Target Java Major:", self.settings_target_major)
        form.addRow("Java Home / Executable:", self.settings_java_home)
        form.addRow("Maven Home / Executable:", self.settings_maven_path)
        form.addRow("Maven settings.xml (optional):", self.settings_maven_settings)
        form.addRow("Maven local repo (optional):", self.settings_maven_repo)
        form.addRow("Active Maven Profiles:", self.settings_active_profiles)
        form.addRow("Add Discovery Directory:", self.settings_extra_dir)
        prof_layout.addWidget(form_box)

        prof_btns = QHBoxLayout()
        self.save_profile_btn = QPushButton("Save Profile")
        self.save_profile_btn.setObjectName("primaryButton")
        self.load_profile_btn = QPushButton("Load Active Profile")
        prof_btns.addWidget(self.save_profile_btn)
        prof_btns.addWidget(self.load_profile_btn)
        prof_btns.addStretch(1)
        prof_layout.addLayout(prof_btns)

        self.settings_status_label = QLabel(f"Settings file: {config_file_label}")
        self.settings_status_label.setWordWrap(True)
        self.settings_status_label.setStyleSheet("color: #475569; font-size: 12px;")
        prof_layout.addWidget(self.settings_status_label)
        prof_layout.addStretch(1)
        self.tabs.addTab(prof_tab, "Java Profiles")

        # Tab 2: Toolchains & Setup Diagnostics
        tools_tab = QWidget()
        tools_layout = QVBoxLayout(tools_tab)

        actions_row = QHBoxLayout()
        self.retry_setup_btn = QPushButton("Retry Discovery")
        self.locate_java_btn = QPushButton("Locate Java Folder...")
        self.locate_maven_btn = QPushButton("Locate Maven Folder...")
        self.install_catalog_btn = QPushButton("Install from Catalog...")
        self.proceed_static_btn = QPushButton("Use Static-Only Mode")
        for btn in (
            self.retry_setup_btn,
            self.locate_java_btn,
            self.locate_maven_btn,
            self.install_catalog_btn,
            self.proceed_static_btn,
        ):
            actions_row.addWidget(btn)
        tools_layout.addLayout(actions_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_box = QGroupBox("Discovered Toolchains & Effective Profiles")
        left_layout = QVBoxLayout(left_box)
        self.setup_summary_text = QPlainTextEdit()
        self.setup_summary_text.setReadOnly(True)
        left_layout.addWidget(self.setup_summary_text)
        splitter.addWidget(left_box)

        right_box = QGroupBox("Approved Portable Toolchain Catalog & Manual Setup")
        right_layout = QVBoxLayout(right_box)
        self.catalog_list = QListWidget()
        right_layout.addWidget(self.catalog_list, stretch=1)
        self.manual_guidance_text = QPlainTextEdit()
        self.manual_guidance_text.setReadOnly(True)
        self.manual_guidance_text.setPlainText(manual_guidance)
        right_layout.addWidget(self.manual_guidance_text, stretch=1)
        splitter.addWidget(right_box)

        tools_layout.addWidget(splitter, stretch=1)
        self.tabs.addTab(tools_tab, "Toolchains & Catalog")

        layout.addWidget(self.tabs, stretch=1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.accept)
        footer.addWidget(self.close_btn)
        layout.addLayout(footer)

