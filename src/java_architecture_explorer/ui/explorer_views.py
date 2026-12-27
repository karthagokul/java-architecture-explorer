"""Project tree, sortable/filterable dependency table, and evidence details pane (T16)."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from java_architecture_explorer.analyzers.pom_parser import ParsedPom
from java_architecture_explorer.analyzers.project_discovery import ProjectStructure


class ProjectExplorerWidget(QWidget):
    """Synchronized module tree, filterable dependency table, and evidence details pane."""

    dependencySelected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._all_rows: list[dict[str, Any]] = []

        layout = QVBoxLayout(self)

        # Explicit state banner (empty / loading / cancelled / partial / complete)
        self.state_banner = QLabel("State: empty — select a Maven project root and run Static Analysis.")
        layout.addWidget(self.state_banner)

        # Search and filter controls
        filter_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter by coordinate, version, module, or scope...")
        self.search_edit.textChanged.connect(self._apply_filters)

        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["ALL", "compile", "runtime", "provided", "test", "import"])
        self.scope_combo.currentTextChanged.connect(self._apply_filters)

        self.module_combo = QComboBox()
        self.module_combo.addItem("ALL MODULES")
        self.module_combo.currentTextChanged.connect(self._apply_filters)

        filter_row.addWidget(QLabel("Search:"))
        filter_row.addWidget(self.search_edit, stretch=2)
        filter_row.addWidget(QLabel("Scope:"))
        filter_row.addWidget(self.scope_combo)
        filter_row.addWidget(QLabel("Module:"))
        filter_row.addWidget(self.module_combo, stretch=1)
        layout.addLayout(filter_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Project module tree
        self.module_tree = QTreeWidget()
        self.module_tree.setHeaderLabels(["Module / POM", "Packaging", "Role"])
        self.module_tree.itemClicked.connect(self._on_module_clicked)
        splitter.addWidget(self.module_tree)

        # Center: Sortable dependency inventory table
        self.dep_table = QTableWidget(0, 6)
        self.dep_table.setHorizontalHeaderLabels(
            ["Coordinate", "Version", "Scope", "Status", "Origin", "Module"]
        )
        self.dep_table.setSortingEnabled(True)
        self.dep_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.dep_table.itemSelectionChanged.connect(self._on_dependency_selected)
        splitter.addWidget(self.dep_table)

        # Right: Evidence & provenance details pane
        self.details_pane = QTextEdit()
        self.details_pane.setReadOnly(True)
        self.details_pane.setPlaceholderText("Select a module or dependency to inspect its evidence and provenance.")
        splitter.addWidget(self.details_pane)

        splitter.setSizes([280, 560, 340])
        layout.addWidget(splitter, stretch=1)

    def set_view_state(self, state: str, message: str) -> None:
        """Display explicit empty, loading, cancelled, partial, or complete banner."""
        self.state_banner.setText(f"State: {state} — {message}")

    def load_project_data(
        self,
        structure: ProjectStructure,
        parsed_poms: dict[str, ParsedPom],
        *,
        state: str = "complete",
        state_note: str = "Static POM analysis complete.",
    ) -> None:
        """Populate module tree, dependency table, and filter controls."""
        self.set_view_state(state, state_note)
        self.module_tree.clear()
        self._all_rows = []

        self.module_combo.blockSignals(True)
        self.module_combo.clear()
        self.module_combo.addItem("ALL MODULES")

        for mod in structure.reactor_modules:
            item = QTreeWidgetItem([mod.module_id, mod.packaging, "reactor"])
            item.setData(0, Qt.ItemDataRole.UserRole, mod.to_dict())
            self.module_tree.addTopLevelItem(item)
            self.module_combo.addItem(mod.module_id)

        for mod in structure.conditional_modules:
            role = f"conditional ({','.join(mod.conditional_profiles)})"
            item = QTreeWidgetItem([mod.module_id, mod.packaging, role])
            item.setData(0, Qt.ItemDataRole.UserRole, mod.to_dict())
            self.module_tree.addTopLevelItem(item)

        for mod in structure.unrelated_poms:
            item = QTreeWidgetItem([mod.module_id, mod.packaging, "unrelated"])
            item.setData(0, Qt.ItemDataRole.UserRole, mod.to_dict())
            self.module_tree.addTopLevelItem(item)

        self.module_combo.blockSignals(False)

        for mod_id, pom in sorted(parsed_poms.items()):
            for dep in pom.dependencies:
                self._all_rows.append(
                    {
                        "coordinate": dep.ga,
                        "version": dep.effective_known_version or dep.declared_version or "<unresolved>",
                        "scope": dep.scope,
                        "status": dep.version_source,
                        "origin": "direct (declared)",
                        "module": mod_id,
                        "evidence": dep.to_dict(),
                    }
                )

        self._apply_filters()

    def _apply_filters(self) -> None:
        query = self.search_edit.text().strip().lower()
        scope_f = self.scope_combo.currentText()
        mod_f = self.module_combo.currentText()

        filtered = []
        for row in self._all_rows:
            if scope_f != "ALL" and row["scope"] != scope_f:
                continue
            if mod_f != "ALL MODULES" and row["module"] != mod_f:
                continue
            if query:
                haystack = f"{row['coordinate']} {row['version']} {row['scope']} {row['module']}".lower()
                if query not in haystack:
                    continue
            filtered.append(row)

        self.dep_table.setSortingEnabled(False)
        self.dep_table.setRowCount(len(filtered))
        for r_idx, row in enumerate(filtered):
            values = [
                row["coordinate"],
                row["version"],
                row["scope"],
                row["status"],
                row["origin"],
                row["module"],
            ]
            for c_idx, val in enumerate(values):
                cell = QTableWidgetItem(str(val))
                if c_idx == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, row)
                self.dep_table.setItem(r_idx, c_idx, cell)
        self.dep_table.setSortingEnabled(True)

    def _on_module_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data:
            self.details_pane.setPlainText(json.dumps(data, indent=2))
            mod_id = data.get("module_id")
            if mod_id and self.module_combo.findText(mod_id) >= 0:
                self.module_combo.setCurrentText(mod_id)

    def _on_dependency_selected(self) -> None:
        selected = self.dep_table.selectedItems()
        if not selected:
            return
        row_idx = selected[0].row()
        first = self.dep_table.item(row_idx, 0)
        if first is None:
            return
        row_data = first.data(Qt.ItemDataRole.UserRole)
        if isinstance(row_data, dict):
            self.details_pane.setPlainText(json.dumps(row_data["evidence"], indent=2))
            self.dependencySelected.emit(row_data["coordinate"])
