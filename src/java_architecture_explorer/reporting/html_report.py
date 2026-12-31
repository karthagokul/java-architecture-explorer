"""Self-contained, offline standalone HTML report generator (embedded CSS, inline SVG, minimal vanilla JS)."""

from __future__ import annotations

import html
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from java_architecture_explorer.analyzers.archive_inspector import JAVA_MAJOR_VERSION_MAP
from java_architecture_explorer.core.redaction import SecretRedactor
from java_architecture_explorer.pipeline import AnalysisResult
from java_architecture_explorer.reporting.exporters import sanitize_host_paths
from java_architecture_explorer.reporting.svg_diagram import render_module_relationship_svg

_HUMAN_STATUS: dict[str, str] = {
    "verified": "Verified",
    "not_run": "Not run",
    "not_detected": "Not detected",
    "not_supported": "Not supported on this Java version",
    "unknown": "Not determined",
    "partial": "Partial",
    "complete": "Complete",
    "failed": "Failed",
    "declared": "Declared in Maven POM",
    "maven_resolved": "Verified by Maven",
    "archive_observed": "Found in built archive",
    "statically_inferred": "Inferred from project files",
    "runtime_observed": "Observed in runtime logs",
    "dependency_only": "Library declared (usage not confirmed in source)",
    "source_observed": "Used in Java source",
    "config_observed": "Configured in descriptors",
    "source_and_config": "Used in source and configuration",
    "pom_properties": "Maven pom.properties",
    "manifest": "JAR manifest",
    "managed_local": "Managed by local parent/BOM",
    "inherited": "Inherited from parent POM",
    "unresolved": "Unresolved statically",
}


def _human(raw: str | None, default: str = "Not available") -> str:
    if not raw:
        return default
    key = str(raw).strip()
    return _HUMAN_STATUS.get(key.lower(), key)


def _esc(value: Any, redactor: SecretRedactor) -> str:
    cleaned = sanitize_host_paths(redactor.redact_text(str(value if value is not None else "")))
    return html.escape(cleaned, quote=True)


def _badge_class(status: str) -> str:
    low = status.lower()
    if low in {"ready", "verified", "complete", "imported", "yes"}:
        return "badge badge-ok"
    if low in {"attention required", "attention", "detected", "critical", "failed"}:
        return "badge badge-warn"
    if low in {"important"}:
        return "badge badge-amber"
    return "badge badge-muted"


def _render_dependencies_section(result: AnalysisResult, redactor: SecretRedactor) -> str:
    internal_ids = set(result.parsed_poms.keys())
    scope_order = ["compile", "runtime", "provided", "test", "import", "system"]
    by_scope: dict[str, list[dict[str, str]]] = defaultdict(list)

    for mod_id, pom in sorted(result.parsed_poms.items()):
        mod_short = pom.artifact_id or mod_id
        for dep in pom.dependencies:
            sc = (dep.scope or "compile").lower()
            ver = dep.effective_known_version or dep.declared_version or "Unresolved"
            origin = "Internal module" if dep.ga in internal_ids else "External library"
            by_scope[sc].append(
                {
                    "module": mod_short,
                    "module_id": mod_id,
                    "ga": dep.ga,
                    "version": ver,
                    "scope": sc,
                    "version_source": _human(dep.version_source),
                    "origin": origin,
                    "optional": "Yes" if dep.optional else "No",
                    "provenance": dep.provenance,
                }
            )

    all_deps: list[dict[str, str]] = []
    ordered_scopes = [s for s in scope_order if s in by_scope] + sorted(
        s for s in by_scope if s not in scope_order
    )
    for sc in ordered_scopes:
        all_deps.extend(by_scope[sc])

    if not all_deps:
        return '<div class="empty-note">No Maven dependencies declared in parsed POM files.</div>'

    scope_pills = "".join(
        f'<span class="pill"><strong>{_esc(sc, redactor)}</strong>: {len(by_scope[sc]):,}</span>'
        for sc in ordered_scopes
    )

    scope_options = "".join(
        f'<option value="{_esc(sc, redactor)}">{_esc(sc, redactor)} ({len(by_scope[sc]):,})</option>'
        for sc in ordered_scopes
    )

    # Interactive filterable main table (also readable without JS!)
    all_rows_html = "\n".join(
        f'<tr data-scope="{_esc(d["scope"], redactor)}" data-search="{_esc((d["ga"] + " " + d["version"] + " " + d["module"] + " " + d["scope"]).lower(), redactor)}">'
        f'<td><code>{_esc(d["ga"], redactor)}</code></td>'
        f'<td>{_esc(d["version"], redactor)}</td>'
        f'<td><span class="scope-tag scope-{_esc(d["scope"], redactor)}">{_esc(d["scope"], redactor)}</span></td>'
        f'<td>{_esc(d["module"], redactor)}</td>'
        f'<td>{_esc(d["version_source"], redactor)}</td>'
        f'<td>{_esc(d["origin"], redactor)}</td>'
        f"</tr>"
        for d in all_deps
    )

    # Grouped-by-scope expandable panels (pure HTML <details>, usable with JS disabled)
    scope_details_parts: list[str] = []
    for sc in ordered_scopes:
        items = by_scope[sc]
        sc_rows = "\n".join(
            f"<tr><td><code>{_esc(d['ga'], redactor)}</code></td>"
            f"<td>{_esc(d['version'], redactor)}</td>"
            f"<td>{_esc(d['module'], redactor)}</td>"
            f"<td>{_esc(d['version_source'], redactor)}</td>"
            f"<td>{_esc(d['optional'], redactor)}</td>"
            f"<td class=\"mono-sm\">{_esc(d['provenance'], redactor)}</td></tr>"
            for d in items
        )
        scope_details_parts.append(
            f"<details>"
            f"<summary><strong>{_esc(sc.capitalize(), redactor)} scope</strong> ({len(items):,} declared)</summary>"
            f'<div class="table-scroll"><table><thead><tr>'
            f"<th>Library</th><th>Version</th><th>Module</th><th>Version Source</th><th>Optional</th><th>POM Provenance</th>"
            f"</tr></thead><tbody>{sc_rows}</tbody></table></div></details>"
        )

    return f"""
<p class="section-note">Maven dependency scopes describe when libraries are required during compilation, testing, or packaging.
Entries below reflect <strong>Declared in Maven POM</strong> evidence unless verified via approved Maven resolution.</p>
<div class="pill-row">{scope_pills}</div>
<div class="filter-bar" data-js-only="true">
  <label for="dep-search">Filter dependencies:</label>
  <input id="dep-search" type="search" placeholder="Search library, version, or module..." />
  <select id="dep-scope">
    <option value="">All scopes ({len(all_deps):,})</option>
    {scope_options}
  </select>
  <span id="dep-count" class="muted">{len(all_deps):,} shown</span>
</div>
<details open>
  <summary><strong>All Declared Dependencies ({len(all_deps):,})</strong></summary>
  <div class="table-scroll">
    <table id="dep-table">
      <thead><tr><th>Library</th><th>Version</th><th>Scope</th><th>Module</th><th>Version Source</th><th>Origin</th></tr></thead>
      <tbody>{all_rows_html}</tbody>
    </table>
  </div>
</details>
<div class="group-stack">
  <h3>Grouped by Maven Scope</h3>
  {"".join(scope_details_parts)}
</div>
"""


def _render_maven_build_section(result: AnalysisResult, redactor: SecretRedactor) -> str:
    if not result.parsed_poms:
        return '<div class="empty-note">No Maven POM files were parsed.</div>'

    comp_rows: list[str] = []
    parent_rows: list[str] = []
    bom_rows: list[str] = []
    unresolved_rows: list[str] = []
    plugin_rows: list[str] = []

    for mod_id, pom in sorted(result.parsed_poms.items()):
        inv = result.build_inventories.get(mod_id)
        mod_name = pom.artifact_id or mod_id
        if inv:
            dc = inv.declared_compiler
            comp_rows.append(
                f"<tr><td>{_esc(mod_name, redactor)}</td>"
                f"<td>{_esc(dc.source or 'Not specified', redactor)}</td>"
                f"<td>{_esc(dc.target or 'Not specified', redactor)}</td>"
                f"<td>{_esc(dc.release or 'Not specified', redactor)}</td>"
                f"<td class=\"mono-sm\">{_esc(dc.provenance, redactor)}</td></tr>"
            )
            for plg in inv.build_plugins:
                plugin_rows.append(
                    f"<tr><td>{_esc(mod_name, redactor)}</td>"
                    f"<td><code>{_esc(plg.ga, redactor)}</code></td>"
                    f"<td>{_esc(plg.version or 'Managed / unspecified', redactor)}</td>"
                    f"<td>Declared build plugin</td></tr>"
                )
        if pom.parent is not None:
            parent_rows.append(
                f"<tr><td>{_esc(mod_name, redactor)}</td>"
                f"<td><code>{_esc(pom.parent.ga, redactor)}:{_esc(pom.parent.version or '?', redactor)}</code></td>"
                f"<td>{_esc(pom.parent.relative_path or 'External / default', redactor)}</td></tr>"
            )
        for bom in pom.bom_imports:
            bom_rows.append(
                f"<tr><td>{_esc(mod_name, redactor)}</td>"
                f"<td><code>{_esc(bom.ga, redactor)}</code></td>"
                f"<td>{_esc(bom.effective_known_version or bom.declared_version or 'Unresolved', redactor)}</td>"
                f"<td>{_esc(_human(bom.version_source), redactor)}</td></tr>"
            )
        seen_unres: set[str] = set()
        for item in pom.unresolved_items:
            if item not in seen_unres:
                seen_unres.add(item)
                unresolved_rows.append(
                    f"<tr><td>{_esc(mod_name, redactor)}</td><td><code>{_esc(item, redactor)}</code></td></tr>"
                )
        for dep in pom.dependencies:
            for expr in dep.unresolved_expressions:
                label = f"{dep.ga}: {expr}"
                if label not in seen_unres:
                    seen_unres.add(label)
                    unresolved_rows.append(
                        f"<tr><td>{_esc(mod_name, redactor)}</td><td><code>{_esc(label, redactor)}</code></td></tr>"
                    )

    comp_table = (
        '<div class="table-scroll"><table><thead><tr>'
        "<th>Module</th><th>Compiler Source</th><th>Compiler Target</th><th>Compiler Release</th><th>POM Provenance</th>"
        f"</tr></thead><tbody>{''.join(comp_rows)}</tbody></table></div>"
        if comp_rows
        else '<div class="empty-note">No compiler settings found.</div>'
    )

    parent_block = (
        '<div class="table-scroll"><table><thead><tr><th>Module</th><th>Parent Coordinate</th><th>Relative Path</th></tr></thead>'
        f"<tbody>{''.join(parent_rows)}</tbody></table></div>"
        if parent_rows
        else '<div class="empty-note">No Maven parent declarations found.</div>'
    )

    bom_block = (
        '<div class="table-scroll"><table><thead><tr><th>Module</th><th>BOM Coordinate</th><th>Version</th><th>Status</th></tr></thead>'
        f"<tbody>{''.join(bom_rows)}</tbody></table></div>"
        if bom_rows
        else '<div class="empty-note">No BOM imports declared in parsed POMs.</div>'
    )

    unresolved_block = (
        '<div class="table-scroll"><table><thead><tr><th>Module</th><th>Unresolved Expression</th></tr></thead>'
        f"<tbody>{''.join(unresolved_rows)}</tbody></table></div>"
        if unresolved_rows
        else '<div class="empty-note">No unresolved Maven property expressions detected.</div>'
    )

    plugin_block = (
        '<div class="table-scroll"><table><thead><tr><th>Module</th><th>Plugin</th><th>Version</th><th>Kind</th></tr></thead>'
        f"<tbody>{''.join(plugin_rows)}</tbody></table></div>"
        if plugin_rows
        else '<div class="empty-note">No explicit build plugins declared.</div>'
    )

    return f"""
<p class="section-note">Compiler configuration describes the Java language/bytecode version targeted during compilation —
distinct from the JVM running Maven or the application-server runtime.</p>
<h3>Declared Compiler Settings</h3>
{comp_table}
<details>
  <summary><strong>Parent POMs ({len(parent_rows)}) &amp; BOM Imports ({len(bom_rows)})</strong></summary>
  <h4>Parent POM Relationships</h4>
  {parent_block}
  <h4>BOM Imports (scope=import)</h4>
  {bom_block}
</details>
<details>
  <summary><strong>Unresolved Property Expressions ({len(unresolved_rows)})</strong></summary>
  {unresolved_block}
</details>
<details>
  <summary><strong>Declared Build Plugins ({len(plugin_rows)})</strong></summary>
  {plugin_block}
</details>
"""


def _render_artifacts_section(result: AnalysisResult, redactor: SecretRedactor) -> str:
    if not result.inventories:
        return (
            '<div class="empty-note">No existing JAR, WAR, or EAR build artifacts were discovered under the project '
            "(or supplied via <code>--artifacts</code>). Build the project separately or supply archive paths to inspect packaged libraries.</div>"
        )

    all_archives = [arch for top in result.inventories for arch in top.all_nested_archives()]
    top_rows = "\n".join(
        f"<tr><td><code>{_esc(a.display_location, redactor)}</code></td>"
        f"<td>{_esc(a.archive_type.upper(), redactor)}</td>"
        f"<td>{_esc(', '.join(a.maven_coordinates) or 'Not identified', redactor)}</td>"
        f"<td>{_esc(_human(a.coordinate_source), redactor)}</td>"
        f"<td>{len(a.class_entries):,}</td>"
        f"<td>{len(a.embedded_archives):,}</td>"
        f"<td>{_esc('; '.join(a.errors) or 'OK', redactor)}</td></tr>"
        for a in result.inventories
    )
    all_rows = "\n".join(
        f"<tr><td><code>{_esc(a.display_location, redactor)}</code></td>"
        f"<td>{_esc(a.archive_type.upper(), redactor)}</td>"
        f"<td>{_esc(', '.join(a.maven_coordinates) or 'Not identified', redactor)}</td>"
        f"<td>{_esc(_human(a.coordinate_source), redactor)}</td>"
        f"<td>{len(a.class_entries):,}</td>"
        f"<td class=\"mono-sm\">{_esc(a.sha256[:16], redactor)}</td></tr>"
        for a in all_archives
    )
    pkg_cmp = result.packaged_vs_declared
    verified_pkg = pkg_cmp.get("packaged_verified_coordinates", [])
    decl_not_pkg = pkg_cmp.get("declared_not_packaged", [])
    unverified_cnt = pkg_cmp.get("unverified_packaged_count", 0)

    return f"""
<p class="section-note">Inspected read-only via Python <code>zipfile</code> without extracting into the project.
Maven coordinates are verified only from embedded <code>pom.properties</code> or manifest metadata — never guessed from filenames.</p>
<div class="pill-row">
  <span class="pill"><strong>Top-level archives</strong>: {len(result.inventories):,}</span>
  <span class="pill"><strong>Total incl. nested JARs</strong>: {len(all_archives):,}</span>
  <span class="pill"><strong>Verified packaged coordinates</strong>: {len(verified_pkg):,}</span>
  <span class="pill"><strong>Unidentified archives</strong>: {unverified_cnt:,}</span>
  <span class="pill"><strong>Declared but not packaged</strong>: {len(decl_not_pkg):,}</span>
</div>
<div class="table-scroll">
  <table>
    <thead><tr><th>Top-Level Archive</th><th>Type</th><th>Verified Coordinate</th><th>Identification</th><th>Classes</th><th>Nested JARs</th><th>Status</th></tr></thead>
    <tbody>{top_rows}</tbody>
  </table>
</div>
<details>
  <summary><strong>Full Archive Inventory Including Nested JARs ({len(all_archives):,})</strong></summary>
  <div class="table-scroll">
    <table>
      <thead><tr><th>Archive Location</th><th>Type</th><th>Verified Coordinate</th><th>Identification</th><th>Classes</th><th>SHA-256 (prefix)</th></tr></thead>
      <tbody>{all_rows}</tbody>
    </table>
  </div>
</details>
"""


def _render_bytecode_section(result: AnalysisResult, redactor: SecretRedactor) -> str:
    bc = result.bytecode
    if not bc.major_version_counts:
        note = bc.limitation or "No .class files were available for bytecode inspection."
        return f'<div class="empty-note">{_esc(note, redactor)}</div>'

    total = max(1, bc.total_classes_scanned)
    rows_html: list[str] = []
    for major, count in sorted(bc.major_version_counts.items()):
        label = JAVA_MAJOR_VERSION_MAP.get(major, f"Java (major {major})")
        pct = (count / total) * 100.0
        rows_html.append(
            f"<tr><td><strong>{_esc(label, redactor)}</strong></td>"
            f"<td>{major}</td>"
            f"<td>{count:,} ({pct:.1f}%)</td>"
            f'<td><div class="bar-track"><div class="bar-fill" style="width:{max(2.0, pct):.1f}%"></div></div></td></tr>'
        )

    return f"""
<p class="section-note">Observed from compiled <code>.class</code> headers (<code>0xCAFEBABE</code>) inside existing archives.
Lower bytecode versions do not guarantee runtime compatibility on newer JVMs because removed or encapsulated JDK APIs still fail at runtime.</p>
<div class="pill-row">
  <span class="pill"><strong>Classes scanned</strong>: {bc.total_classes_scanned:,}</span>
  <span class="pill"><strong>Multi-release JAR entries</strong>: {bc.multi_release_entries_count:,}</span>
</div>
<div class="table-scroll">
  <table>
    <thead><tr><th>Java Version</th><th>Class Major</th><th>Classes</th><th>Distribution</th></tr></thead>
    <tbody>{"".join(rows_html)}</tbody>
  </table>
</div>
"""


def _render_duplicates_section(result: AnalysisResult, redactor: SecretRedactor) -> str:
    dg = result.duplicate_groups
    dups = result.bytecode.duplicate_classes

    if not dg.groups:
        return f'<div class="empty-note">{_esc(dg.summary_text, redactor)}</div>'

    group_rows = "\n".join(
        f"<tr>"
        f'<td><span class="{_badge_class(g.severity)}">{_esc(g.severity, redactor)}</span></td>'
        f"<td><code>{_esc(g.library_label, redactor)}</code></td>"
        f"<td>{g.duplicate_class_count:,}</td>"
        f"<td>{_esc(g.explanation, redactor)}</td>"
        f"</tr>"
        for g in dg.groups
    )

    class_rows = "\n".join(
        f'<tr data-sev="{"critical" if not d.identical_hashes else "other"}" '
        f'data-search="{_esc((d.fqcn + " " + " ".join(str(o.get("archive_location", "")) for o in d.occurrences)).lower(), redactor)}">'
        f"<td><code>{_esc(d.fqcn, redactor)}</code></td>"
        f"<td>{len(d.occurrences)}</td>"
        f'<td><span class="{"badge badge-warn" if not d.identical_hashes else "badge badge-muted"}">'
        f'{"Differs (conflict risk)" if not d.identical_hashes else "Identical bytecode"}</span></td>'
        f'<td class="mono-sm">{_esc(", ".join(str(o.get("archive_location", "")) for o in d.occurrences[:4]), redactor)}</td>'
        f"</tr>"
        for d in dups
    )

    return f"""
<p><strong>{_esc(dg.summary_text, redactor)}</strong></p>
<div class="pill-row">
  <span class="badge badge-warn">Critical (differing bytecode): {dg.counts_by_severity.get("Critical", 0):,}</span>
  <span class="badge badge-amber">Important (distinct libraries): {dg.counts_by_severity.get("Important", 0):,}</span>
  <span class="badge badge-muted">Informational (same library): {dg.counts_by_severity.get("Informational", 0):,}</span>
</div>
<div class="table-scroll">
  <table>
    <thead><tr><th>Severity</th><th>Library / Libraries</th><th>Duplicate Classes</th><th>Summary</th></tr></thead>
    <tbody>{group_rows}</tbody>
  </table>
</div>
<details>
  <summary><strong>Full Class-Level Duplicate List ({len(dups):,} classes)</strong></summary>
  <div class="filter-bar" data-js-only="true">
    <label for="dup-search">Filter duplicate classes:</label>
    <input id="dup-search" type="search" placeholder="Search class name or archive..." />
    <select id="dup-sev">
      <option value="">All ({len(dups):,})</option>
      <option value="critical">Differs / Critical only</option>
      <option value="other">Identical bytecode only</option>
    </select>
    <span id="dup-count" class="muted">{len(dups):,} shown</span>
  </div>
  <div class="table-scroll">
    <table id="dup-table">
      <thead><tr><th>Class Name (FQCN)</th><th>Archives</th><th>Bytecode Match</th><th>Archive Locations</th></tr></thead>
      <tbody>{class_rows}</tbody>
    </table>
  </div>
</details>
"""


def _render_integrations_section(result: AnalysisResult, redactor: SecretRedactor) -> str:
    if not result.integrations:
        return (
            '<div class="empty-note">No REST, SOAP, OData, JMS, JDBC, or JPA integration indicators were detected statically.</div>'
        )
    rows = "\n".join(
        f"<tr><td><strong>{_esc(item.technology, redactor)}</strong></td>"
        f"<td>{_esc(_human(item.confidence), redactor)}</td>"
        f'<td class="mono-sm">{_esc(", ".join(item.endpoints_or_resources[:10]) or "—", redactor)}</td>'
        f"<td>{_esc(item.summary, redactor)}</td></tr>"
        for item in result.integrations
    )
    return f"""
<p class="section-note">Distinguishes technologies confirmed in Java source or configuration files from libraries that are only declared in POMs.
Credentials in connection URLs are redacted.</p>
<div class="table-scroll">
  <table>
    <thead><tr><th>Technology</th><th>Evidence Basis</th><th>Endpoints / Resources</th><th>Summary</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</div>
"""


def _render_app_server_section(result: AnalysisResult, redactor: SecretRedactor) -> str:
    wl = result.weblogic
    rt = result.runtime_evidence
    has_weblogic = wl.is_weblogic_project
    has_runtime = rt is not None

    if not has_weblogic and not has_runtime:
        std_note = (
            f"Standard servlet descriptor(s) parsed ({', '.join(wl.descriptors_parsed)}), but no WebLogic-specific descriptors or server runtime logs were found."
            if wl.descriptors_parsed
            else "No application-server deployment descriptors (such as WebLogic descriptors), server library inventories, or runtime logs were detected or supplied."
        )
        return f"""
<p class="section-note">Application servers are runtime environments distinct from Java compiler settings and Maven build tools.
Server-specific findings are shown only when supported by deployment descriptors, supplied server inventories, or runtime logs.</p>
<div class="empty-note">{_esc(std_note, redactor)}</div>
"""

    blocks: list[str] = [
        '<p class="section-note">Application servers are runtime environments distinct from Java compiler settings and Maven dependency declarations. '
        'A Maven <code>provided</code> dependency does not by itself prove the target server supplies that library.</p>'
    ]

    if has_weblogic:
        lib_refs_str = ", ".join(
            f"{ref.get('library_name', '?')} (spec={ref.get('specification_version') or '?'})"
            for ref in wl.library_refs
        ) or "None"
        blocks.append(
            f"""
<h3>WebLogic Deployment Descriptors (Optional Integration — Detected)</h3>
<div class="table-scroll">
  <table>
    <tbody>
      <tr><th>Descriptors parsed</th><td><code>{_esc(", ".join(wl.descriptors_parsed), redactor)}</code></td></tr>
      <tr><th>Context roots</th><td><code>{_esc(", ".join(wl.context_roots) or "None", redactor)}</code></td></tr>
      <tr><th>Shared library references</th><td>{_esc(lib_refs_str, redactor)}</td></tr>
      <tr><th>Configured JNDI / resources</th><td><code>{_esc(", ".join(wl.configured_resources) or "None", redactor)}</code></td></tr>
    </tbody>
  </table>
</div>
<details>
  <summary><strong>WebLogic Classloader Rules &amp; Declared Provided Dependencies</strong></summary>
  <ul>
    <li><strong>prefer-web-inf-classes:</strong> {_esc(wl.prefer_web_inf_classes, redactor)}</li>
    <li><strong>prefer-application-packages ({len(wl.prefer_application_packages)}):</strong> <code>{_esc(", ".join(wl.prefer_application_packages) or "None", redactor)}</code></li>
    <li><strong>prefer-application-resources ({len(wl.prefer_application_resources)}):</strong> <code>{_esc(", ".join(wl.prefer_application_resources) or "None", redactor)}</code></li>
    <li><strong>Declared Maven <code>provided</code> dependencies (not confirmed as server-supplied without server inventory):</strong> <code>{_esc(", ".join(wl.server_supplied_candidates) or "None", redactor)}</code></li>
  </ul>
</details>
"""
        )

    if has_runtime and rt is not None:
        err_rows = "\n".join(
            f"<tr><td>{_esc(e.category, redactor)}</td>"
            f"<td>{_esc(e.observed_error, redactor)}</td>"
            f"<td>{_esc(e.inferred_cause, redactor)}</td>"
            f'<td class="mono-sm">{_esc(e.provenance, redactor)}</td></tr>'
            for e in rt.runtime_errors
        )
        overlap_rows = "\n".join(
            f"<tr><td>{_esc(o.get('library', ''), redactor)}</td>"
            f"<td>{_esc(o.get('app_archive', ''), redactor)}</td>"
            f"<td>{_esc(o.get('server_entry', ''), redactor)}</td></tr>"
            for o in rt.server_vs_app_overlaps
        )
        blocks.append(
            f"""
<h3>Supplied Server Inventory &amp; Runtime Evidence ({_esc(rt.run_label, redactor)})</h3>
<div class="pill-row">
  <span class="pill"><strong>Server libraries supplied</strong>: {len(rt.server_libraries):,}</span>
  <span class="pill"><strong>Server/app overlaps</strong>: {len(rt.server_vs_app_overlaps):,}</span>
  <span class="pill"><strong>Observed class origins</strong>: {len(rt.observed_class_origins):,}</span>
  <span class="pill"><strong>Observed runtime errors</strong>: {len(rt.runtime_errors):,}</span>
</div>
{f'<details open><summary><strong>Observed Runtime Errors vs Inferred Causes ({len(rt.runtime_errors)})</strong></summary><div class="table-scroll"><table><thead><tr><th>Category</th><th>Observed Error (Verified)</th><th>Inferred Cause (Hypothesis)</th><th>Log Reference</th></tr></thead><tbody>{err_rows}</tbody></table></div></details>' if err_rows else ''}
{f'<details><summary><strong>Server vs Packaged Archive Overlaps ({len(rt.server_vs_app_overlaps)})</strong></summary><div class="table-scroll"><table><thead><tr><th>Library</th><th>Application Archive</th><th>Server Inventory Entry</th></tr></thead><tbody>{overlap_rows}</tbody></table></div></details>' if overlap_rows else ''}
"""
        )

    return "\n".join(blocks)


def _render_compatibility_section(result: AnalysisResult, redactor: SecretRedactor) -> str:
    parts: list[str] = [
        '<p class="section-note">Optional tool checks require explicit CLI approval (<code>--approve-maven</code> / '
        "<code>--approve-jdk-checks</code>) and local Java/Maven installations. Unavailable or skipped checks are never treated as a pass.</p>"
    ]

    # Maven resolution block
    mv = result.maven_resolution
    if mv is None:
        parts.append(
            '<div class="kv-card"><h4>Maven Dependency Resolution</h4>'
            '<p><span class="badge badge-muted">Not run</span> '
            "Run with <code>--approve-maven</code> to execute offline Maven resolution (<code>dependency:tree -Dverbose</code> and <code>help:effective-pom</code>).</p></div>"
        )
    else:
        conflict_rows = "\n".join(
            f"<tr><td><code>{_esc(c.library_ga, redactor)}</code></td>"
            f"<td>{_esc(', '.join(c.resolved_versions) or '?', redactor)}</td>"
            f"<td>{_esc(', '.join(c.conflicting_versions) or 'None', redactor)}</td>"
            f"<td>{_esc(', '.join(c.requesting_modules), redactor)}</td></tr>"
            for c in result.resolved_conflicts
        )
        cmds_html = "".join(f"<li><code>{_esc(cmd, redactor)}</code></li>" for cmd in mv.commands_executed)
        parts.append(
            f"""
<div class="kv-card">
  <h4>Maven Dependency Resolution <span class="{_badge_class(mv.status.value)}">{_esc(_human(mv.status.value), redactor)}</span></h4>
  <p><strong>Mode:</strong> {"Offline (-o)" if mv.offline_mode else "Online"} |
     <strong>Maven:</strong> {_esc(mv.maven_version or "Unknown", redactor)} |
     <strong>Maven JVM:</strong> {_esc(mv.maven_jvm_version or "Unknown", redactor)} |
     <strong>Version conflicts observed:</strong> {len(result.resolved_conflicts)}</p>
  {f'<div class="table-scroll"><table><thead><tr><th>Library</th><th>Selected Version</th><th>Omitted Conflicting Version(s)</th><th>Modules</th></tr></thead><tbody>{conflict_rows}</tbody></table></div>' if conflict_rows else ''}
  <details>
    <summary><strong>Maven Commands &amp; Redacted Output</strong></summary>
    <ul>{cmds_html}</ul>
    <pre class="code-box">{_esc(mv.dependency_tree_raw[:12000] or "(no tree output captured)", redactor)}</pre>
  </details>
</div>
"""
        )

    # JDK compatibility block
    jdk = result.jdk_report
    if jdk is None:
        parts.append(
            '<div class="kv-card"><h4>Java API Compatibility (jdeps / jdeprscan)</h4>'
            '<p><span class="badge badge-muted">Not run</span> '
            "Run with <code>--approve-jdk-checks</code> to inspect existing JAR/WAR/EAR archives with installed JDK tools.</p></div>"
        )
    else:
        jc = jdk.jdk_compatibility
        jdeps_s = _human(jc.jdeps_status.value) if jc else "Not run"
        jdepr_s = _human(jc.jdeprscan_status.value) if jc else "Not run"
        finding_rows = "\n".join(
            f"<tr><td>{_esc(f.tool, redactor)}</td><td>{_esc(f.kind, redactor)}</td>"
            f"<td><code>{_esc(f.symbol, redactor)}</code></td><td>{_esc(f.detail, redactor)}</td></tr>"
            for f in (jc.findings[:200] if jc else ())
        )
        obs_items = "".join(
            f"<li><strong>{_esc(o.title, redactor)}:</strong> {_esc(o.summary, redactor)}</li>"
            for o in jdk.observations
        )
        cmds_html = "".join(
            f"<li><code>{_esc(cmd, redactor)}</code></li>"
            for cmd in (jc.commands_executed if jc else ())
        )
        parts.append(
            f"""
<div class="kv-card">
  <h4>Java API Compatibility ({_esc(jdk.profile_name, redactor)})</h4>
  <p><strong>jdeps:</strong> {_esc(jdeps_s, redactor)} |
     <strong>jdeprscan:</strong> {_esc(jdepr_s, redactor)} |
     <strong>Tool JVM:</strong> {_esc(jdk.maven_jvm_version or "Unknown", redactor)}</p>
  {f'<ul>{obs_items}</ul>' if obs_items else ''}
  {f'<details><summary><strong>JDK Compatibility Findings ({len(jc.findings) if jc else 0})</strong></summary><div class="table-scroll"><table><thead><tr><th>Tool</th><th>Kind</th><th>Symbol</th><th>Detail</th></tr></thead><tbody>{finding_rows}</tbody></table></div></details>' if finding_rows else ''}
  {f'<details><summary><strong>JDK Commands Executed</strong></summary><ul>{cmds_html}</ul></details>' if cmds_html else ''}
</div>
"""
        )

    return "\n".join(parts)


def render_standalone_html_report(result: AnalysisResult) -> str:
    """Render one complete, self-contained, offline HTML report containing all 11 sections."""
    redactor = result.redactor
    s = result.summary

    # Section 2: Module table + inline SVG diagram
    svg_diagram = render_module_relationship_svg(result.dependency_graph, redactor=redactor)
    all_mods = list(result.structure.all_modules())
    mod_rows_html = "\n".join(
        f"<tr><td><strong>{_esc(m.artifact_id or m.module_id, redactor)}</strong></td>"
        f"<td><code>{_esc(m.module_id, redactor)}</code></td>"
        f"<td>{_esc(m.packaging, redactor)}</td>"
        f"<td>{_esc('Reactor module' if m.is_reactor_module else ('Conditional (' + ','.join(m.conditional_profiles) + ')' if m.conditional_profiles else 'Standalone POM'), redactor)}</td>"
        f"<td><code>{_esc(m.relative_path, redactor)}</code></td>"
        f"<td>{len(result.parsed_poms[m.module_id].dependencies) if m.module_id in result.parsed_poms else 0}</td></tr>"
        for m in all_mods
    )

    # Section 11: Coverage, Evidence Sources, Skipped Checks, Limitations
    cov_rows = "\n".join(
        f"<tr><td>{_esc(area.replace('_', ' ').title(), redactor)}</td>"
        f'<td><span class="{_badge_class(status)}">{_esc(_human(status), redactor)}</span></td></tr>'
        for area, status in sorted(result.coverage.items())
    )
    skipped_items = "\n".join(f"<li>{_esc(x, redactor)}</li>" for x in result.skipped_checks)
    limitation_items = "\n".join(f"<li>{_esc(x, redactor)}</li>" for x in result.limitations)
    diag_items = "\n".join(f"<li>{_esc(x, redactor)}</li>" for x in result.structure.diagnostics)

    sec_deps = _render_dependencies_section(result, redactor)
    sec_build = _render_maven_build_section(result, redactor)
    sec_arts = _render_artifacts_section(result, redactor)
    sec_bc = _render_bytecode_section(result, redactor)
    sec_dups = _render_duplicates_section(result, redactor)
    sec_ints = _render_integrations_section(result, redactor)
    sec_srv = _render_app_server_section(result, redactor)
    sec_compat = _render_compatibility_section(result, redactor)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:;" />
<title>Java Architecture Report — {_esc(s.project_name, redactor)}</title>
<style>
  :root {{
    --bg: #f8fafc; --card: #ffffff; --border: #e2e8f0; --text: #0f172a; --muted: #64748b;
    --primary: #2563eb; --ok-bg: #dcfce7; --ok-fg: #166534; --warn-bg: #fee2e2; --warn-fg: #991b1b;
    --amber-bg: #fef3c7; --amber-fg: #92400e; --muted-bg: #f1f5f9; --muted-fg: #334155;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: "Segoe UI", system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; font-size: 14px; }}
  .wrap {{ max-width: 1220px; margin: 0 auto; padding: 20px 24px 48px; }}
  header.hero {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 20px 24px; margin-bottom: 16px; }}
  .hero-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }}
  h1 {{ margin: 0 0 4px 0; font-size: 22px; color: var(--text); }}
  h2 {{ margin: 0 0 10px 0; font-size: 17px; color: var(--text); border-bottom: 1px solid var(--border); padding-bottom: 6px; }}
  h3 {{ margin: 14px 0 8px 0; font-size: 15px; color: #1e293b; }}
  h4 {{ margin: 10px 0 6px 0; font-size: 14px; color: #334155; }}
  .meta-line {{ font-size: 12px; color: var(--muted); margin: 2px 0; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 10px; margin-top: 14px; }}
  .kpi {{ background: #f8fafc; border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }}
  .kpi .k {{ font-size: 11px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.03em; }}
  .kpi .v {{ font-size: 18px; font-weight: 700; color: var(--text); margin-top: 2px; word-break: break-word; }}
  nav.toc {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; margin-bottom: 18px; }}
  nav.toc a {{ text-decoration: none; color: var(--primary); font-size: 12px; font-weight: 600; padding: 4px 8px; border-radius: 5px; background: #eff6ff; }}
  nav.toc a:hover {{ background: #dbeafe; }}
  .toc-tools {{ margin-left: auto; display: flex; gap: 6px; }}
  button.btn {{ background: #fff; color: var(--text); border: 1px solid #cbd5e1; border-radius: 5px; padding: 4px 10px; font-size: 12px; cursor: pointer; font-weight: 500; }}
  button.btn:hover {{ background: #eff6ff; border-color: var(--primary); color: var(--primary); }}
  section.card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 18px 22px; margin-bottom: 16px; }}
  .section-note {{ font-size: 13px; color: var(--muted); margin: 0 0 12px 0; }}
  .badge {{ display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; white-space: nowrap; }}
  .badge-ok {{ background: var(--ok-bg); color: var(--ok-fg); border: 1px solid #86efac; }}
  .badge-warn {{ background: var(--warn-bg); color: var(--warn-fg); border: 1px solid #fca5a5; }}
  .badge-amber {{ background: var(--amber-bg); color: var(--amber-fg); border: 1px solid #fcd34d; }}
  .badge-muted {{ background: var(--muted-bg); color: var(--muted-fg); border: 1px solid #cbd5e1; }}
  .pill-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0 12px; }}
  .pill {{ background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 6px; padding: 4px 10px; font-size: 12px; color: #334155; }}
  .scope-tag {{ display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 11px; font-weight: 600; background: #eef2ff; color: #3730a3; }}
  .scope-provided {{ background: #fef3c7; color: #92400e; }}
  .scope-test {{ background: #f1f5f9; color: #475569; }}
  .scope-runtime {{ background: #dcfce7; color: #166534; }}
  .table-scroll {{ overflow-x: auto; margin: 8px 0 12px; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
  th, td {{ border: 1px solid var(--border); padding: 7px 9px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; color: #334155; font-weight: 600; white-space: nowrap; }}
  code {{ font-family: Consolas, "Courier New", monospace; font-size: 12px; background: #f1f5f9; padding: 1px 4px; border-radius: 3px; }}
  .mono-sm {{ font-family: Consolas, "Courier New", monospace; font-size: 11.5px; word-break: break-all; }}
  .empty-note {{ background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 6px; padding: 12px 14px; color: var(--muted); font-size: 13px; }}
  details {{ border: 1px solid var(--border); border-radius: 6px; padding: 8px 12px; margin: 10px 0; background: #fcfdff; }}
  summary {{ cursor: pointer; font-size: 13px; color: #1e293b; }}
  .filter-bar {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 10px 0; padding: 8px 10px; background: #f8fafc; border: 1px solid var(--border); border-radius: 6px; }}
  .filter-bar input, .filter-bar select {{ border: 1px solid #cbd5e1; border-radius: 5px; padding: 5px 8px; font-size: 13px; background: #fff; color: var(--text); }}
  .filter-bar input {{ min-width: 240px; flex: 1; }}
  .muted {{ color: var(--muted); font-size: 12px; }}
  .svg-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; background: #fff; padding: 8px; margin-bottom: 12px; }}
  .module-svg {{ width: 100%; height: auto; max-height: 460px; display: block; }}
  .bar-track {{ width: 100%; min-width: 120px; height: 12px; background: #e2e8f0; border-radius: 6px; overflow: hidden; }}
  .bar-fill {{ height: 100%; background: var(--primary); }}
  .kv-card {{ border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; margin: 10px 0; background: #f8fafc; }}
  pre.code-box {{ background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 6px; overflow-x: auto; max-height: 320px; font-size: 12px; }}
  footer {{ text-align: center; font-size: 12px; color: var(--muted); margin-top: 24px; }}
  noscript .noscript-note {{ display: block; background: #eff6ff; border: 1px solid #bfdbfe; padding: 8px 12px; border-radius: 6px; font-size: 12px; color: #1e40af; margin-bottom: 12px; }}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero" id="sec-summary">
    <div class="hero-top">
      <div>
        <h1>{_esc(s.project_name, redactor)} — Java Architecture Report</h1>
        <div class="meta-line"><strong>Status summary:</strong> {_esc(s.status_reason, redactor)}</div>
        <div class="meta-line">
          <strong>Generated:</strong> {_esc(s.generated_utc, redactor)} |
          <strong>Analyzer:</strong> Java Architecture Explorer v{_esc(s.analyzer_version, redactor)} |
          <strong>Profile:</strong> {_esc(s.profile_label, redactor)} |
          <strong>Run state:</strong> {_esc(_human(s.run_state.value), redactor)}
        </div>
      </div>
      <div>
        <span class="{_badge_class(s.overall_status)}">{_esc(s.overall_status, redactor)}</span>
      </div>
    </div>
    <div class="kpi-grid">
      <div class="kpi"><div class="k">Maven Modules</div><div class="v">{s.module_count:,}</div></div>
      <div class="kpi"><div class="k">Declared Dependencies</div><div class="v">{s.dependency_count:,}</div></div>
      <div class="kpi"><div class="k">Artifacts (incl. nested)</div><div class="v">{s.total_artifact_count:,}</div></div>
      <div class="kpi"><div class="k">Java Source Files</div><div class="v">{s.java_file_count:,}</div></div>
      <div class="kpi"><div class="k">Duplicate Classes</div><div class="v">{s.duplicate_class_count:,}</div></div>
      <div class="kpi"><div class="k">Profile Label</div><div class="v">{_esc(s.profile_label, redactor)}</div></div>
      <div class="kpi"><div class="k">Compiler Source / Target</div><div class="v">{_esc(s.compiler_source_target, redactor)}</div></div>
      <div class="kpi"><div class="k">Observed Bytecode</div><div class="v">{_esc(s.bytecode_summary_text, redactor)}</div></div>
    </div>
  </header>

  <noscript><div class="noscript-note">JavaScript is disabled. All report sections, module diagrams, and expandable details remain fully readable.</div></noscript>

  <nav class="toc" aria-label="Report sections">
    <a href="#sec-modules">Modules</a>
    <a href="#sec-dependencies">Dependencies</a>
    <a href="#sec-build">Compiler &amp; POMs</a>
    <a href="#sec-artifacts">Artifacts</a>
    <a href="#sec-bytecode">Class Versions</a>
    <a href="#sec-duplicates">Duplicates</a>
    <a href="#sec-integrations">Integrations</a>
    <a href="#sec-appserver">App Server</a>
    <a href="#sec-compatibility">Java / Maven Checks</a>
    <a href="#sec-evidence">Evidence &amp; Limitations</a>
    <span class="toc-tools" data-js-only="true">
      <button type="button" class="btn" id="btn-expand-all">Expand All</button>
      <button type="button" class="btn" id="btn-collapse-all">Collapse All</button>
    </span>
  </nav>

  <section class="card" id="sec-modules">
    <h2>2. Maven Modules &amp; Module Relationships</h2>
    <p class="section-note">Module relationship diagram rendered with offline inline SVG. External libraries are separated into the Dependencies section below.</p>
    {svg_diagram}
    <details open>
      <summary><strong>Module Inventory ({len(all_mods)})</strong></summary>
      <div class="table-scroll">
        <table>
          <thead><tr><th>Module</th><th>Maven Coordinate</th><th>Packaging</th><th>Role</th><th>Relative Path</th><th>Direct Deps</th></tr></thead>
          <tbody>{mod_rows_html or '<tr><td colspan="6" class="muted">No Maven modules found.</td></tr>'}</tbody>
        </table>
      </div>
    </details>
  </section>

  <section class="card" id="sec-dependencies">
    <h2>3. Dependencies Grouped by Scope</h2>
    {sec_deps}
  </section>

  <section class="card" id="sec-build">
    <h2>4. Maven Parent, BOM &amp; Compiler Configuration Findings</h2>
    {sec_build}
  </section>

  <section class="card" id="sec-artifacts">
    <h2>5. Existing JAR, WAR &amp; EAR Inventory</h2>
    {sec_arts}
  </section>

  <section class="card" id="sec-bytecode">
    <h2>6. Java Class-File Versions</h2>
    {sec_bc}
  </section>

  <section class="card" id="sec-duplicates">
    <h2>7. Duplicate Classes Grouped by Library &amp; Severity</h2>
    {sec_dups}
  </section>

  <section class="card" id="sec-integrations">
    <h2>8. Detected Integration Technologies</h2>
    {sec_ints}
  </section>

  <section class="card" id="sec-appserver">
    <h2>9. Optional Application-Server Findings</h2>
    {sec_srv}
  </section>

  <section class="card" id="sec-compatibility">
    <h2>10. Optional Java Compatibility &amp; Maven Resolution Results</h2>
    {sec_compat}
  </section>

  <section class="card" id="sec-evidence">
    <h2>11. Evidence Sources, Unknowns, Skipped Checks &amp; Limitations</h2>
    <p class="section-note">Every finding distinguishes declared POM metadata, Maven-resolved trees, observed archive contents, static source inferences, and optional runtime observations. Missing evidence is never reported as a pass.</p>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Analysis Area</th><th>Coverage Status</th></tr></thead>
        <tbody>{cov_rows}</tbody>
      </table>
    </div>
    <details open>
      <summary><strong>Skipped Optional Checks ({len(result.skipped_checks)})</strong></summary>
      <ul>{skipped_items or '<li>None.</li>'}</ul>
    </details>
    <details open>
      <summary><strong>Limitations &amp; Unknowns ({len(result.limitations)})</strong></summary>
      <ul>{limitation_items or '<li>None recorded.</li>'}</ul>
    </details>
    {f'<details><summary><strong>Discovery Diagnostics ({len(result.structure.diagnostics)})</strong></summary><ul>{diag_items}</ul></details>' if diag_items else ''}
    <details>
      <summary><strong>Report Provenance Metadata</strong></summary>
      <ul>
        <li><strong>Project path:</strong> <code>{_esc(s.project_root, redactor)}</code></li>
        <li><strong>Snapshot ID:</strong> <code>{_esc(result.snapshot.snapshot_id, redactor)}</code></li>
        <li><strong>Result fingerprint (SHA-256):</strong> <code>{_esc(result.snapshot.result_fingerprint, redactor)}</code></li>
        <li><strong>Tool versions:</strong> <code>{_esc(json.dumps(result.snapshot.tool_versions, sort_keys=True), redactor)}</code></li>
      </ul>
    </details>
  </section>

  <footer>
    Generated offline by Java Architecture Explorer v{_esc(s.analyzer_version, redactor)} at {_esc(s.generated_utc, redactor)} — Read-only analysis; no analyzed project files were modified.
  </footer>
</div>
<script>
(function() {{
  function wireFilter(inputId, selectId, tableId, countId, attrName) {{
    var inp = document.getElementById(inputId);
    var sel = document.getElementById(selectId);
    var tbl = document.getElementById(tableId);
    var cnt = document.getElementById(countId);
    if (!tbl || !inp) return;
    var rows = Array.prototype.slice.call(tbl.querySelectorAll('tbody tr'));
    function apply() {{
      var q = (inp.value || '').trim().toLowerCase();
      var f = sel ? (sel.value || '') : '';
      var shown = 0;
      for (var i = 0; i < rows.length; i++) {{
        var r = rows[i];
        var okQ = !q || (r.getAttribute('data-search') || '').indexOf(q) !== -1;
        var okF = !f || (r.getAttribute(attrName) || '') === f;
        var vis = okQ && okF;
        r.style.display = vis ? '' : 'none';
        if (vis) shown++;
      }}
      if (cnt) cnt.textContent = shown + ' shown';
    }}
    inp.addEventListener('input', apply);
    if (sel) sel.addEventListener('change', apply);
  }}
  wireFilter('dep-search', 'dep-scope', 'dep-table', 'dep-count', 'data-scope');
  wireFilter('dup-search', 'dup-sev', 'dup-table', 'dup-count', 'data-sev');

  var expBtn = document.getElementById('btn-expand-all');
  var colBtn = document.getElementById('btn-collapse-all');
  if (expBtn) expBtn.addEventListener('click', function() {{
    var ds = document.querySelectorAll('details');
    for (var i = 0; i < ds.length; i++) ds[i].open = true;
  }});
  if (colBtn) colBtn.addEventListener('click', function() {{
    var ds = document.querySelectorAll('details');
    for (var i = 0; i < ds.length; i++) ds[i].open = false;
  }});
}})();
</script>
</body>
</html>
"""


def write_standalone_html_report(result: AnalysisResult, destination: Path) -> Path:
    """Write the standalone offline HTML report to disk outside the analyzed project."""
    html_text = render_standalone_html_report(result)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(html_text, encoding="utf-8")
    return destination
