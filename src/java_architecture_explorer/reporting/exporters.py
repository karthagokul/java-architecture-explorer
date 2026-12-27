"""Offline HTML, versioned JSON, and formula-safe Unicode CSV report exporters (T29)."""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any

from java_architecture_explorer.core.redaction import SecretRedactor
from java_architecture_explorer.storage.snapshot_comparator import SnapshotComparison
from java_architecture_explorer.storage.snapshot_store import AnalysisSnapshot

REPORT_SCHEMA_VERSION = "1.0"
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_host_paths(text: str) -> str:
    """Mask current user's absolute home directory path in default portable exports."""
    home_str = str(Path.home())
    if not home_str or len(home_str) < 4:
        return text
    return text.replace(home_str, "<USER_HOME>").replace(home_str.replace("\\", "/"), "<USER_HOME>")


def neutralize_csv_cell(value: Any, redactor: SecretRedactor) -> str:
    """Redact secrets and protect CSV cells against spreadsheet formula injection."""
    text = sanitize_host_paths(redactor.redact_text(str(value if value is not None else "")))
    stripped_leading = text.lstrip(" ")
    if stripped_leading.startswith(_FORMULA_PREFIXES) or text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def _esc(value: Any, redactor: SecretRedactor) -> str:
    cleaned = sanitize_host_paths(redactor.redact_text(str(value if value is not None else "")))
    return html.escape(cleaned, quote=True)


def export_json_report(
    snapshot: AnalysisSnapshot,
    destination: Path,
    *,
    comparison: SnapshotComparison | None = None,
    redactor: SecretRedactor | None = None,
) -> Path:
    """Write a versioned, redacted portable JSON analysis report."""
    eff_redactor = redactor or SecretRedactor()
    payload: dict[str, Any] = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "snapshot": eff_redactor.redact_data(snapshot.to_dict()),
        "comparison": (
            eff_redactor.redact_data(comparison.to_dict()) if comparison is not None else None
        ),
    }
    raw_json = sanitize_host_paths(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(raw_json + "\n", encoding="utf-8")
    return destination


def export_csv_dependencies(
    snapshot: AnalysisSnapshot,
    destination: Path,
    *,
    redactor: SecretRedactor | None = None,
) -> Path:
    """Write a Unicode UTF-8-SIG dependency inventory CSV hardened against formula injection."""
    eff_redactor = redactor or SecretRedactor()
    destination.parent.mkdir(parents=True, exist_ok=True)

    headers = ["module", "coordinate", "version", "scope", "source", "status"]
    deps = snapshot.normalized_results.get("dependencies", [])

    with destination.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for dep in deps:
            if not isinstance(dep, dict):
                continue
            writer.writerow(
                [
                    neutralize_csv_cell(dep.get("module", ""), eff_redactor),
                    neutralize_csv_cell(dep.get("ga", ""), eff_redactor),
                    neutralize_csv_cell(dep.get("version", ""), eff_redactor),
                    neutralize_csv_cell(dep.get("scope", ""), eff_redactor),
                    neutralize_csv_cell(dep.get("evidence_source", "declared"), eff_redactor),
                    neutralize_csv_cell(dep.get("status", "verified"), eff_redactor),
                ]
            )
    return destination


def export_html_report(
    snapshot: AnalysisSnapshot,
    destination: Path,
    *,
    comparison: SnapshotComparison | None = None,
    redactor: SecretRedactor | None = None,
) -> Path:
    """Write a self-contained offline HTML report with strict CSP and full HTML escaping."""
    eff_redactor = redactor or SecretRedactor()
    modules = snapshot.normalized_results.get("modules", [])
    deps = snapshot.normalized_results.get("dependencies", [])
    findings = snapshot.normalized_results.get("findings", [])
    limitations = snapshot.normalized_results.get("limitations", [])

    mod_rows = "\n".join(
        f"<tr><td>{_esc(m.get('module_id'), eff_redactor)}</td>"
        f"<td>{_esc(m.get('packaging'), eff_redactor)}</td>"
        f"<td>{_esc(m.get('relative_path'), eff_redactor)}</td></tr>"
        for m in modules
        if isinstance(m, dict)
    )
    dep_rows = "\n".join(
        f"<tr><td>{_esc(d.get('module', ''), eff_redactor)}</td>"
        f"<td>{_esc(d.get('ga', ''), eff_redactor)}</td>"
        f"<td>{_esc(d.get('version', ''), eff_redactor)}</td>"
        f"<td>{_esc(d.get('scope', ''), eff_redactor)}</td>"
        f"<td>{_esc(d.get('evidence_source', 'declared'), eff_redactor)}</td></tr>"
        for d in deps
        if isinstance(d, dict)
    )
    finding_rows = "\n".join(
        f"<tr><td>{_esc(f.get('severity', 'info'), eff_redactor)}</td>"
        f"<td>{_esc(f.get('title', ''), eff_redactor)}</td>"
        f"<td>{_esc(f.get('summary', ''), eff_redactor)}</td>"
        f"<td>{_esc(f.get('source', 'unknown'), eff_redactor)}</td></tr>"
        for f in findings
        if isinstance(f, dict)
    )
    cov_rows = "\n".join(
        f"<tr><td>{_esc(k, eff_redactor)}</td><td>{_esc(v, eff_redactor)}</td></tr>"
        for k, v in sorted(snapshot.coverage.items())
    )
    lim_items = "\n".join(f"<li>{_esc(item, eff_redactor)}</li>" for item in limitations)

    comparison_section = ""
    if comparison is not None:
        cov_diff_items = "".join(
            f"<li>{_esc(cd['area'], eff_redactor)}: {_esc(cd['baseline_status'], eff_redactor)} &rarr; "
            f"{_esc(cd['target_status'], eff_redactor)} ({_esc(cd['note'], eff_redactor)})</li>"
            for cd in comparison.coverage_differences
        )
        comparison_section = f"""
<section>
  <h2>Snapshot Comparison ({_esc(comparison.baseline_id, eff_redactor)} vs {_esc(comparison.target_id, eff_redactor)})</h2>
  <p>Has result changes: <strong>{_esc(comparison.has_result_changes, eff_redactor)}</strong></p>
  <p>Modules added: {_esc(', '.join(comparison.modules_added) or 'none', eff_redactor)} |
     Modules removed: {_esc(', '.join(comparison.modules_removed) or 'none', eff_redactor)}</p>
  <p>Libraries added: {_esc(len(comparison.libraries_added), eff_redactor)} |
     Libraries removed: {_esc(len(comparison.libraries_removed), eff_redactor)} |
     Libraries changed: {_esc(len(comparison.libraries_changed), eff_redactor)}</p>
  <h3>Coverage Differences</h3>
  <ul>{cov_diff_items or '<li>None</li>'}</ul>
</section>
"""

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';" />
<title>Java Architecture Explorer Report — {_esc(snapshot.project_name, eff_redactor)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 24px; color: #1e293b; background: #f8fafc; }}
  h1, h2 {{ color: #0f172a; }}
  table {{ border-collapse: collapse; width: 100%; margin: 12px 0 24px; background: #fff; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 8px; text-align: left; font-size: 13px; }}
  th {{ background: #e2e8f0; }}
  .meta {{ background: #fff; border: 1px solid #cbd5e1; padding: 12px; margin-bottom: 20px; }}
</style>
</head>
<body>
<h1>Java Architecture Explorer — Analysis Report</h1>
<div class="meta">
  <p><strong>Project:</strong> {_esc(snapshot.project_name, eff_redactor)} |
     <strong>Profile:</strong> {_esc(snapshot.profile_name, eff_redactor)} |
     <strong>Run State:</strong> {_esc(snapshot.run_state.value, eff_redactor)}</p>
  <p><strong>Snapshot ID:</strong> {_esc(snapshot.snapshot_id, eff_redactor)} |
     <strong>Result Fingerprint:</strong> <code>{_esc(snapshot.result_fingerprint, eff_redactor)}</code></p>
  <p><strong>Toolchain Versions:</strong> {_esc(json.dumps(snapshot.tool_versions, sort_keys=True), eff_redactor)}</p>
</div>
<section>
  <h2>Coverage and Limitations</h2>
  <table><thead><tr><th>Area</th><th>Status</th></tr></thead><tbody>{cov_rows}</tbody></table>
  <ul>{lim_items or '<li>None recorded.</li>'}</ul>
</section>
<section>
  <h2>Modules ({len(modules)})</h2>
  <table><thead><tr><th>Module</th><th>Packaging</th><th>Relative Path</th></tr></thead><tbody>{mod_rows}</tbody></table>
</section>
<section>
  <h2>Dependencies ({len(deps)})</h2>
  <table><thead><tr><th>Module</th><th>Coordinate</th><th>Version</th><th>Scope</th><th>Source</th></tr></thead><tbody>{dep_rows}</tbody></table>
</section>
<section>
  <h2>Findings ({len(findings)})</h2>
  <table><thead><tr><th>Severity</th><th>Title</th><th>Summary</th><th>Source</th></tr></thead><tbody>{finding_rows}</tbody></table>
</section>
{comparison_section}
</body>
</html>
"""
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(doc, encoding="utf-8")
    return destination
