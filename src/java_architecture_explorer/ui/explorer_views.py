"""Hierarchical Module & Dependency Tree View, Flat Table, and Evidence Details Pane (T16)."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from java_architecture_explorer.analyzers.pom_parser import ParsedPom
from java_architecture_explorer.analyzers.project_discovery import ProjectStructure


class ProjectExplorerWidget(QWidget):
    """Synchronized hierarchical Module Tree, Dependency Tree + Flat Table, and Evidence Pane."""

    dependencySelected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._all_rows: list[dict[str, Any]] = []
        self._parsed_poms: dict[str, ParsedPom] = {}
        self._structure: ProjectStructure | None = None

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

        self.expand_all_btn = QPushButton("Expand All")
        self.expand_all_btn.clicked.connect(self._expand_all_trees)
        self.collapse_all_btn = QPushButton("Collapse All")
        self.collapse_all_btn.clicked.connect(self._collapse_all_trees)

        filter_row.addWidget(QLabel("Search:"))
        filter_row.addWidget(self.search_edit, stretch=2)
        filter_row.addWidget(QLabel("Scope:"))
        filter_row.addWidget(self.scope_combo)
        filter_row.addWidget(QLabel("Module:"))
        filter_row.addWidget(self.module_combo, stretch=1)
        filter_row.addWidget(self.expand_all_btn)
        filter_row.addWidget(self.collapse_all_btn)
        layout.addLayout(filter_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Hierarchical Project Module Tree (parent -> child reactor modules)
        self.module_tree = QTreeWidget()
        self.module_tree.setHeaderLabels(["Module / POM", "Packaging", "Role"])
        self.module_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.module_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.module_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.module_tree.itemClicked.connect(self._on_module_clicked)
        splitter.addWidget(self.module_tree)

        # Center: Dependency Tree View (default!) + Flat Inventory Table
        self.center_tabs = QTabWidget()

        self.dep_tree = QTreeWidget()
        self.dep_tree.setHeaderLabels(["Module / Dependency", "Version", "Scope", "Status", "Kind"])
        self.dep_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            self.dep_tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.dep_tree.itemClicked.connect(self._on_dep_tree_clicked)
        self.center_tabs.addTab(self.dep_tree, "Dependency Tree")

        self.dep_table = QTableWidget(0, 6)
        self.dep_table.setHorizontalHeaderLabels(
            ["Coordinate", "Version", "Scope", "Status", "Origin", "Module"]
        )
        self.dep_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.dep_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.dep_table.setSortingEnabled(True)
        self.dep_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.dep_table.itemSelectionChanged.connect(self._on_dependency_selected)
        self.center_tabs.addTab(self.dep_table, "Flat Dependency Table")

        splitter.addWidget(self.center_tabs)

        # Right: Evidence & provenance details pane
        self.details_pane = QTextEdit()
        self.details_pane.setReadOnly(True)
        self.details_pane.setPlaceholderText("Select a module or dependency to inspect its evidence and provenance.")
        splitter.addWidget(self.details_pane)

        splitter.setSizes([320, 620, 340])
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
        """Populate hierarchical module tree, dependency tree, and flat dependency table."""
        self.set_view_state(state, state_note)
        self._structure = structure
        self._parsed_poms = parsed_poms
        self._all_rows = []

        # 1. Build hierarchical left Module Tree (parent -> children)
        self.module_tree.clear()
        self.module_combo.blockSignals(True)
        self.module_combo.clear()
        self.module_combo.addItem("ALL MODULES")

        all_mods = list(structure.all_modules())
        mod_by_id = {m.module_id: m for m in all_mods}
        items_by_id: dict[str, QTreeWidgetItem] = {}

        for mod in all_mods:
            role = (
                "reactor"
                if mod.is_reactor_module
                else (
                    f"conditional ({','.join(mod.conditional_profiles)})"
                    if mod.conditional_profiles
                    else "unrelated"
                )
            )
            short_name = mod.artifact_id or mod.module_id
            item = QTreeWidgetItem([short_name, mod.packaging, role])
            item.setToolTip(0, mod.module_id)
            item.setData(0, Qt.ItemDataRole.UserRole, mod.to_dict())
            items_by_id[mod.module_id] = item
            self.module_combo.addItem(mod.module_id)

        for mod in all_mods:
            item = items_by_id[mod.module_id]
            parent_id = mod.parent_module_id
            if parent_id and parent_id in items_by_id and parent_id != mod.module_id:
                items_by_id[parent_id].addChild(item)
            else:
                self.module_tree.addTopLevelItem(item)

        self.module_tree.expandAll()
        self.module_combo.blockSignals(False)

        # 2. Index flat rows for table & search
        internal_ids = set(parsed_poms.keys())
        for mod_id, pom in sorted(parsed_poms.items()):
            for dep in pom.dependencies:
                self._all_rows.append(
                    {
                        "coordinate": dep.ga,
                        "version": dep.effective_known_version or dep.declared_version or "<unresolved>",
                        "scope": dep.scope,
                        "status": dep.version_source,
                        "origin": "internal module" if dep.ga in internal_ids else "direct (declared)",
                        "module": mod_id,
                        "evidence": dep.to_dict(),
                    }
                )

        self._apply_filters()

    def _populate_dependency_tree(
        self, query: str, scope_f: str, mod_f: str
    ) -> None:
        """Render a clean hierarchical Module -> Dependency -> Internal Sub-dependency tree."""
        self.dep_tree.clear()
        internal_ids = set(self._parsed_poms.keys())

        def _add_module_deps(
            parent_item: QTreeWidgetItem,
            mod_id: str,
            visited: set[str],
            depth: int,
        ) -> int:
            pom = self._parsed_poms.get(mod_id)
            if pom is None or depth > 6:
                return 0
            added = 0
            # Show internal module dependencies first, then external dependencies sorted by scope & coordinate
            sorted_deps = sorted(
                pom.dependencies,
                key=lambda d: (0 if d.ga in internal_ids else 1, d.scope, d.ga),
            )
            for dep in sorted_deps:
                if scope_f != "ALL" and dep.scope != scope_f:
                    continue
                ver = dep.effective_known_version or dep.declared_version or "<unresolved>"
                is_internal = dep.ga in internal_ids
                kind_label = "internal module" if is_internal else ("external (optional)" if dep.optional else "external library")

                # Match search query against node OR any nested child when internal
                haystack = f"{dep.ga} {ver} {dep.scope} {mod_id}".lower()
                child_item = QTreeWidgetItem([dep.ga, ver, dep.scope, dep.version_source, kind_label])
                child_item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    {"coordinate": dep.ga, "evidence": dep.to_dict()},
                )
                sub_added = 0
                if is_internal and dep.ga not in visited:
                    sub_added = _add_module_deps(child_item, dep.ga, visited | {dep.ga}, depth + 1)

                if not query or (query in haystack) or sub_added > 0:
                    parent_item.addChild(child_item)
                    added += 1
            return added

        target_modules = (
            [mod_f]
            if (mod_f != "ALL MODULES" and mod_f in self._parsed_poms)
            else sorted(self._parsed_poms.keys())
        )
        for mod_id in target_modules:
            pom = self._parsed_poms[mod_id]
            top_label = f"{pom.artifact_id or mod_id} ({pom.packaging})"
            top_item = QTreeWidgetItem(
                [top_label, pom.version or "", "module", "declared", f"{len(pom.dependencies)} direct deps"]
            )
            top_item.setToolTip(0, mod_id)
            top_item.setData(0, Qt.ItemDataRole.UserRole, {"coordinate": mod_id, "evidence": pom.to_dict()})
            count = _add_module_deps(top_item, mod_id, {mod_id}, 1)
            if count > 0 or not query or query in mod_id.lower():
                self.dep_tree.addTopLevelItem(top_item)
                top_item.setExpanded(True)

    def _apply_filters(self) -> None:
        query = self.search_edit.text().strip().lower()
        scope_f = self.scope_combo.currentText()
        mod_f = self.module_combo.currentText()

        # 1. Update hierarchical Dependency Tree
        self._populate_dependency_tree(query, scope_f, mod_f)

        # 2. Update Flat Dependency Table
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

    def _expand_all_trees(self) -> None:
        self.module_tree.expandAll()
        self.dep_tree.expandAll()

    def _collapse_all_trees(self) -> None:
        self.dep_tree.collapseAll()

    def _on_module_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data:
            self.details_pane.setPlainText(json.dumps(data, indent=2))
            mod_id = data.get("module_id")
            if mod_id and self.module_combo.findText(mod_id) >= 0:
                self.module_combo.setCurrentText(mod_id)

    def _on_dep_tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(data, dict):
            self.details_pane.setPlainText(json.dumps(data.get("evidence", data), indent=2))
            coord = data.get("coordinate")
            if coord:
                self.dependencySelected.emit(str(coord))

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
