"""Locally bundled offline Cytoscape.js hierarchical tree graph view via Qt WebEngine (T15)."""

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
    """Generate a 100% offline, Light-Theme, CSP-locked HTML document with hierarchical Tree layout."""
    js_bundle = (
        cytoscape_js_source
        if cytoscape_js_source is not None
        else CYTOSCAPE_JS_PATH.read_text(encoding="utf-8")
    )
    nodes_list = elements.get("nodes", [])
    edges_list = elements.get("edges", [])
    node_count = len(nodes_list)
    edge_count = len(edges_list)
    large_graph = (
        node_count >= LARGE_GRAPH_NODE_THRESHOLD or edge_count >= LARGE_GRAPH_EDGE_THRESHOLD
    )

    # Ensure every node has a concise pill label for clean non-overlapping tree rendering
    normalized_nodes: list[dict[str, Any]] = []
    for n in nodes_list:
        data = dict(n.get("data", {}))
        if not data.get("short_label"):
            art = data.get("artifact_id")
            ver = data.get("version")
            raw_lbl = str(data.get("label") or data.get("id") or "")
            if art:
                data["short_label"] = f"{art}:{ver}" if ver else str(art)
            else:
                data["short_label"] = raw_lbl
        normalized_nodes.append({"data": data})

    payload_json = safe_json_for_script(
        {
            "elements": {"nodes": normalized_nodes, "edges": edges_list},
            "isStaticOnly": is_static_only,
            "largeGraph": large_graph,
            "nodeCount": node_count,
            "edgeCount": edge_count,
        }
    )

    banner_text = (
        "Static declared dependency tree: click any node to inspect details & trace paths (not exhaustive transitive closure)."
        if is_static_only
        else "Maven-resolved dependency tree: showing resolved edges and recorded conflict evidence."
    )
    if large_graph:
        banner_text += f" Large graph ({node_count} nodes, {edge_count} edges): use Module Focus or Search."

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:;" />
<title>Java Architecture Explorer Graph</title>
<style>
  html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; font-family: "Segoe UI", system-ui, sans-serif; background: #ffffff; color: #0f172a; overflow: hidden; }}
  #banner {{ padding: 6px 12px; font-size: 12px; background: #f1f5f9; color: #1e293b; border-bottom: 1px solid #cbd5e1; display: flex; justify-content: space-between; align-items: center; }}
  #legend {{ display: flex; gap: 12px; font-size: 11px; color: #475569; }}
  .dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: middle; }}
  #cy {{ width: 100%; height: calc(100% - 31px); background: #ffffff; }}
  #inspector {{ position: fixed; right: 14px; bottom: 14px; max-width: 380px; background: rgba(255,255,255,0.97); border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px 12px; box-shadow: 0 4px 14px rgba(15,23,42,0.12); font-size: 12px; display: none; }}
  #inspector h4 {{ margin: 0 0 6px 0; font-size: 13px; color: #0f172a; word-break: break-all; }}
  #inspector pre {{ margin: 0; white-space: pre-wrap; word-break: break-word; font-family: Consolas, monospace; font-size: 11px; color: #334155; max-height: 180px; overflow-y: auto; }}
</style>
<script>{js_bundle}</script>
</head>
<body>
<div id="banner">
  <span id="banner-text"></span>
  <span id="legend">
    <span><span class="dot" style="background:#dcfce7;border:1px solid #059669;"></span>Module</span>
    <span><span class="dot" style="background:#eef2ff;border:1px solid #4f46e5;"></span>Compile/Runtime Lib</span>
    <span><span class="dot" style="background:#fef3c7;border:1px solid #d97706;"></span>Provided Lib</span>
    <span><span class="dot" style="background:#f1f5f9;border:1px solid #64748b;"></span>Test Lib</span>
  </span>
</div>
<div id="cy"></div>
<div id="inspector"><h4 id="insp-title"></h4><pre id="insp-body"></pre></div>
<script>
(function() {{
  const payload = {payload_json};
  document.getElementById('banner-text').textContent = {safe_json_for_script(banner_text)};

  const cy = cytoscape({{
    container: document.getElementById('cy'),
    elements: [...payload.elements.nodes, ...payload.elements.edges],
    layout: {{ name: 'preset' }},
    wheelSensitivity: 0.25,
    style: [
      {{
        selector: 'node',
        style: {{
          'label': 'data(short_label)',
          'shape': 'round-rectangle',
          'width': 'label',
          'height': 26,
          'padding': '8px',
          'font-size': 11,
          'color': '#0f172a',
          'text-valign': 'center',
          'text-halign': 'center',
          'background-color': '#eef2ff',
          'border-width': 1.5,
          'border-color': '#4f46e5'
        }}
      }},
      {{
        selector: 'node[node_type="module"]',
        style: {{
          'background-color': '#dcfce7',
          'border-color': '#059669',
          'border-width': 2,
          'color': '#064e3b',
          'font-weight': 'bold',
          'height': 30,
          'padding': '10px'
        }}
      }},
      {{
        selector: 'node[scope="provided"]',
        style: {{
          'background-color': '#fef3c7',
          'border-color': '#d97706',
          'border-style': 'dashed',
          'color': '#78350f'
        }}
      }},
      {{
        selector: 'node[scope="test"]',
        style: {{
          'background-color': '#f1f5f9',
          'border-color': '#64748b',
          'color': '#334155'
        }}
      }},
      {{
        selector: 'edge',
        style: {{
          'width': 1.4,
          'line-color': '#94a3b8',
          'target-arrow-color': '#64748b',
          'target-arrow-shape': 'triangle',
          'arrow-scale': 0.9,
          'curve-style': 'bezier'
        }}
      }},
      {{
        selector: 'edge[edge_type="reactor_child"]',
        style: {{
          'line-color': '#059669',
          'target-arrow-color': '#059669',
          'width': 2.0,
          'line-style': 'solid'
        }}
      }},
      {{
        selector: 'edge[edge_type="internal_module"]',
        style: {{
          'line-color': '#0284c7',
          'target-arrow-color': '#0284c7',
          'width': 2.2
        }}
      }},
      {{
        selector: 'edge[scope="provided"]',
        style: {{
          'line-style': 'dashed',
          'line-color': '#d97706',
          'target-arrow-color': '#d97706'
        }}
      }},
      {{
        selector: 'edge[scope="test"]',
        style: {{
          'line-style': 'dotted',
          'line-color': '#94a3b8',
          'target-arrow-color': '#94a3b8'
        }}
      }},
      {{
        selector: 'node.highlighted',
        style: {{
          'background-color': '#ffedd5',
          'border-color': '#ea580c',
          'border-width': 3,
          'color': '#7c2d12'
        }}
      }},
      {{
        selector: 'edge.highlighted',
        style: {{
          'line-color': '#ea580c',
          'target-arrow-color': '#ea580c',
          'width': 3
        }}
      }},
      {{
        selector: '.dimmed',
        style: {{
          'opacity': 0.16
        }}
      }}
    ]
  }});

  function applyTreeLayout(orientation) {{
    const visibleNodes = cy.nodes(':visible');
    if (visibleNodes.length === 0) return;

    if (orientation === 'concentric') {{
      visibleNodes.layout({{
        name: 'concentric',
        padding: 40,
        minNodeSpacing: 55,
        concentric: function(n) {{ return n.data('node_type') === 'module' ? 10 : 1; }},
        levelWidth: function() {{ return 2; }}
      }}).run();
      cy.fit(visibleNodes, 36);
      return;
    }}

    // Compute clean hierarchical depth levels:
    // Depth 0: root reactor/parent modules (in-degree 0 among modules)
    // Depth 1..k: child & internal modules ordered by dependency depth
    // Last column(s): external libraries grouped by their primary requesting module!
    const depthMap = new Map();
    const modules = visibleNodes.filter(n => n.data('node_type') === 'module');
    const libs = visibleNodes.filter(n => n.data('node_type') !== 'module');

    // BFS over module edges first
    const queue = [];
    modules.forEach(m => {{
      const modParents = m.incomers('node:visible[node_type="module"]');
      if (modParents.length === 0) {{
        depthMap.set(m.id(), 0);
        queue.push(m);
      }}
    }});
    if (queue.length === 0 && modules.length > 0) {{
      depthMap.set(modules[0].id(), 0);
      queue.push(modules[0]);
    }}
    let head = 0;
    while (head < queue.length) {{
      const curr = queue[head++];
      const d = depthMap.get(curr.id()) || 0;
      curr.outgoers('node:visible[node_type="module"]').forEach(child => {{
        const nextD = Math.min(d + 1, 6);
        if (!depthMap.has(child.id()) || depthMap.get(child.id()) < nextD) {{
          depthMap.set(child.id(), nextD);
          queue.push(child);
        }}
      }});
    }}
    modules.forEach(m => {{
      if (!depthMap.has(m.id())) depthMap.set(m.id(), 1);
    }});

    let maxModDepth = 0;
    depthMap.forEach(v => {{ if (v > maxModDepth) maxModDepth = v; }});
    const libDepth = maxModDepth + 1;

    // Sort libraries by primary parent module then scope then name so branches don't tangle
    libs.forEach(lib => {{ depthMap.set(lib.id(), libDepth); }});

    const columns = new Map();
    visibleNodes.forEach(n => {{
      const col = depthMap.get(n.id()) || 0;
      if (!columns.has(col)) columns.set(col, []);
      columns.get(col).push(n);
    }});

    columns.forEach((arr, col) => {{
      arr.sort((a, b) => {{
        const pa = (a.incomers('node:visible')[0] || a).id();
        const pb = (b.incomers('node:visible')[0] || b).id();
        if (col === libDepth && pa !== pb) return pa.localeCompare(pb);
        return (a.data('short_label') || a.id()).localeCompare(b.data('short_label') || b.id());
      }});
    }});

    const isLR = (orientation !== 'TB');
    const colGap = isLR ? 330 : 210;
    const rowGap = isLR ? 48 : 90;

    // Find tallest column to vertically center shorter columns
    let maxRows = 1;
    columns.forEach(arr => {{ if (arr.length > maxRows) maxRows = arr.length; }});
    const totalSpan = (maxRows - 1) * rowGap;

    const positions = {{}};
    Array.from(columns.keys()).sort((a, b) => a - b).forEach(col => {{
      const arr = columns.get(col);
      const colSpan = (arr.length - 1) * rowGap;
      const offset = (totalSpan - colSpan) / 2;
      arr.forEach((node, idx) => {{
        if (isLR) {{
          positions[node.id()] = {{ x: col * colGap, y: offset + idx * rowGap }};
        }} else {{
          positions[node.id()] = {{ x: offset + idx * colGap, y: col * 140 }};
        }}
      }});
    }});

    visibleNodes.layout({{
      name: 'preset',
      positions: function(n) {{ return positions[n.id()] || {{ x: 0, y: 0 }}; }},
      fit: true,
      padding: 40
    }}).run();
  }}

  function showInspector(node) {{
    const box = document.getElementById('inspector');
    const title = document.getElementById('insp-title');
    const body = document.getElementById('insp-body');
    if (!node) {{
      box.style.display = 'none';
      return;
    }}
    const d = node.data();
    title.textContent = d.id || d.short_label || '';
    const incoming = node.incomers('node').map(n => n.id());
    const outgoing = node.outgoers('node').map(n => n.id());
    const info = {{
      type: d.node_type,
      version: d.version || 'n/a',
      scope: d.scope || 'n/a',
      packaging: d.packaging || 'n/a',
      source: d.evidence_source || 'declared',
      used_by: incoming,
      depends_on: outgoing
    }};
    body.textContent = JSON.stringify(info, null, 2);
    box.style.display = 'block';
  }}

  cy.on('tap', 'node', function(evt) {{
    const target = evt.target;
    cy.elements().removeClass('highlighted dimmed');
    const chain = target.predecessors().union(target).union(target.outgoers());
    cy.elements().addClass('dimmed');
    chain.removeClass('dimmed').addClass('highlighted');
    showInspector(target);
  }});

  cy.on('tap', function(evt) {{
    if (evt.target === cy) {{
      cy.elements().removeClass('highlighted dimmed');
      showInspector(null);
    }}
  }});

  applyTreeLayout('LR');

  window.__jaeCy = cy;
  window.jaeSetLayout = function(mode) {{ applyTreeLayout(mode || 'LR'); }};
  window.jaeFit = function() {{ cy.fit(cy.elements(':visible'), 40); }};
  window.jaeZoomIn = function() {{ cy.zoom({{ level: cy.zoom() * 1.25, renderedPosition: {{ x: cy.width()/2, y: cy.height()/2 }} }}); }};
  window.jaeZoomOut = function() {{ cy.zoom({{ level: cy.zoom() * 0.8, renderedPosition: {{ x: cy.width()/2, y: cy.height()/2 }} }}); }};
  window.jaeReset = function() {{
    cy.elements().removeClass('highlighted dimmed').show();
    showInspector(null);
    applyTreeLayout('LR');
  }};
  window.jaeFocusModule = function(moduleId) {{
    cy.elements().removeClass('highlighted dimmed').show();
    showInspector(null);
    if (!moduleId || moduleId === 'ALL MODULES') {{
      applyTreeLayout('LR');
      return;
    }}
    const mod = cy.getElementById(moduleId);
    if (!mod || mod.empty()) return;
    const sub = mod.union(mod.successors());
    cy.elements().hide();
    sub.show();
    applyTreeLayout('LR');
    showInspector(mod);
  }};
  window.jaeSearch = function(query) {{
    const q = (query || '').toLowerCase();
    cy.elements().removeClass('highlighted dimmed');
    if (!q) {{ showInspector(null); return; }}
    const matches = cy.nodes(':visible').filter(n => (n.data('id') || '').toLowerCase().includes(q));
    cy.elements().addClass('dimmed');
    matches.removeClass('dimmed').addClass('highlighted');
    matches.connectedEdges().removeClass('dimmed').addClass('highlighted');
    matches.neighborhood().removeClass('dimmed');
    if (matches.length > 0) {{
      cy.fit(matches.neighborhood().union(matches), 50);
      showInspector(matches[0]);
    }}
  }};
  window.jaeHighlightPaths = function(nodeId) {{
    cy.elements().removeClass('highlighted dimmed');
    const target = cy.getElementById(nodeId);
    if (!target || target.empty()) return;
    const ancestors = target.predecessors();
    cy.elements().addClass('dimmed');
    target.removeClass('dimmed').addClass('highlighted');
    ancestors.removeClass('dimmed').addClass('highlighted');
    cy.fit(target.union(ancestors), 50);
    showInspector(target);
  }};
  window.jaeFilterScope = function(scope) {{
    cy.elements().show();
    if (!scope || scope === 'ALL') {{ applyTreeLayout('LR'); return; }}
    cy.edges().forEach(e => {{
      const s = e.data('scope') || '';
      const et = e.data('edge_type') || '';
      if (et !== 'reactor_child' && et !== 'internal_module' && s !== scope) {{
        e.hide();
      }}
    }});
    cy.nodes().forEach(n => {{
      if (n.data('node_type') !== 'module' && n.connectedEdges(':visible').length === 0) {{
        n.hide();
      }}
    }});
    applyTreeLayout('LR');
  }};
}})();
</script>
</body>
</html>
"""


class GraphExplorerWidget(QWidget):
    """Interactive offline Cytoscape.js hierarchical tree graph widget embedded via Qt WebEngine."""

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

        self.module_focus = QComboBox()
        self.module_focus.addItem("ALL MODULES")
        self.module_focus.currentTextChanged.connect(self._on_module_focus)

        self.scope_filter = QComboBox()
        self.scope_filter.addItems(["ALL", "compile", "runtime", "provided", "test"])
        self.scope_filter.currentTextChanged.connect(self._on_scope_filter)

        self.layout_combo = QComboBox()
        self.layout_combo.addItems(["Tree (Left -> Right)", "Tree (Top -> Bottom)", "Concentric"])
        self.layout_combo.currentIndexChanged.connect(self._on_layout_changed)

        self.search_btn = QPushButton("Search")
        self.search_btn.clicked.connect(self._on_search)
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedWidth(30)
        self.zoom_in_btn.clicked.connect(self._on_zoom_in)
        self.zoom_out_btn = QPushButton("-")
        self.zoom_out_btn.setFixedWidth(30)
        self.zoom_out_btn.clicked.connect(self._on_zoom_out)
        self.fit_btn = QPushButton("Fit")
        self.fit_btn.clicked.connect(self._on_fit)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.clicked.connect(self._on_reset)

        controls.addWidget(QLabel("Search:"))
        controls.addWidget(self.search_input, stretch=2)
        controls.addWidget(QLabel("Focus:"))
        controls.addWidget(self.module_focus, stretch=1)
        controls.addWidget(QLabel("Scope:"))
        controls.addWidget(self.scope_filter)
        controls.addWidget(QLabel("Layout:"))
        controls.addWidget(self.layout_combo)
        controls.addWidget(self.search_btn)
        controls.addWidget(self.zoom_in_btn)
        controls.addWidget(self.zoom_out_btn)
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

        # Refresh Module Focus dropdown from module nodes
        self.module_focus.blockSignals(True)
        self.module_focus.clear()
        self.module_focus.addItem("ALL MODULES")
        mod_ids = sorted(
            n["data"]["id"]
            for n in elements.get("nodes", [])
            if n.get("data", {}).get("node_type") == "module"
        )
        for mid in mod_ids:
            self.module_focus.addItem(mid)
        self.module_focus.blockSignals(False)

        nodes_n = len(elements.get("nodes", []))
        edges_n = len(elements.get("edges", []))
        mode = "Static declared" if is_static_only else "Maven-resolved"
        self.status_label.setText(
            f"{mode} dependency tree rendered offline: {nodes_n} nodes, {edges_n} edges."
        )
        if self._web_view is not None:
            self._web_view.setHtml(html, QUrl.fromLocalFile(str(ASSETS_DIR) + "/"))

    def highlight_library_paths(self, node_id: str) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeHighlightPaths({json.dumps(node_id)});")

    def _on_search(self) -> None:
        q = self.search_input.text().strip()
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeSearch({json.dumps(q)});")

    def _on_module_focus(self, module_id: str) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeFocusModule({json.dumps(module_id)});")

    def _on_scope_filter(self, scope: str) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeFilterScope({json.dumps(scope)});")

    def _on_layout_changed(self, idx: int) -> None:
        mode = "LR" if idx == 0 else ("TB" if idx == 1 else "concentric")
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeSetLayout({json.dumps(mode)});")

    def _on_zoom_in(self) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript("window.jaeZoomIn();")

    def _on_zoom_out(self) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript("window.jaeZoomOut();")

    def _on_fit(self) -> None:
        if self._web_view is not None:
            self._web_view.page().runJavaScript("window.jaeFit();")

    def _on_reset(self) -> None:
        self.search_input.clear()
        self.scope_filter.setCurrentText("ALL")
        self.module_focus.setCurrentText("ALL MODULES")
        self.layout_combo.setCurrentIndex(0)
        if self._web_view is not None:
            self._web_view.page().runJavaScript("window.jaeReset();")
