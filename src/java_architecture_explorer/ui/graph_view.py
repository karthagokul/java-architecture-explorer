"""Locally bundled offline Cytoscape.js graph view via Qt WebEngine (T15)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
CYTOSCAPE_JS_PATH = ASSETS_DIR / "cytoscape.min.js"
ASSETS_MANIFEST_PATH = ASSETS_DIR / "MANIFEST.json"

LARGE_GRAPH_NODE_THRESHOLD = 500
LARGE_GRAPH_EDGE_THRESHOLD = 2000


def verify_bundled_graph_assets() -> tuple[bool, str]:
    """Verify locally bundled Cytoscape.js exists and matches MANIFEST.json SHA-256."""
    if not CYTOSCAPE_JS_PATH.is_file():
        return False, f"Bundled Cytoscape.js asset missing: '{CYTOSCAPE_JS_PATH}'"
    if not ASSETS_MANIFEST_PATH.is_file():
        return False, f"Asset manifest missing: '{ASSETS_MANIFEST_PATH}'"
    try:
        manifest = json.loads(ASSETS_MANIFEST_PATH.read_text(encoding="utf-8"))
        expected = manifest["cytoscape.min.js"]["sha256"]
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        return False, f"Invalid asset manifest: {exc}"

    actual = hashlib.sha256(CYTOSCAPE_JS_PATH.read_bytes()).hexdigest()
    if actual != expected:
        return False, f"Bundled Cytoscape.js SHA-256 mismatch: expected {expected}, got {actual}"
    return True, f"cytoscape.min.js verified (v{manifest['cytoscape.min.js'].get('version')}, sha256={actual[:16]}...)"


def safe_json_for_script(data: Any) -> str:
    """Serialize JSON safely for embedding inside HTML <script> tags without XSS/script-breakout."""
    raw = json.dumps(data, ensure_ascii=True)
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def build_offline_cytoscape_html(
    elements: dict[str, list[dict[str, Any]]],
    *,
    is_static_only: bool = True,
    cytoscape_js_source: str | None = None,
) -> str:
    """Generate a 100% offline, CSP-locked HTML document embedding local Cytoscape.js."""
    js_bundle = (
        cytoscape_js_source
        if cytoscape_js_source is not None
        else CYTOSCAPE_JS_PATH.read_text(encoding="utf-8")
    )
    node_count = len(elements.get("nodes", []))
    edge_count = len(elements.get("edges", []))
    large_graph = (
        node_count >= LARGE_GRAPH_NODE_THRESHOLD or edge_count >= LARGE_GRAPH_EDGE_THRESHOLD
    )
    payload_json = safe_json_for_script(
        {
            "elements": elements,
            "isStaticOnly": is_static_only,
            "largeGraph": large_graph,
            "nodeCount": node_count,
            "edgeCount": edge_count,
        }
    )

    banner_text = (
        "Static declared graph: highlighted paths show available POM/module edges only (not exhaustive transitive closure)."
        if is_static_only
        else "Maven-resolved graph: showing resolved edges and recorded conflict evidence."
    )
    if large_graph:
        banner_text += f" Large graph ({node_count} nodes, {edge_count} edges): use filter/search or neighbor focus."

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:;" />
<title>Java Architecture Explorer Graph</title>
<style>
  html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; font-family: system-ui, sans-serif; background: #ffffff; color: #0f172a; overflow: hidden; }}
  #banner {{ padding: 6px 12px; font-size: 12px; background: #f1f5f9; color: #1e293b; border-bottom: 1px solid #cbd5e1; }}
  #cy {{ width: 100%; height: calc(100% - 30px); background: #ffffff; }}
</style>
<script>{js_bundle}</script>
</head>
<body>
<div id="banner"></div>
<div id="cy"></div>
<script>
(function() {{
  const payload = {payload_json};
  document.getElementById('banner').textContent = {safe_json_for_script(banner_text)};
  const layoutName = payload.largeGraph ? 'grid' : 'breadthfirst';
  const cy = cytoscape({{
    container: document.getElementById('cy'),
    elements: [...payload.elements.nodes, ...payload.elements.edges],
    layout: {{ name: layoutName, directed: true, padding: 24 }},
    style: [
      {{ selector: 'node', style: {{ 'label': 'data(label)', 'font-size': 10, 'color': '#0f172a', 'text-valign': 'bottom', 'text-margin-y': 4, 'background-color': '#3b82f6', 'border-width': 1, 'border-color': '#1d4ed8', 'width': 26, 'height': 26 }} }},
      {{ selector: 'node[node_type="module"]', style: {{ 'shape': 'round-rectangle', 'background-color': '#10b981', 'border-color': '#047857', 'width': 44, 'height': 28, 'font-weight': 'bold' }} }},
      {{ selector: 'node[node_type="library"]', style: {{ 'shape': 'ellipse', 'background-color': '#6366f1', 'border-color': '#4338ca' }} }},
      {{ selector: 'edge', style: {{ 'width': 1.5, 'line-color': '#94a3b8', 'target-arrow-color': '#64748b', 'target-arrow-shape': 'triangle', 'curve-style': 'bezier' }} }},
      {{ selector: 'edge[edge_type="internal_module"]', style: {{ 'line-color': '#059669', 'target-arrow-color': '#059669', 'width': 2.2 }} }},
      {{ selector: 'edge[scope="provided"]', style: {{ 'line-style': 'dashed', 'line-color': '#d97706', 'target-arrow-color': '#d97706' }} }},
      {{ selector: '.highlighted', style: {{ 'background-color': '#ea580c', 'line-color': '#ea580c', 'target-arrow-color': '#ea580c', 'width': 3 }} }},
      {{ selector: '.dimmed', style: {{ 'opacity': 0.16 }} }}
    ]
  }});
  window.__jaeCy = cy;
  window.jaeFit = function() {{ cy.fit(); }};
  window.jaeReset = function() {{ cy.elements().removeClass('highlighted dimmed').show(); cy.fit(); }};
  window.jaeSearch = function(query) {{
    const q = (query || '').toLowerCase();
    cy.elements().removeClass('highlighted dimmed');
    if (!q) return;
    const matches = cy.nodes().filter(n => (n.data('id') || '').toLowerCase().includes(q));
    cy.elements().addClass('dimmed');
    matches.removeClass('dimmed').addClass('highlighted');
    matches.connectedEdges().removeClass('dimmed');
    matches.neighborhood().removeClass('dimmed');
    if (matches.length > 0) cy.fit(matches.neighborhood().union(matches), 40);
  }};
  window.jaeHighlightPaths = function(nodeId) {{
    cy.elements().removeClass('highlighted dimmed');
    const target = cy.getElementById(nodeId);
    if (!target || target.empty()) return;
    const ancestors = target.predecessors();
    cy.elements().addClass('dimmed');
    target.removeClass('dimmed').addClass('highlighted');
    ancestors.removeClass('dimmed').addClass('highlighted');
  }};
  window.jaeFilterScope = function(scope) {{
    cy.elements().show();
    if (!scope || scope === 'ALL') return;
    cy.edges().forEach(e => {{ if ((e.data('scope') || '') !== scope) e.hide(); }});
  }};
}})();
</script>
</body>
</html>
"""


class GraphExplorerWidget(QWidget):
    """Interactive offline Cytoscape.js graph view widget embedded via Qt WebEngine."""

    nodeSelected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._elements: dict[str, list[dict[str, Any]]] = {"nodes": [], "edges": []}
        self._last_html: str = ""
        self._web_view: Any = None

        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search node coordinate / module...")
        self.search_input.returnPressed.connect(self._on_search)

        self.scope_filter = QComboBox()
        self.scope_filter.addItems(["ALL", "compile", "runtime", "provided", "test"])
        self.scope_filter.currentTextChanged.connect(self._on_scope_filter)

        self.search_btn = QPushButton("Search")
        self.search_btn.clicked.connect(self._on_search)
        self.fit_btn = QPushButton("Fit")
        self.fit_btn.clicked.connect(self._on_fit)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.clicked.connect(self._on_reset)

        controls.addWidget(QLabel("Graph Filter:"))
        controls.addWidget(self.search_input, stretch=2)
        controls.addWidget(self.scope_filter)
        controls.addWidget(self.search_btn)
        controls.addWidget(self.fit_btn)
        controls.addWidget(self.reset_btn)
        layout.addLayout(controls)

        self.status_label = QLabel("No graph loaded yet. Run analysis to render modules and dependencies.")
        layout.addWidget(self.status_label)

        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            fallback = QLabel("Graph WebEngine rendering deferred in offscreen test mode (HTML generated).")
            layout.addWidget(fallback, stretch=1)
        else:
            try:
                from PySide6.QtWebEngineWidgets import QWebEngineView

                self._web_view = QWebEngineView(self)
                layout.addWidget(self._web_view, stretch=1)
            except Exception as exc:  # pragma: no cover - fallback only if WebEngine libs missing
                fallback = QLabel(f"Qt WebEngine unavailable: {exc}")
                layout.addWidget(fallback, stretch=1)

    @property
    def last_rendered_html(self) -> str:
        return self._last_html

    def set_graph_elements(
        self,
        elements: dict[str, list[dict[str, Any]]],
        *,
        is_static_only: bool = True,
    ) -> None:
        self._elements = elements
        html = build_offline_cytoscape_html(elements, is_static_only=is_static_only)
        self._last_html = html
        nodes_n = len(elements.get("nodes", []))
        edges_n = len(elements.get("edges", []))
        mode = "Static declared" if is_static_only else "Maven-resolved"
        self.status_label.setText(f"{mode} graph rendered offline: {nodes_n} nodes, {edges_n} edges.")
        if self._web_view is not None:
            self._web_view.setHtml(html, QUrl.fromLocalFile(str(ASSETS_DIR) + "/"))

    def highlight_library_paths(self, node_id: str) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeHighlightPaths({json.dumps(node_id)});")

    def _on_search(self) -> None:
        q = self.search_input.text().strip()
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeSearch({json.dumps(q)});")

    def _on_scope_filter(self, scope: str) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeFilterScope({json.dumps(scope)});")

    def _on_fit(self) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript("window.jaeFit();")

    def _on_reset(self) -> None:
        self.search_input.clear()
        self.scope_filter.setCurrentText("ALL")
        if self._web_view is not None:
            self._web_view.page().runJavaScript("window.jaeReset();")
