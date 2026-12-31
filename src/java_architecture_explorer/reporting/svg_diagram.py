"""Pure Python inline SVG Maven module relationship diagram generator (offline, zero JS required)."""

from __future__ import annotations

import html
from collections import defaultdict, deque
from typing import Any

from java_architecture_explorer.core.redaction import SecretRedactor
from java_architecture_explorer.graph.dependency_graph import DeclaredDependencyGraph


def _esc(text: Any, redactor: SecretRedactor) -> str:
    return html.escape(redactor.redact_text(str(text if text is not None else "")), quote=True)


def _short_label(node_data: dict[str, Any]) -> str:
    art = str(node_data.get("artifact_id") or "").strip()
    if art:
        return art
    raw = str(node_data.get("id") or "")
    return raw.split(":", 1)[1] if ":" in raw else raw


def render_module_relationship_svg(
    dep_graph: DeclaredDependencyGraph,
    *,
    redactor: SecretRedactor | None = None,
) -> str:
    """Render a deterministic, hierarchical left-to-right inline SVG of Maven modules and relationships."""
    eff_redactor = redactor or SecretRedactor()
    mod_elements = dep_graph.module_only_elements()
    nodes = mod_elements["nodes"]
    edges = mod_elements["edges"]

    if not nodes:
        return (
            '<div class="empty-note">No Maven modules discovered to render in the module diagram.</div>'
        )

    node_by_id: dict[str, dict[str, Any]] = {
        str(n["data"]["id"]): n["data"] for n in nodes
    }
    outgoing: dict[str, list[tuple[str, str]]] = defaultdict(list)
    incoming_count: dict[str, int] = {nid: 0 for nid in node_by_id}

    for edge in edges:
        edata = edge["data"]
        src = str(edata.get("source", ""))
        dst = str(edata.get("target", ""))
        etype = str(edata.get("edge_type", "internal_module"))
        if src in node_by_id and dst in node_by_id and src != dst:
            outgoing[src].append((dst, etype))
            incoming_count[dst] += 1

    # Compute hierarchical columns (BFS from root modules with in-degree 0)
    depth: dict[str, int] = {}
    queue: deque[str] = deque()
    roots = sorted(nid for nid, deg in incoming_count.items() if deg == 0)
    if not roots:
        roots = [sorted(node_by_id.keys())[0]]

    for root in roots:
        depth[root] = 0
        queue.append(root)

    while queue:
        curr = queue.popleft()
        curr_d = depth[curr]
        for nxt, _etype in sorted(outgoing.get(curr, [])):
            next_d = min(curr_d + 1, 6)
            if nxt not in depth or depth[nxt] < next_d:
                depth[nxt] = next_d
                queue.append(nxt)

    for nid in sorted(node_by_id.keys()):
        depth.setdefault(nid, 1)

    columns: dict[int, list[str]] = defaultdict(list)
    for nid, col in depth.items():
        columns[col].append(nid)
    for col in columns:
        columns[col].sort(key=lambda nid: _short_label(node_by_id[nid]).lower())

    box_w = 210
    box_h = 54
    col_gap = 90
    row_gap = 26
    pad_x = 32
    pad_y = 28

    col_keys = sorted(columns.keys())
    max_rows = max(len(columns[c]) for c in col_keys)
    content_h = max_rows * box_h + max(0, max_rows - 1) * row_gap
    svg_w = max(620, pad_x * 2 + len(col_keys) * box_w + max(0, len(col_keys) - 1) * col_gap)
    svg_h = max(210, pad_y * 2 + content_h + 34)

    positions: dict[str, tuple[float, float]] = {}
    for col_idx, col in enumerate(col_keys):
        items = columns[col]
        col_h = len(items) * box_h + max(0, len(items) - 1) * row_gap
        start_y = pad_y + (content_h - col_h) / 2.0
        x = pad_x + col_idx * (box_w + col_gap)
        for row_idx, nid in enumerate(items):
            y = start_y + row_idx * (box_h + row_gap)
            positions[nid] = (x, y)

    edge_svg_parts: list[str] = []
    for edge in edges:
        edata = edge["data"]
        src = str(edata.get("source", ""))
        dst = str(edata.get("target", ""))
        if src not in positions or dst not in positions or src == dst:
            continue
        etype = str(edata.get("edge_type", "internal_module"))
        sx, sy = positions[src]
        dx, dy = positions[dst]

        is_reactor = etype == "reactor_child"
        stroke = "#059669" if is_reactor else "#2563eb"
        dash = "" if is_reactor else ' stroke-dasharray="5,3"'
        marker = "url(#arrow-reactor)" if is_reactor else "url(#arrow-dep)"

        if dx >= sx + box_w:
            x1, y1 = sx + box_w, sy + box_h / 2.0
            x2, y2 = dx - 4, dy + box_h / 2.0
            cx = (x1 + x2) / 2.0
            path_d = f"M {x1:.1f} {y1:.1f} C {cx:.1f} {y1:.1f}, {cx:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}"
        elif abs(dx - sx) < 1.0:
            # Same column edge -> curve cleanly to the right
            x1, y1 = sx + box_w, sy + box_h / 2.0
            x2, y2 = dx + box_w, dy + box_h / 2.0
            cx = sx + box_w + 42
            path_d = f"M {x1:.1f} {y1:.1f} C {cx:.1f} {y1:.1f}, {cx:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}"
        else:
            x1, y1 = sx, sy + box_h / 2.0
            x2, y2 = dx + box_w + 4, dy + box_h / 2.0
            cx = (x1 + x2) / 2.0
            path_d = f"M {x1:.1f} {y1:.1f} C {cx:.1f} {y1:.1f}, {cx:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}"

        rel_desc = "Parent to child module" if is_reactor else "Internal module dependency"
        tip = _esc(f"{_short_label(node_by_id[src])} -> {_short_label(node_by_id[dst])} ({rel_desc})", eff_redactor)
        edge_svg_parts.append(
            f'  <path d="{path_d}" fill="none" stroke="{stroke}" stroke-width="2"{dash} marker-end="{marker}">'
            f"<title>{tip}</title></path>"
        )

    node_svg_parts: list[str] = []
    for nid, (x, y) in positions.items():
        ndata = node_by_id[nid]
        short_lbl = _short_label(ndata)
        if len(short_lbl) > 24:
            display_lbl = short_lbl[:21] + "..."
        else:
            display_lbl = short_lbl
        packaging = str(ndata.get("packaging") or "jar").lower()
        is_pom = packaging == "pom"
        fill = "#ecfdf5" if is_pom else "#eff6ff"
        stroke = "#059669" if is_pom else "#2563eb"
        text_color = "#065f46" if is_pom else "#1e3a8a"

        tooltip = _esc(
            f"{nid} | packaging={packaging} | path={ndata.get('relative_path') or '.'}",
            eff_redactor,
        )
        node_svg_parts.append(
            f'  <g class="svg-mod">'
            f"<title>{tooltip}</title>"
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{box_w}" height="{box_h}" rx="8" ry="8" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.8" />'
            f'<text x="{x + 12:.1f}" y="{y + 23:.1f}" font-size="13" font-weight="700" fill="{text_color}">'
            f"{_esc(display_lbl, eff_redactor)}</text>"
            f'<text x="{x + 12:.1f}" y="{y + 41:.1f}" font-size="11" fill="#475569">'
            f"packaging: {_esc(packaging, eff_redactor)}</text>"
            f"</g>"
        )

    legend_y = svg_h - 14
    return "\n".join(
        [
            f'<div class="svg-wrap">',
            f'<svg viewBox="0 0 {svg_w} {svg_h}" '
            f'role="img" aria-label="Maven module relationship diagram" class="module-svg">',
            "  <defs>",
            '    <marker id="arrow-reactor" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
            '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#059669" />',
            "    </marker>",
            '    <marker id="arrow-dep" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
            '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#2563eb" />',
            "    </marker>",
            "  </defs>",
            *edge_svg_parts,
            *node_svg_parts,
            f'  <g font-size="11" fill="#475569">',
            f'    <line x1="{pad_x}" y1="{legend_y - 4}" x2="{pad_x + 24}" y2="{legend_y - 4}" stroke="#059669" stroke-width="2" />',
            f'    <text x="{pad_x + 30}" y="{legend_y}">Parent / Reactor Module</text>',
            f'    <line x1="{pad_x + 190}" y1="{legend_y - 4}" x2="{pad_x + 214}" y2="{legend_y - 4}" stroke="#2563eb" stroke-width="2" stroke-dasharray="5,3" />',
            f'    <text x="{pad_x + 220}" y="{legend_y}">Module Dependency</text>',
            "  </g>",
            "</svg>",
            "</div>",
        ]
    )
