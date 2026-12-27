"""Coverage-aware two-snapshot comparison engine and changed-node graph generator (T28)."""

from __future__ import annotations

import dataclasses
from typing import Any

from java_architecture_explorer.storage.snapshot_store import AnalysisSnapshot

_UNANALYZED_STATES = {"not_run", "not_supported", "unknown", "failed", ""}


@dataclasses.dataclass(frozen=True)
class SnapshotComparison:
    """Side-by-side comparison between baseline and target snapshots with explicit coverage diffs."""

    baseline_id: str
    target_id: str
    has_result_changes: bool
    metadata_changes: dict[str, dict[str, Any]]
    coverage_differences: tuple[dict[str, str], ...]
    modules_added: tuple[str, ...]
    modules_removed: tuple[str, ...]
    libraries_added: tuple[dict[str, Any], ...]
    libraries_removed: tuple[dict[str, Any], ...]
    libraries_changed: tuple[dict[str, Any], ...]
    artifacts_added: tuple[str, ...]
    artifacts_removed: tuple[str, ...]
    artifacts_changed: tuple[dict[str, str], ...]
    findings_added: tuple[str, ...]
    findings_removed: tuple[str, ...]
    changed_graph_elements: dict[str, list[dict[str, Any]]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_id": self.baseline_id,
            "target_id": self.target_id,
            "has_result_changes": self.has_result_changes,
            "metadata_changes": dict(self.metadata_changes),
            "coverage_differences": list(self.coverage_differences),
            "modules_added": list(self.modules_added),
            "modules_removed": list(self.modules_removed),
            "libraries_added": list(self.libraries_added),
            "libraries_removed": list(self.libraries_removed),
            "libraries_changed": list(self.libraries_changed),
            "artifacts_added": list(self.artifacts_added),
            "artifacts_removed": list(self.artifacts_removed),
            "artifacts_changed": list(self.artifacts_changed),
            "findings_added": list(self.findings_added),
            "findings_removed": list(self.findings_removed),
            "changed_graph_elements": dict(self.changed_graph_elements),
        }


def _is_analyzed(coverage: dict[str, str], key: str) -> bool:
    return coverage.get(key, "").lower() not in _UNANALYZED_STATES


def compare_snapshots(baseline: AnalysisSnapshot, target: AnalysisSnapshot) -> SnapshotComparison:
    """Compare two snapshots without treating missing coverage as false removals or fixes."""
    meta_changes: dict[str, dict[str, Any]] = {}
    for field_name, b_val, t_val in (
        ("project_name", baseline.project_name, target.project_name),
        ("profile_name", baseline.profile_name, target.profile_name),
        ("source_fingerprint", baseline.source_fingerprint, target.source_fingerprint),
        ("run_state", baseline.run_state.value, target.run_state.value),
        ("tool_versions", baseline.tool_versions, target.tool_versions),
    ):
        if b_val != t_val:
            meta_changes[field_name] = {"baseline": b_val, "target": t_val}

    # Explicit coverage differences
    all_cov_keys = sorted(set(baseline.coverage.keys()) | set(target.coverage.keys()))
    cov_diffs: list[dict[str, str]] = []
    for k in all_cov_keys:
        bv = baseline.coverage.get(k, "not_run")
        tv = target.coverage.get(k, "not_run")
        if bv != tv:
            cov_diffs.append(
                {
                    "area": k,
                    "baseline_status": bv,
                    "target_status": tv,
                    "note": (
                        f"Coverage differs for '{k}' ({bv} vs {tv}); "
                        "items absent in an unanalyzed run are NOT reported as removals or fixes."
                    ),
                }
            )

    b_res = baseline.normalized_results
    t_res = target.normalized_results

    # 1. Modules
    b_mods = {m["module_id"] for m in b_res.get("modules", []) if isinstance(m, dict) and "module_id" in m}
    t_mods = {m["module_id"] for m in t_res.get("modules", []) if isinstance(m, dict) and "module_id" in m}
    mods_added = tuple(sorted(t_mods - b_mods))
    mods_removed = tuple(sorted(b_mods - t_mods))

    # 2. Libraries (keyed by ga)
    def _index_libs(res: dict[str, Any]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for dep in res.get("dependencies", []):
            if isinstance(dep, dict) and dep.get("ga"):
                out[dep["ga"]] = {
                    "ga": dep["ga"],
                    "version": dep.get("version"),
                    "scope": dep.get("scope"),
                }
        return out

    b_libs = _index_libs(b_res)
    t_libs = _index_libs(t_res)
    libs_added = tuple(t_libs[k] for k in sorted(t_libs.keys() - b_libs.keys()))
    libs_removed = tuple(b_libs[k] for k in sorted(b_libs.keys() - t_libs.keys()))
    libs_changed: list[dict[str, Any]] = []
    for k in sorted(b_libs.keys() & t_libs.keys()):
        if b_libs[k]["version"] != t_libs[k]["version"] or b_libs[k]["scope"] != t_libs[k]["scope"]:
            libs_changed.append(
                {
                    "ga": k,
                    "baseline_version": b_libs[k]["version"],
                    "target_version": t_libs[k]["version"],
                    "baseline_scope": b_libs[k]["scope"],
                    "target_scope": t_libs[k]["scope"],
                }
            )

    # 3. Artifacts (ONLY diff when BOTH snapshots analyzed artifacts!)
    arts_added: tuple[str, ...] = ()
    arts_removed: tuple[str, ...] = ()
    arts_changed: list[dict[str, str]] = []
    if _is_analyzed(baseline.coverage, "artifacts") and _is_analyzed(target.coverage, "artifacts"):
        b_arts = {a["display_location"]: a.get("sha256", "") for a in b_res.get("artifacts", []) if isinstance(a, dict)}
        t_arts = {a["display_location"]: a.get("sha256", "") for a in t_res.get("artifacts", []) if isinstance(a, dict)}
        arts_added = tuple(sorted(t_arts.keys() - b_arts.keys()))
        arts_removed = tuple(sorted(b_arts.keys() - t_arts.keys()))
        for loc in sorted(b_arts.keys() & t_arts.keys()):
            if b_arts[loc] != t_arts[loc]:
                arts_changed.append(
                    {"artifact": loc, "baseline_sha256": b_arts[loc], "target_sha256": t_arts[loc]}
                )

    # 4. Findings (ONLY diff findings belonging to areas analyzed in BOTH snapshots!)
    def _comparable_findings(snap: AnalysisSnapshot) -> set[str]:
        out: set[str] = set()
        for f in snap.normalized_results.get("findings", []):
            if not isinstance(f, dict):
                continue
            area = f.get("coverage_area", "static_pom")
            if _is_analyzed(baseline.coverage, area) and _is_analyzed(target.coverage, area):
                fid = f.get("observation_id") or f.get("title") or ""
                if fid:
                    out.add(str(fid))
        return out

    b_findings = _comparable_findings(baseline)
    t_findings = _comparable_findings(target)
    findings_added = tuple(sorted(t_findings - b_findings))
    findings_removed = tuple(sorted(b_findings - t_findings))

    # Build changed-node graph elements for Cytoscape comparison rendering
    graph_nodes: list[dict[str, Any]] = []
    for mod in mods_added:
        graph_nodes.append({"data": {"id": mod, "label": f"+ {mod}", "node_type": "module", "diff": "added"}})
    for mod in mods_removed:
        graph_nodes.append({"data": {"id": mod, "label": f"- {mod}", "node_type": "module", "diff": "removed"}})
    for lib in libs_added:
        graph_nodes.append({"data": {"id": lib["ga"], "label": f"+ {lib['ga']}", "node_type": "library", "diff": "added"}})
    for lib in libs_removed:
        graph_nodes.append({"data": {"id": lib["ga"], "label": f"- {lib['ga']}", "node_type": "library", "diff": "removed"}})
    for lib in libs_changed:
        graph_nodes.append({"data": {"id": lib["ga"], "label": f"~ {lib['ga']}", "node_type": "library", "diff": "changed"}})

    has_changes = bool(
        mods_added
        or mods_removed
        or libs_added
        or libs_removed
        or libs_changed
        or arts_added
        or arts_removed
        or arts_changed
        or findings_added
        or findings_removed
    )

    return SnapshotComparison(
        baseline_id=baseline.snapshot_id,
        target_id=target.snapshot_id,
        has_result_changes=has_changes,
        metadata_changes=meta_changes,
        coverage_differences=tuple(cov_diffs),
        modules_added=mods_added,
        modules_removed=mods_removed,
        libraries_added=libs_added,
        libraries_removed=libs_removed,
        libraries_changed=tuple(libs_changed),
        artifacts_added=arts_added,
        artifacts_removed=arts_removed,
        artifacts_changed=tuple(arts_changed),
        findings_added=findings_added,
        findings_removed=findings_removed,
        changed_graph_elements={"nodes": graph_nodes, "edges": []},
    )
