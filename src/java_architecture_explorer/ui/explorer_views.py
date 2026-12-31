"""Readable Module & Dependency Explorer with detail cards and optional Evidence JSON (T16)."""

from __future__ import annotations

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
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from java_architecture_explorer.analyzers.pom_parser import ParsedPom
from java_architecture_explorer.analyzers.project_discovery import ProjectStructure
from java_architecture_explorer.ui.dialogs import EvidenceJsonDialog
from java_architecture_explorer.ui.view_models import (
    DetailCardSection,
    build_dependency_detail_card,
    build_module_detail_card,
    humanize_label,
    technical_tooltip,
)


class ProjectExplorerWidget(QWidget):
    """Synchronized Module Tree, Dependency Tree / Flat Table, and Readable Detail Card."""

    dependencySelected = Signal(str)
    moduleExpandRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._all_rows: list[dict[str, Any]] = []
        self._parsed_poms: dict[str, ParsedPom] = {}
        self._structure: ProjectStructure | None = None
        self._current_detail_card: DetailCardSection | None = None
        self._selected_module_id: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        # Clean status banner
        self.state_banner = QLabel("Select a project folder and click Analyze Project to inspect modules and dependencies.")
        self.state_banner.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(self.state_banner)

        # Search and filter controls
        filter_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter by library, version, module, or scope...")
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

        # Left: Hierarchical Project Module Tree
        self.module_tree = QTreeWidget()
        self.module_tree.setHeaderLabels(["Module", "Packaging", "Role"])
        self.module_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.module_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.module_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.module_tree.itemClicked.connect(self._on_module_clicked)
        splitter.addWidget(self.module_tree)

        # Center: Dependency Tree View + Flat Inventory Table
        self.center_tabs = QTabWidget()

        self.dep_tree = QTreeWidget()
        self.dep_tree.setHeaderLabels(["Module / Library", "Version", "Scope", "Version Source", "Kind"])
        self.dep_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            self.dep_tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.dep_tree.itemClicked.connect(self._on_dep_tree_clicked)
        self.center_tabs.addTab(self.dep_tree, "Dependency Tree")

        self.dep_table = QTableWidget(0, 6)
        self.dep_table.setHorizontalHeaderLabels(
            ["Library", "Version", "Scope", "Version Source", "Origin", "Module"]
        )
        self.dep_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.dep_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.dep_table.setSortingEnabled(True)
        self.dep_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.dep_table.itemSelectionChanged.connect(self._on_dependency_selected)
        self.center_tabs.addTab(self.dep_table, "All Dependencies")

        splitter.addWidget(self.center_tabs)

        # Right: Readable Detail Card (NO raw JSON by default!) + optional View Evidence JSON action
        detail_container = QWidget()
        detail_layout = QVBoxLayout(detail_container)
        detail_layout.setContentsMargins(0, 0, 0, 0)

        self.details_pane = QTextBrowser()
        self.details_pane.setOpenExternalLinks(False)
        self.details_pane.setHtml(
            "<div style='color:#64748b;padding:8px;'>"
            "Select a module or library to inspect readable details."
            "</div>"
        )
        detail_layout.addWidget(self.details_pane, stretch=1)

        detail_actions = QHBoxLayout()
        self.expand_in_graph_btn = QPushButton("Expand in Graph")
        self.expand_in_graph_btn.setEnabled(False)
        self.expand_in_graph_btn.clicked.connect(self._on_expand_in_graph)

        self.view_evidence_json_btn = QPushButton("View Evidence JSON")
        self.view_evidence_json_btn.setEnabled(False)
        self.view_evidence_json_btn.setVisible(False)
        self.view_evidence_json_btn.clicked.connect(self.open_evidence_json)

        detail_actions.addWidget(self.expand_in_graph_btn)
        detail_actions.addStretch(1)
        detail_actions.addWidget(self.view_evidence_json_btn)
        detail_layout.addLayout(detail_actions)

        splitter.addWidget(detail_container)
        splitter.setSizes([280, 620, 320])
        layout.addWidget(splitter, stretch=1)

    def set_advanced_mode(self, enabled: bool) -> None:
        """Show or hide the optional View Evidence JSON action."""
        self.view_evidence_json_btn.setVisible(bool(enabled))

    @property
    def current_detail_card(self) -> DetailCardSection | None:
        return self._current_detail_card

    def set_view_state(self, state: str, message: str) -> None:
        """Display clean readable status banner."""
        self.state_banner.setText(f"{humanize_label(state)} — {message}")
        self.state_banner.setToolTip(f"Technical state: {state}")

    def load_project_data(
        self,
        structure: ProjectStructure,
        parsed_poms: dict[str, ParsedPom],
        *,
        state: str = "complete",
        state_note: str = "Project dependencies loaded.",
    ) -> None:
        """Populate hierarchical module tree, dependency tree, and flat dependency table."""
        self.set_view_state(state, state_note)
        self._structure = structure
        self._parsed_poms = parsed_poms
        self._all_rows = []
        self._current_detail_card = None
        self._selected_module_id = None
        self.view_evidence_json_btn.setEnabled(False)
        self.expand_in_graph_btn.setEnabled(False)

        self.module_tree.clear()
        self.module_combo.blockSignals(True)
        self.module_combo.clear()
        self.module_combo.addItem("ALL MODULES")

        all_mods = list(structure.all_modules())
        items_by_id: dict[str, QTreeWidgetItem] = {}

        for mod in all_mods:
            role_raw = (
                "reactor"
                if mod.is_reactor_module
                else (
                    f"conditional ({','.join(mod.conditional_profiles)})"
                    if mod.conditional_profiles
                    else "unrelated"
                )
            )
            short_name = mod.artifact_id or mod.module_id
            item = QTreeWidgetItem([short_name, mod.packaging, humanize_label(role_raw)])
            item.setToolTip(0, mod.module_id)
            item.setToolTip(2, technical_tooltip(role_raw))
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

        internal_ids = set(parsed_poms.keys())
        for mod_id, pom in sorted(parsed_poms.items()):
            for dep in pom.dependencies:
                self._all_rows.append(
                    {
                        "coordinate": dep.ga,
                        "version": dep.effective_known_version or dep.declared_version or "Not resolved",
                        "scope": dep.scope,
                        "status": humanize_label(dep.version_source),
                        "status_raw": dep.version_source,
                        "origin": "Internal module" if dep.ga in internal_ids else "Declared in POM",
                        "is_internal": dep.ga in internal_ids,
                        "module": mod_id,
                        "evidence": dep.to_dict(),
                    }
                )

        self._apply_filters()

    def _populate_dependency_tree(self, query: str, scope_f: str, mod_f: str) -> None:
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
            sorted_deps = sorted(
                pom.dependencies,
                key=lambda d: (0 if d.ga in internal_ids else 1, d.scope, d.ga),
            )
            for dep in sorted_deps:
                if scope_f != "ALL" and dep.scope != scope_f:
                    continue
                ver = dep.effective_known_version or dep.declared_version or "Not resolved"
                is_internal = dep.ga in internal_ids
                kind_label = (
                    "Internal module"
                    if is_internal
                    else ("Optional library" if dep.optional else "External library")
                )

                haystack = f"{dep.ga} {ver} {dep.scope} {mod_id}".lower()
                child_item = QTreeWidgetItem(
                    [dep.ga, ver, dep.scope, humanize_label(dep.version_source), kind_label]
                )
                child_item.setToolTip(3, technical_tooltip(dep.version_source))
                child_item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    {
                        "coordinate": dep.ga,
                        "is_module": False,
                        "is_internal": is_internal,
                        "declaring_module": mod_id,
                        "evidence": dep.to_dict(),
                    },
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
                [top_label, pom.version or "", "module", "Maven module", f"{len(pom.dependencies)} direct"]
            )
            top_item.setToolTip(0, mod_id)
            top_item.setData(
                0,
                Qt.ItemDataRole.UserRole,
                {"coordinate": mod_id, "is_module": True, "evidence": pom.to_dict()},
            )
            count = _add_module_deps(top_item, mod_id, {mod_id}, 1)
            if count > 0 or not query or query in mod_id.lower():
                self.dep_tree.addTopLevelItem(top_item)
                top_item.setExpanded(True)

    def _apply_filters(self) -> None:
        query = self.search_edit.text().strip().lower()
        scope_f = self.scope_combo.currentText()
        mod_f = self.module_combo.currentText()

        self._populate_dependency_tree(query, scope_f, mod_f)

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
                elif c_idx == 3:
                    cell.setToolTip(technical_tooltip(row.get("status_raw")))
                self.dep_table.setItem(r_idx, c_idx, cell)
        self.dep_table.setSortingEnabled(True)

    def _show_detail_card(self, card: DetailCardSection, *, module_id: str | None = None) -> None:
        self._current_detail_card = card
        self._selected_module_id = module_id
        self.details_pane.setHtml(card.to_html())
        self.view_evidence_json_btn.setEnabled(bool(card.raw_json_payload))
        self.expand_in_graph_btn.setEnabled(bool(module_id))

    def open_evidence_json(self) -> None:
        if self._current_detail_card is None:
            return
        dlg = EvidenceJsonDialog(
            self._current_detail_card.title,
            self._current_detail_card.raw_json_payload,
            parent=self,
        )
        dlg.exec()

    def _on_expand_in_graph(self) -> None:
        if self._selected_module_id:
            self.moduleExpandRequested.emit(self._selected_module_id)

    def _expand_all_trees(self) -> None:
        self.module_tree.expandAll()
        self.dep_tree.expandAll()

    def _collapse_all_trees(self) -> None:
        self.dep_tree.collapseAll()

    def _on_module_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(data, dict):
            mod_id = str(data.get("module_id") or "")
            pom = self._parsed_poms.get(mod_id)
            card = build_module_detail_card(data, pom=pom)
            self._show_detail_card(card, module_id=mod_id or None)
            if mod_id and self.module_combo.findText(mod_id) >= 0:
                self.module_combo.setCurrentText(mod_id)

    def _on_dep_tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(data, dict):
            return
        coord = str(data.get("coordinate") or "")
        if data.get("is_module"):
            pom = self._parsed_poms.get(coord)
            mod_dict = {"module_id": coord, "artifact_id": pom.artifact_id if pom else coord, "packaging": pom.packaging if pom else "jar", "is_reactor_module": True}
            card = build_module_detail_card(mod_dict, pom=pom)
            self._show_detail_card(card, module_id=coord or None)
        else:
            card = build_dependency_detail_card(
                data.get("evidence", {}),
                declaring_module=data.get("declaring_module"),
                is_internal=bool(data.get("is_internal")),
            )
            self._show_detail_card(card, module_id=None)
        if coord:
            self.dependencySelected.emit(coord)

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
            card = build_dependency_detail_card(
                row_data["evidence"],
                declaring_module=row_data.get("module"),
                is_internal=bool(row_data.get("is_internal")),
            )
            self._show_detail_card(card, module_id=None)
            self.dependencySelected.emit(row_data["coordinate"])
