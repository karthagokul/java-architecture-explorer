"""Locally bundled offline Cytoscape.js graph view with module-only default & progressive disclosure (T15)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from java_architecture_explorer.ui.dialogs import EvidenceJsonDialog
from java_architecture_explorer.ui.view_models import (
    GraphViewModel,
    TECHNICAL_TOOLTIPS,
    build_simplified_graph_view,
    readable_node_label,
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
    graph_mode: str = "modules_only",
    banner_caption: str | None = None,
) -> str:
    """Generate a 100% offline, Light-Theme, CSP-locked HTML document with readable cards and auto-fit."""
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

    normalized_nodes: list[dict[str, Any]] = []
    for n in nodes_list:
        data = dict(n.get("data", {}))
        data["short_label"] = readable_node_label(data)
        normalized_nodes.append({"data": data})

    technical_note = (
        TECHNICAL_TOOLTIPS["graph_static"]
        if is_static_only
        else TECHNICAL_TOOLTIPS["graph_resolved"]
    )

    if banner_caption:
        visible_banner = banner_caption
    elif graph_mode == "modules_only":
        visible_banner = "Showing Maven modules and module relationships. Click a module to inspect details."
    elif graph_mode == "module_expanded":
        visible_banner = "Showing project modules with expanded direct dependencies. Click any item to inspect."
    else:
        visible_banner = "Showing all modules and declared libraries. Click any item to trace relationships."
    if large_graph:
        visible_banner += f" Large view ({node_count} items): use search or focus on one module."

    payload_json = safe_json_for_script(
        {
            "elements": {"nodes": normalized_nodes, "edges": edges_list},
            "isStaticOnly": is_static_only,
            "graphMode": graph_mode,
            "largeGraph": large_graph,
            "nodeCount": node_count,
            "edgeCount": edge_count,
            "technicalNote": technical_note,
        }
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:;" />
<title>Java Architecture Explorer Graph</title>
<style>
  html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; font-family: "Segoe UI", system-ui, sans-serif; background: #ffffff; color: #0f172a; overflow: hidden; }}
  #banner {{ padding: 7px 12px; font-size: 12px; background: #f8fafc; color: #334155; border-bottom: 1px solid #e2e8f0; display: flex; justify-content: space-between; align-items: center; gap: 12px; }}
  #banner-left {{ display: flex; align-items: center; gap: 6px; }}
  #info-badge {{ display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 16px; border-radius: 50%; background: #e2e8f0; color: #475569; font-size: 11px; font-weight: 700; cursor: help; }}
  #legend {{ display: flex; gap: 12px; font-size: 11px; color: #475569; white-space: nowrap; }}
  .dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: middle; }}
  #cy {{ width: 100%; height: calc(100% - 33px); background: #ffffff; }}
  #inspector {{ position: fixed; right: 14px; bottom: 14px; width: 320px; max-width: calc(100% - 28px); background: rgba(255,255,255,0.98); border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px 14px; box-shadow: 0 6px 18px rgba(15,23,42,0.12); font-size: 12px; display: none; }}
  #inspector h4 {{ margin: 0 0 2px 0; font-size: 14px; color: #0f172a; word-break: break-word; }}
  #insp-subtitle {{ font-size: 11px; color: #64748b; margin-bottom: 8px; word-break: break-all; }}
  #insp-rows {{ width: 100%; border-collapse: collapse; margin-bottom: 8px; }}
  #insp-rows td {{ padding: 3px 0; vertical-align: top; }}
  #insp-rows td.k {{ color: #64748b; font-weight: 600; width: 92px; padding-right: 8px; }}
  #insp-rows td.v {{ color: #0f172a; word-break: break-word; }}
  #insp-json-toggle {{ background: none; border: none; color: #2563eb; cursor: pointer; font-size: 11px; padding: 0; text-decoration: underline; }}
  #insp-json {{ display: none; margin-top: 8px; padding: 8px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 4px; white-space: pre-wrap; word-break: break-word; font-family: Consolas, monospace; font-size: 11px; color: #334155; max-height: 150px; overflow-y: auto; }}
</style>
<script>{js_bundle}</script>
</head>
<body>
<div id="banner">
  <span id="banner-left">
    <span id="banner-text"></span>
    <span id="info-badge" title={safe_json_for_script(technical_note)}>?</span>
  </span>
  <span id="legend">
    <span><span class="dot" style="background:#dcfce7;border:1px solid #059669;"></span>Maven Module</span>
    <span><span class="dot" style="background:#eef2ff;border:1px solid #4f46e5;"></span>Library</span>
    <span><span class="dot" style="background:#fef3c7;border:1px solid #d97706;"></span>Provided</span>
    <span><span class="dot" style="background:#f1f5f9;border:1px solid #64748b;"></span>Test</span>
  </span>
</div>
<div id="cy"></div>
<div id="inspector">
  <h4 id="insp-title"></h4>
  <div id="insp-subtitle"></div>
  <table id="insp-rows"></table>
  <button id="insp-json-toggle" type="button">View Evidence JSON</button>
  <pre id="insp-json"></pre>
</div>
<script>
(function() {{
  const payload = {payload_json};
  document.getElementById('banner-text').textContent = {safe_json_for_script(visible_banner)};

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
          'height': 28,
          'padding': '10px',
          'font-size': 12,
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
          'height': 34,
          'padding': '12px'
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
          'width': 1.5,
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
      cy.fit(visibleNodes, 40);
      return;
    }}

    const depthMap = new Map();
    const modules = visibleNodes.filter(n => n.data('node_type') === 'module');
    const libs = visibleNodes.filter(n => n.data('node_type') !== 'module');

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
    const colGap = isLR ? 310 : 210;
    const rowGap = isLR ? 56 : 92;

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
      padding: 44
    }}).run();
    cy.fit(visibleNodes, 44);
  }}

  function addRow(tbl, key, value) {{
    const tr = document.createElement('tr');
    const tdK = document.createElement('td');
    tdK.className = 'k';
    tdK.textContent = key;
    const tdV = document.createElement('td');
    tdV.className = 'v';
    tdV.textContent = value;
    tr.appendChild(tdK);
    tr.appendChild(tdV);
    tbl.appendChild(tr);
  }}

  const jsonToggle = document.getElementById('insp-json-toggle');
  const jsonPre = document.getElementById('insp-json');
  jsonToggle.addEventListener('click', function() {{
    const visible = jsonPre.style.display === 'block';
    jsonPre.style.display = visible ? 'none' : 'block';
    jsonToggle.textContent = visible ? 'View Evidence JSON' : 'Hide Evidence JSON';
  }});

  function showInspector(node) {{
    const box = document.getElementById('inspector');
    const title = document.getElementById('insp-title');
    const sub = document.getElementById('insp-subtitle');
    const rows = document.getElementById('insp-rows');
    if (!node) {{
      box.style.display = 'none';
      return;
    }}
    const d = node.data();
    title.textContent = d.short_label || d.id || '';
    sub.textContent = d.id || '';
    rows.innerHTML = '';
    const incoming = node.incomers('node').map(n => n.data('short_label') || n.id());
    const outgoing = node.outgoers('node').map(n => n.data('short_label') || n.id());

    addRow(rows, 'Type', d.node_type === 'module' ? 'Maven Module' : 'Library');
    if (d.packaging) addRow(rows, 'Packaging', d.packaging);
    if (d.version) addRow(rows, 'Version', d.version);
    if (d.scope && d.node_type !== 'module') addRow(rows, 'Scope', d.scope);
    addRow(rows, 'Used by', incoming.length ? incoming.slice(0, 4).join(', ') + (incoming.length > 4 ? ' +' + (incoming.length - 4) + ' more' : '') : 'None');
    addRow(rows, 'Depends on', outgoing.length ? outgoing.slice(0, 4).join(', ') + (outgoing.length > 4 ? ' +' + (outgoing.length - 4) + ' more' : '') : 'None shown');

    jsonPre.style.display = 'none';
    jsonToggle.textContent = 'View Evidence JSON';
    jsonPre.textContent = JSON.stringify({{
      id: d.id,
      node_type: d.node_type,
      version: d.version || null,
      scope: d.scope || null,
      packaging: d.packaging || null,
      evidence_source: d.evidence_source || 'declared',
      used_by: node.incomers('node').map(n => n.id()),
      depends_on: node.outgoers('node').map(n => n.id())
    }}, null, 2);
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
  window.addEventListener('resize', function() {{
    cy.resize();
    cy.fit(cy.elements(':visible'), 44);
  }});

  window.__jaeCy = cy;
  window.jaeSetLayout = function(mode) {{ applyTreeLayout(mode || 'LR'); }};
  window.jaeFit = function() {{ cy.fit(cy.elements(':visible'), 44); }};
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
    const matches = cy.nodes(':visible').filter(n =>
      (n.data('id') || '').toLowerCase().includes(q) ||
      (n.data('short_label') || '').toLowerCase().includes(q)
    );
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
    """Simplified offline Cytoscape.js graph widget: module-only default with progressive expansion."""

    nodeSelected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_elements: dict[str, list[dict[str, Any]]] = {"nodes": [], "edges": []}
        self._is_static_only: bool = True
        self._graph_mode: str = "modules_only"
        self._expanded_modules: set[str] = set()
        self._current_vm: GraphViewModel = build_simplified_graph_view(
            self._full_elements, mode="modules_only"
        )
        self._last_html: str = ""
        self._web_view: Any = None
        self._advanced_mode: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        # Primary clean toolbar: Module selector, Expand dependencies, Modules only, Fit
        primary_bar = QHBoxLayout()
        primary_bar.addWidget(QLabel("Module:"))
        self.module_focus = QComboBox()
        self.module_focus.addItem("All modules", "")
        self.module_focus.setMinimumWidth(200)
        self.module_focus.currentIndexChanged.connect(self._on_module_combo_changed)
        primary_bar.addWidget(self.module_focus)

        self.expand_deps_btn = QPushButton("Expand dependencies")
        self.expand_deps_btn.setToolTip("Show direct libraries used by the selected module.")
        self.expand_deps_btn.clicked.connect(self.expand_selected_module)
        primary_bar.addWidget(self.expand_deps_btn)

        self.modules_only_btn = QPushButton("Modules only")
        self.modules_only_btn.setToolTip("Return to the simplified Maven modules view.")
        self.modules_only_btn.clicked.connect(self.show_modules_only)
        primary_bar.addWidget(self.modules_only_btn)

        self.fit_btn = QPushButton("Fit to Window")
        self.fit_btn.clicked.connect(self._on_fit)
        primary_bar.addWidget(self.fit_btn)

        primary_bar.addStretch(1)

        self.toggle_advanced_btn = QPushButton("Advanced graph options")
        self.toggle_advanced_btn.setCheckable(True)
        self.toggle_advanced_btn.toggled.connect(self.set_advanced_mode)
        primary_bar.addWidget(self.toggle_advanced_btn)
        layout.addLayout(primary_bar)

        # Advanced toolbar (hidden by default — only for advanced users!)
        self.advanced_controls_widget = QWidget()
        adv_bar = QHBoxLayout(self.advanced_controls_widget)
        adv_bar.setContentsMargins(0, 2, 0, 2)

        self.show_all_libs_btn = QPushButton("Show all libraries")
        self.show_all_libs_btn.setToolTip("Advanced: display every declared library in the graph.")
        self.show_all_libs_btn.clicked.connect(self.show_all_libraries)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Find module or library...")
        self.search_input.returnPressed.connect(self._on_search)
        self.search_btn = QPushButton("Find")
        self.search_btn.clicked.connect(self._on_search)

        self.scope_filter = QComboBox()
        self.scope_filter.addItems(["ALL", "compile", "runtime", "provided", "test"])
        self.scope_filter.currentTextChanged.connect(self._on_scope_filter)

        self.layout_combo = QComboBox()
        self.layout_combo.addItems(["Left to Right", "Top to Bottom", "Concentric"])
        self.layout_combo.currentIndexChanged.connect(self._on_layout_changed)

        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedWidth(30)
        self.zoom_in_btn.clicked.connect(self._on_zoom_in)
        self.zoom_out_btn = QPushButton("-")
        self.zoom_out_btn.setFixedWidth(30)
        self.zoom_out_btn.clicked.connect(self._on_zoom_out)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.clicked.connect(self._on_reset)

        self.view_json_btn = QPushButton("View Evidence JSON")
        self.view_json_btn.clicked.connect(self._open_graph_json)

        adv_bar.addWidget(self.show_all_libs_btn)
        adv_bar.addWidget(QLabel("Find:"))
        adv_bar.addWidget(self.search_input, stretch=2)
        adv_bar.addWidget(self.search_btn)
        adv_bar.addWidget(QLabel("Scope:"))
        adv_bar.addWidget(self.scope_filter)
        adv_bar.addWidget(QLabel("Layout:"))
        adv_bar.addWidget(self.layout_combo)
        adv_bar.addWidget(self.zoom_in_btn)
        adv_bar.addWidget(self.zoom_out_btn)
        adv_bar.addWidget(self.reset_btn)
        adv_bar.addWidget(self.view_json_btn)

        self.advanced_controls_widget.setVisible(False)
        layout.addWidget(self.advanced_controls_widget)

        # Readable status caption (technical provenance kept in tooltip only)
        self.status_label = QLabel("Analyze a project to view Maven modules and their relationships.")
        self.status_label.setStyleSheet("color: #475569; font-size: 12px;")
        layout.addWidget(self.status_label)

        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            fallback = QLabel("Interactive graph ready (offscreen rendering mode).")
            fallback.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(fallback, stretch=1)
        else:
            try:
                from PySide6.QtWebEngineWidgets import QWebEngineView

                self._web_view = QWebEngineView(self)
                layout.addWidget(self._web_view, stretch=1)
            except Exception as exc:  # pragma: no cover
                fallback = QLabel(f"Qt WebEngine unavailable: {exc}")
                layout.addWidget(fallback, stretch=1)

    @property
    def last_rendered_html(self) -> str:
        return self._last_html

    @property
    def current_view_model(self) -> GraphViewModel:
        return self._current_vm

    @property
    def graph_mode(self) -> str:
        return self._graph_mode

    def set_advanced_mode(self, enabled: bool) -> None:
        """Show or hide advanced graph controls (Show all libraries, scope filter, layout, raw JSON)."""
        self._advanced_mode = bool(enabled)
        self.advanced_controls_widget.setVisible(self._advanced_mode)
        if self.toggle_advanced_btn.isChecked() != self._advanced_mode:
            self.toggle_advanced_btn.blockSignals(True)
            self.toggle_advanced_btn.setChecked(self._advanced_mode)
            self.toggle_advanced_btn.blockSignals(False)

    def set_graph_elements(
        self,
        elements: dict[str, list[dict[str, Any]]],
        *,
        is_static_only: bool = True,
    ) -> None:
        """Load full dependency elements and render the simplified module-only view by default."""
        self._full_elements = elements
        self._is_static_only = is_static_only
        self._graph_mode = "modules_only"
        self._expanded_modules.clear()

        self.module_focus.blockSignals(True)
        self.module_focus.clear()
        self.module_focus.addItem("Select a module...", "")
        mod_nodes = [
            n["data"]
            for n in elements.get("nodes", [])
            if n.get("data", {}).get("node_type") == "module"
        ]
        for mod_data in sorted(mod_nodes, key=lambda d: readable_node_label(d).lower()):
            mid = str(mod_data.get("id", ""))
            self.module_focus.addItem(readable_node_label(mod_data), mid)
        self.module_focus.blockSignals(False)

        self._render_current_mode()

    def _render_current_mode(self) -> None:
        vm = build_simplified_graph_view(
            self._full_elements,
            mode=self._graph_mode,
            expanded_modules=self._expanded_modules,
            is_static_only=self._is_static_only,
        )
        self._current_vm = vm
        html = build_offline_cytoscape_html(
            vm.elements,
            is_static_only=self._is_static_only,
            graph_mode=vm.mode,
            banner_caption=vm.caption,
        )
        self._last_html = html
        self.status_label.setText(vm.caption)
        self.status_label.setToolTip(vm.technical_note)
        if self._web_view is not None:
            self._web_view.setHtml(html, QUrl.fromLocalFile(str(ASSETS_DIR) + "/"))

    def select_module(self, module_id: str) -> None:
        """Select a module in the graph combo without forcing library expansion."""
        idx = self.module_focus.findData(module_id)
        if idx >= 0:
            self.module_focus.setCurrentIndex(idx)

    def expand_selected_module(self, module_id: str | None = None) -> None:
        """Expand direct library dependencies for the chosen module (or first module if none chosen)."""
        target_id = module_id if isinstance(module_id, str) and module_id else str(self.module_focus.currentData() or "")
        if not target_id:
            # If user didn't pick one yet, pick the first available module cleanly
            if self.module_focus.count() > 1:
                self.module_focus.setCurrentIndex(1)
                target_id = str(self.module_focus.currentData() or "")
        if not target_id:
            return
        self._expanded_modules.add(target_id)
        self._graph_mode = "module_expanded"
        self._render_current_mode()

    def show_modules_only(self) -> None:
        """Return to the default clean Maven module-only view."""
        self._expanded_modules.clear()
        self._graph_mode = "modules_only"
        self._render_current_mode()

    def show_all_libraries(self) -> None:
        """Advanced action: display all declared libraries in the graph."""
        self._graph_mode = "all_libraries"
        self._render_current_mode()

    def highlight_library_paths(self, node_id: str) -> None:
        """Highlight a selected module or library; expand if needed so the target is visible."""
        visible_ids = {n["data"]["id"] for n in self._current_vm.elements.get("nodes", [])}
        if node_id and node_id not in visible_ids:
            # Find modules that connect to this library and expand them cleanly
            parent_mods = {
                str(e["data"]["source"])
                for e in self._full_elements.get("edges", [])
                if e.get("data", {}).get("target") == node_id
            }
            if parent_mods:
                self._expanded_modules.update(parent_mods)
                self._graph_mode = "module_expanded"
                self._render_current_mode()
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeHighlightPaths({json.dumps(node_id)});")

    def _on_module_combo_changed(self, _index: int) -> None:
        mod_id = str(self.module_focus.currentData() or "")
        if mod_id and self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeHighlightPaths({json.dumps(mod_id)});")

    def _on_search(self) -> None:
        q = self.search_input.text().strip()
        if self._web_view is not None:
            self._web_view.page().runJavaScript(f"window.jaeSearch({json.dumps(q)});")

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
        self.layout_combo.setCurrentIndex(0)
        self.show_modules_only()

    def _open_graph_json(self) -> None:
        dlg = EvidenceJsonDialog(
            "Dependency Graph",
            {
                "mode": self._current_vm.mode,
                "technical_note": self._current_vm.technical_note,
                "visible_elements": self._current_vm.elements,
            },
            parent=self,
        )
        dlg.exec()
