"""Deterministic, Qt-independent view-models for the simplified progressive-disclosure UI."""

from __future__ import annotations

import dataclasses
import re
from collections import defaultdict
from pathlib import PurePosixPath
from typing import Any

from java_architecture_explorer.analyzers.archive_inspector import (
    ArchiveInventory,
    JAVA_MAJOR_VERSION_MAP,
)
from java_architecture_explorer.analyzers.build_config import ModuleBuildInventory
from java_architecture_explorer.analyzers.bytecode_inspector import (
    BytecodeSummary,
    DuplicateClassFinding,
)
from java_architecture_explorer.analyzers.integration_scanner import IntegrationFinding
from java_architecture_explorer.analyzers.java_source_scanner import JavaSourceAnalysis
from java_architecture_explorer.analyzers.pom_parser import DeclaredDependency, ParsedPom
from java_architecture_explorer.analyzers.project_discovery import ProjectStructure
from java_architecture_explorer.analyzers.runtime_importer import RuntimeEvidenceReport
from java_architecture_explorer.analyzers.weblogic_inspector import WebLogicInspectionResult
from java_architecture_explorer.setup.config_store import ToolchainProfile
from java_architecture_explorer.setup.toolchains import ToolchainCompatibilityResult
from java_architecture_explorer.storage.snapshot_comparator import SnapshotComparison
from java_architecture_explorer.storage.snapshot_store import AnalysisSnapshot

# ---------------------------------------------------------------------------
# Plain-language translation helpers (Requirement 8)
# ---------------------------------------------------------------------------

HUMAN_LABELS: dict[str, str] = {
    "archive_observed": "Found in built archive",
    "statically_inferred": "Inferred from project files",
    "declared": "Declared in Maven POM",
    "maven_resolved": "Verified by Maven",
    "runtime_observed": "Observed in runtime logs",
    "verified": "Verified",
    "not_run": "Not run yet",
    "not_supported": "Not supported on this Java version",
    "unknown": "Not determined",
    "partial": "Partially analyzed",
    "complete": "Complete",
    "cancelled": "Cancelled",
    "failed": "Failed",
    "dependency_only": "Library declared (usage not confirmed in source)",
    "source_observed": "Used in Java source code",
    "config_observed": "Configured in deployment descriptors",
    "source_and_config": "Used in Java source and configuration",
    "pom_properties": "Maven metadata",
    "manifest": "JAR manifest",
    "reactor": "Project module",
    "unrelated": "Standalone POM",
    "direct": "Declared directly",
    "inherited": "Inherited from parent POM",
    "managed": "Managed by parent/BOM",
    "unresolved": "Version not resolved statically",
    "ready_full": "Ready (Java & Maven available)",
    "ready_static_only": "Static analysis ready (Java/Maven optional)",
    "blocked": "Setup required",
}

TECHNICAL_TOOLTIPS: dict[str, str] = {
    "archive_observed": "Technical evidence source: archive_observed",
    "statically_inferred": "Technical evidence source: statically_inferred",
    "declared": "Technical evidence source: declared (static POM analysis, not exhaustive transitive closure)",
    "maven_resolved": "Technical evidence source: maven_resolved",
    "runtime_observed": "Technical evidence source: runtime_observed",
    "graph_static": "Static declared dependency tree rendered offline (not exhaustive transitive closure).",
    "graph_resolved": "Maven-resolved dependency tree rendered offline.",
}


def humanize_label(raw: str | None, *, default: str = "Not available") -> str:
    """Translate internal snake_case or technical status tokens into readable UI wording."""
    if raw is None:
        return default
    key = str(raw).strip()
    if not key:
        return default
    lowered = key.lower()
    if lowered in HUMAN_LABELS:
        return HUMAN_LABELS[lowered]
    if lowered.startswith("conditional ("):
        return "Optional profile module " + key[len("conditional ") :]
    return key.replace("_", " ").capitalize() if "_" in key and " " not in key else key


def technical_tooltip(raw: str | None) -> str:
    """Return technical provenance wording suitable for tooltips or evidence panels."""
    if not raw:
        return ""
    key = str(raw).strip().lower()
    if key in TECHNICAL_TOOLTIPS:
        return TECHNICAL_TOOLTIPS[key]
    return f"Technical value: {raw}"


# ---------------------------------------------------------------------------
# Overview Summary Card View-Model (Requirement 3)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class OverviewSummaryViewModel:
    """Clear executive summary shown immediately after project analysis."""

    project_name: str
    project_path: str
    module_count: int
    dependency_count: int
    artifact_count: int
    top_level_artifact_count: int
    java_file_count: int
    duplicate_class_count: int
    java_profile_used: str
    compiler_source_target: str
    compiler_source: str | None
    compiler_target: str | None
    compiler_release: str | None
    overall_status: str  # "Ready" | "Attention Required" | "Incomplete"
    status_reason: str
    bytecode_versions_summary: str
    observed_bytecode_majors: tuple[int, ...]
    integrations_summary: tuple[str, ...]
    cancelled: bool = False


def _extract_compiler_summary(
    build_inv: dict[str, ModuleBuildInventory],
) -> tuple[str, str | None, str | None, str | None]:
    chosen = next(
        (
            inv.declared_compiler
            for inv in build_inv.values()
            if inv.declared_compiler.source
            or inv.declared_compiler.target
            or inv.declared_compiler.release
        ),
        None,
    )
    if chosen is None:
        return "Not specified in POM", None, None, None
    parts: list[str] = []
    if chosen.source:
        parts.append(f"source={chosen.source}")
    if chosen.target:
        parts.append(f"target={chosen.target}")
    if chosen.release:
        parts.append(f"release={chosen.release}")
    return ", ".join(parts) if parts else "Not specified in POM", chosen.source, chosen.target, chosen.release


def _parse_java_major(value: str | None) -> int | None:
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.startswith("1."):
        cleaned = cleaned[2:]
    match = re.match(r"^(\d+)", cleaned)
    return int(match.group(1)) if match else None


def build_overview_summary(
    *,
    project_name: str,
    project_path: str,
    structure: ProjectStructure,
    parsed_poms: dict[str, ParsedPom],
    build_inv: dict[str, ModuleBuildInventory],
    inventories: list[ArchiveInventory],
    bytecode: BytecodeSummary,
    source_analysis: JavaSourceAnalysis,
    integrations: tuple[IntegrationFinding, ...],
    weblogic: WebLogicInspectionResult,
    java_profile_used: str,
    profile_target_major: int | None = None,
    cancelled: bool = False,
) -> OverviewSummaryViewModel:
    """Compute the clear post-analysis Overview summary card and overall status."""
    modules = structure.reactor_modules if structure.reactor_modules else structure.all_modules()
    module_count = len(modules)
    dependency_count = sum(len(p.dependencies) for p in parsed_poms.values())
    top_level_artifact_count = len(inventories)
    total_artifact_count = sum(len(top.all_nested_archives()) for top in inventories)
    java_file_count = source_analysis.files_scanned
    duplicate_class_count = len(bytecode.duplicate_classes)

    comp_label, comp_src, comp_tgt, comp_rel = _extract_compiler_summary(build_inv)

    majors = tuple(sorted(bytecode.major_version_counts.keys()))
    if majors:
        bc_labels = [JAVA_MAJOR_VERSION_MAP.get(m, f"v{m}") for m in majors]
        unique_bc = list(dict.fromkeys(bc_labels))
        if len(unique_bc) == 1:
            bytecode_summary = unique_bc[0]
        else:
            bytecode_summary = f"{unique_bc[0]} to {unique_bc[-1]} ({len(majors)} versions)"
    else:
        bytecode_summary = "No built classes inspected"

    # Determine overall status: Ready, Attention Required, or Incomplete
    attention_reasons: list[str] = []
    if cancelled:
        overall_status = "Incomplete"
        status_reason = "Analysis was stopped early. Partial results are shown below."
    elif module_count == 0:
        overall_status = "Incomplete"
        status_reason = "No Maven modules (pom.xml) were found in this folder."
    else:
        diff_hash_dups = sum(1 for d in bytecode.duplicate_classes if not d.identical_hashes)
        if diff_hash_dups > 0:
            attention_reasons.append(
                f"{diff_hash_dups:,} duplicate class(es) have differing bytecode across libraries"
            )
        elif duplicate_class_count > 0:
            attention_reasons.append(f"{duplicate_class_count:,} duplicate classes found across packaged libraries")

        effective_target_major = _parse_java_major(comp_rel or comp_tgt or comp_src)
        if effective_target_major is not None and effective_target_major < 21:
            if profile_target_major == 21 or "21" in java_profile_used:
                attention_reasons.append(
                    f"Project still targets Java {effective_target_major} while inspecting with Java 21"
                )
            elif effective_target_major <= 8:
                attention_reasons.append(f"Project targets Java {effective_target_major}")

        if weblogic.is_weblogic_project:
            attention_reasons.append("WebLogic deployment descriptors detected")

        unresolved_deps = sum(
            1
            for pom in parsed_poms.values()
            for dep in pom.dependencies
            if dep.version_source == "unresolved"
        )
        if unresolved_deps > 0:
            attention_reasons.append(f"{unresolved_deps} dependency version(s) need Maven resolution")

        if attention_reasons:
            overall_status = "Attention Required"
            status_reason = "; ".join(attention_reasons[:2]) + "."
        elif top_level_artifact_count == 0 and java_file_count > 0:
            overall_status = "Incomplete"
            status_reason = (
                "Source and POM files analyzed, but no built JAR/WAR/EAR archives were found for bytecode inspection."
            )
        else:
            overall_status = "Ready"
            status_reason = "Project structure, dependencies, and artifacts analyzed with no blocking issues."

    integ_labels = tuple(f"{f.technology}" for f in integrations)
    return OverviewSummaryViewModel(
        project_name=project_name,
        project_path=project_path,
        module_count=module_count,
        dependency_count=dependency_count,
        artifact_count=total_artifact_count,
        top_level_artifact_count=top_level_artifact_count,
        java_file_count=java_file_count,
        duplicate_class_count=duplicate_class_count,
        java_profile_used=java_profile_used,
        compiler_source_target=comp_label,
        compiler_source=comp_src,
        compiler_target=comp_tgt,
        compiler_release=comp_rel,
        overall_status=overall_status,
        status_reason=status_reason,
        bytecode_versions_summary=bytecode_summary,
        observed_bytecode_majors=majors,
        integrations_summary=integ_labels,
        cancelled=cancelled,
    )


# ---------------------------------------------------------------------------
# Simplified Graph View-Model (Requirement 4)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class GraphViewModel:
    """Filtered Cytoscape.js graph payload and readable caption."""

    mode: str  # "modules_only" | "module_expanded" | "all_libraries"
    elements: dict[str, list[dict[str, Any]]]
    module_count: int
    visible_library_count: int
    total_library_count: int
    edge_count: int
    expanded_modules: tuple[str, ...]
    caption: str
    technical_note: str


def readable_node_label(node_data: dict[str, Any]) -> str:
    """Build a concise, human-friendly node label for graph display."""
    node_type = node_data.get("node_type")
    art = str(node_data.get("artifact_id") or "").strip()
    ver = str(node_data.get("version") or "").strip()
    raw_id = str(node_data.get("id") or node_data.get("label") or "").strip()

    if node_type == "module":
        if art:
            return art
        if ":" in raw_id:
            return raw_id.split(":", 1)[1]
        return raw_id

    # Library node
    if art:
        return f"{art} {ver}".strip() if ver else art
    if ":" in raw_id:
        parts = raw_id.split(":")
        return f"{parts[1]} {ver}".strip() if len(parts) >= 2 else raw_id
    return raw_id


def build_simplified_graph_view(
    full_elements: dict[str, list[dict[str, Any]]],
    *,
    mode: str = "modules_only",
    expanded_modules: set[str] | frozenset[str] | tuple[str, ...] = (),
    is_static_only: bool = True,
) -> GraphViewModel:
    """Filter full Cytoscape elements so default view shows only Maven modules and module edges."""
    all_nodes = full_elements.get("nodes", [])
    all_edges = full_elements.get("edges", [])

    module_nodes: list[dict[str, Any]] = []
    library_nodes_by_id: dict[str, dict[str, Any]] = {}
    module_ids: set[str] = set()

    for node in all_nodes:
        data = dict(node.get("data", {}))
        data["short_label"] = readable_node_label(data)
        # Keep readable source label alongside technical provenance
        if data.get("evidence_source"):
            data["readable_source"] = humanize_label(str(data["evidence_source"]))
        wrapped = {"data": data}
        if data.get("node_type") == "module":
            module_nodes.append(wrapped)
            module_ids.add(str(data.get("id", "")))
        else:
            library_nodes_by_id[str(data.get("id", ""))] = wrapped

    expanded_set = {m for m in expanded_modules if m in module_ids}
    effective_mode = mode
    if effective_mode == "module_expanded" and not expanded_set:
        effective_mode = "modules_only"

    visible_nodes: list[dict[str, Any]] = list(module_nodes)
    visible_node_ids: set[str] = set(module_ids)
    visible_edges: list[dict[str, Any]] = []

    if effective_mode == "all_libraries":
        visible_nodes.extend(library_nodes_by_id.values())
        visible_node_ids.update(library_nodes_by_id.keys())
        for edge in all_edges:
            edata = dict(edge.get("data", {}))
            if edata.get("source") in visible_node_ids and edata.get("target") in visible_node_ids:
                visible_edges.append({"data": edata})
    elif effective_mode == "module_expanded":
        for edge in all_edges:
            edata = dict(edge.get("data", {}))
            src = str(edata.get("source", ""))
            dst = str(edata.get("target", ""))
            if src in module_ids and dst in module_ids:
                visible_edges.append({"data": edata})
            elif src in expanded_set and dst in library_nodes_by_id:
                if dst not in visible_node_ids:
                    visible_node_ids.add(dst)
                    visible_nodes.append(library_nodes_by_id[dst])
                visible_edges.append({"data": edata})
    else:
        # Default: strictly Maven modules and module-to-module relationships only!
        for edge in all_edges:
            edata = dict(edge.get("data", {}))
            if edata.get("source") in module_ids and edata.get("target") in module_ids:
                visible_edges.append({"data": edata})

    vis_lib_count = len(visible_nodes) - len(module_nodes)
    total_lib_count = len(library_nodes_by_id)
    mod_count = len(module_nodes)
    edge_count = len(visible_edges)

    if mod_count == 0 and total_lib_count == 0:
        caption = "No project modules loaded yet. Analyze a project to view its architecture."
    elif effective_mode == "modules_only":
        caption = (
            f"Showing {mod_count} Maven module(s) and {edge_count} module relationship(s). "
            f"Select a module and click Expand dependencies to inspect its libraries."
        )
    elif effective_mode == "module_expanded":
        exp_names = ", ".join(
            readable_node_label(
                next((n["data"] for n in module_nodes if n["data"].get("id") == mid), {"id": mid})
            )
            for mid in sorted(expanded_set)
        )
        caption = (
            f"Showing {mod_count} module(s) plus {vis_lib_count} direct librar{'y' if vis_lib_count == 1 else 'ies'} "
            f"for {exp_names}."
        )
    else:
        caption = f"Showing all {mod_count} module(s) and {vis_lib_count} declared librar{'y' if vis_lib_count == 1 else 'ies'}."

    tech_note = TECHNICAL_TOOLTIPS["graph_static"] if is_static_only else TECHNICAL_TOOLTIPS["graph_resolved"]

    return GraphViewModel(
        mode=effective_mode,
        elements={"nodes": visible_nodes, "edges": visible_edges},
        module_count=mod_count,
        visible_library_count=vis_lib_count,
        total_library_count=total_lib_count,
        edge_count=edge_count,
        expanded_modules=tuple(sorted(expanded_set)),
        caption=caption,
        technical_note=tech_note,
    )


# ---------------------------------------------------------------------------
# Grouped Duplicate Classes View-Model (Requirement 5)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class DuplicateLibraryGroup:
    """One grouped row summarizing duplicate classes for a library or library pair."""

    severity: str  # "Critical" | "Important" | "Informational"
    library_label: str
    libraries: tuple[str, ...]
    duplicate_class_count: int
    differing_hash_count: int
    explanation: str
    sample_classes: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class GroupedDuplicateSummary:
    """High-level duplicate classes summary grouped by severity and library."""

    total_duplicate_classes: int
    affected_library_count: int
    summary_text: str
    counts_by_severity: dict[str, int]
    groups: tuple[DuplicateLibraryGroup, ...]
    has_artifacts: bool


def _extract_library_name(
    archive_location: str,
    coord_lookup: dict[str, str],
    filename_coord_lookup: dict[str, str] | None = None,
) -> str:
    """Extract a clean, readable library name from an archive location or verified coordinate."""
    inner = archive_location.split("!/")[-1]
    fname = PurePosixPath(inner.replace("\\", "/")).name

    coord = coord_lookup.get(archive_location)
    if coord is None and filename_coord_lookup is not None:
        coord = filename_coord_lookup.get(fname)
    if coord:
        parts = coord.split(":")
        return f"{parts[0]}:{parts[1]}" if len(parts) >= 2 else coord

    # Fallback to the innermost JAR/archive filename without version suffix noise
    if fname.lower().endswith((".jar", ".war", ".ear")):
        stem = fname[:-4]
    else:
        stem = fname
    # Strip trailing -1.2.3(.Final|-SNAPSHOT) version for grouping same library across archives
    base = re.sub(r"-\d+(?:\.\d+)*(?:[.-][A-Za-z0-9_]+)*$", "", stem)
    return base or fname


def build_grouped_duplicate_summary(
    inventories: list[ArchiveInventory] | tuple[ArchiveInventory, ...],
    bytecode: BytecodeSummary,
) -> GroupedDuplicateSummary:
    """Group thousands of duplicate-class findings by severity (Critical/Important/Informational) and library."""
    has_artifacts = len(inventories) > 0
    if not bytecode.duplicate_classes:
        summary = (
            "No duplicate classes found across inspected artifacts."
            if has_artifacts
            else "No built JAR/WAR/EAR artifacts found to inspect for duplicate classes."
        )
        return GroupedDuplicateSummary(
            total_duplicate_classes=0,
            affected_library_count=0,
            summary_text=summary,
            counts_by_severity={"Critical": 0, "Important": 0, "Informational": 0},
            groups=(),
            has_artifacts=has_artifacts,
        )

    # Build lookup from archive display_location (and unambiguous JAR basename) -> verified Maven coordinate
    coord_lookup: dict[str, str] = {}
    filename_coord_lookup: dict[str, str] = {}
    for top in inventories:
        for arch in top.all_nested_archives():
            if arch.maven_coordinates:
                coord = arch.maven_coordinates[0]
                coord_lookup[arch.display_location] = coord
                inner = arch.display_location.split("!/")[-1]
                fname = PurePosixPath(inner.replace("\\", "/")).name
                if fname and fname not in filename_coord_lookup:
                    filename_coord_lookup[fname] = coord

    # Classify each duplicate class into Critical / Important / Informational and group by library set
    bucket_classes: dict[tuple[str, tuple[str, ...]], list[DuplicateClassFinding]] = defaultdict(list)
    all_affected_libraries: set[str] = set()
    counts_by_sev = {"Critical": 0, "Important": 0, "Informational": 0}

    for dup in bytecode.duplicate_classes:
        libs = tuple(
            sorted(
                {
                    _extract_library_name(
                        str(occ.get("archive_location", "")),
                        coord_lookup,
                        filename_coord_lookup,
                    )
                    for occ in dup.occurrences
                    if occ.get("archive_location")
                }
            )
        )
        if not libs:
            libs = ("Unknown archive",)
        all_affected_libraries.update(libs)

        if not dup.identical_hashes:
            severity = "Critical"
        elif len(libs) > 1:
            severity = "Important"
        else:
            severity = "Informational"

        counts_by_sev[severity] += 1
        bucket_classes[(severity, libs)].append(dup)

    severity_rank = {"Critical": 0, "Important": 1, "Informational": 2}
    groups: list[DuplicateLibraryGroup] = []
    for (severity, libs), findings in sorted(
        bucket_classes.items(),
        key=lambda kv: (severity_rank[kv[0][0]], -len(kv[1]), kv[0][1]),
    ):
        diff_count = sum(1 for f in findings if not f.identical_hashes)
        lib_label = " / ".join(libs) if len(libs) <= 3 else f"{libs[0]} + {len(libs) - 1} libraries"
        if severity == "Critical":
            explanation = (
                f"{len(findings):,} class(es) differ in compiled bytecode across {len(libs)} archive(s). "
                "Runtime behavior depends on classloader order."
            )
        elif severity == "Important":
            explanation = (
                f"{len(findings):,} identical class(es) appear in multiple distinct libraries "
                "(overlapping dependencies)."
            )
        else:
            explanation = (
                f"{len(findings):,} identical class(es) of the same library are packaged in multiple archives."
            )
        groups.append(
            DuplicateLibraryGroup(
                severity=severity,
                library_label=lib_label,
                libraries=libs,
                duplicate_class_count=len(findings),
                differing_hash_count=diff_count,
                explanation=explanation,
                sample_classes=tuple(f.fqcn for f in findings[:5]),
            )
        )

    total_dups = len(bytecode.duplicate_classes)
    lib_count = len(all_affected_libraries)
    summary_text = (
        f"{total_dups:,} duplicate class{'es' if total_dups != 1 else ''} found across "
        f"{lib_count:,} librar{'ies' if lib_count != 1 else 'y'}."
    )

    return GroupedDuplicateSummary(
        total_duplicate_classes=total_dups,
        affected_library_count=lib_count,
        summary_text=summary_text,
        counts_by_severity=counts_by_sev,
        groups=tuple(groups),
        has_artifacts=has_artifacts,
    )


# ---------------------------------------------------------------------------
# Compatibility & WebLogic Status Table View-Model (Requirement 7)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class MigrationStatusRow:
    """Single clean status row for the Java/WebLogic Migration table."""

    area: str
    status: str  # "Ready" | "Attention" | "Detected" | "Not detected" | "Not imported" | "Imported" | "Not configured" | "Not analyzed"
    explanation: str
    tooltip: str = ""


def _profile_row_for_major(
    major: int,
    profiles: dict[str, ToolchainProfile],
    validations: dict[str, ToolchainCompatibilityResult],
) -> MigrationStatusRow:
    area = f"Java {major} profile"
    matched_name: str | None = None
    for pname, prof in profiles.items():
        if prof.target_java_major == major or pname.strip().lower() == f"java {major}":
            matched_name = pname
            break

    if matched_name is None:
        return MigrationStatusRow(
            area=area,
            status="Not configured",
            explanation=f"No Java {major} profile configured yet. Open Advanced Settings to set one up.",
        )

    val = validations.get(matched_name)
    if val is None:
        return MigrationStatusRow(
            area=area,
            status="Attention",
            explanation=f"Profile '{matched_name}' has not been validated yet.",
        )
    if val.compatible and val.verified_for_execution:
        j_ver = val.java.raw_version if val.java else f"Java {major}"
        m_ver = val.maven.version if val.maven and val.maven.version else "Maven"
        return MigrationStatusRow(
            area=area,
            status="Ready",
            explanation="JDK and Maven validated",
            tooltip=f"Profile '{matched_name}': JDK {j_ver}, Maven {m_ver}",
        )
    notes = [*val.errors, *val.warnings]
    diag = notes[0] if notes else "JDK or Maven path needs verification."
    return MigrationStatusRow(
        area=area,
        status="Attention",
        explanation=diag,
        tooltip=f"Profile '{matched_name}': " + "; ".join(notes),
    )


def build_migration_status_rows(
    *,
    profiles: dict[str, ToolchainProfile],
    profile_validations: dict[str, ToolchainCompatibilityResult],
    build_inv: dict[str, ModuleBuildInventory],
    weblogic: WebLogicInspectionResult | None,
    runtime_report: RuntimeEvidenceReport | None,
    analyzed: bool,
) -> tuple[MigrationStatusRow, ...]:
    """Build the 5-row Compatibility & WebLogic status table."""
    rows: list[MigrationStatusRow] = [
        _profile_row_for_major(8, profiles, profile_validations),
        _profile_row_for_major(21, profiles, profile_validations),
    ]

    # Row 3: Compiler target
    if not analyzed:
        rows.append(
            MigrationStatusRow(
                area="Compiler target",
                status="Not analyzed",
                explanation="Run project analysis to inspect Maven compiler source and target.",
            )
        )
    else:
        comp_label, comp_src, comp_tgt, comp_rel = _extract_compiler_summary(build_inv)
        target_major = _parse_java_major(comp_rel or comp_tgt or comp_src)
        if target_major is None:
            rows.append(
                MigrationStatusRow(
                    area="Compiler target",
                    status="Attention",
                    explanation="No explicit Java source/target version found in project POMs.",
                    tooltip=comp_label,
                )
            )
        elif target_major < 21:
            rows.append(
                MigrationStatusRow(
                    area="Compiler target",
                    status="Attention",
                    explanation=f"Project still targets Java {target_major}",
                    tooltip=f"Declared Maven compiler configuration: {comp_label}",
                )
            )
        else:
            rows.append(
                MigrationStatusRow(
                    area="Compiler target",
                    status="Ready",
                    explanation=f"Project targets Java {target_major}",
                    tooltip=f"Declared Maven compiler configuration: {comp_label}",
                )
            )

    # Row 4: WebLogic descriptors
    if not analyzed or weblogic is None:
        rows.append(
            MigrationStatusRow(
                area="WebLogic descriptors",
                status="Not analyzed",
                explanation="Run project analysis to check for WebLogic deployment descriptors.",
            )
        )
    elif weblogic.is_weblogic_project:
        rows.append(
            MigrationStatusRow(
                area="WebLogic descriptors",
                status="Detected",
                explanation="Static descriptors found",
                tooltip="Descriptors: " + ", ".join(weblogic.descriptors_parsed),
            )
        )
    elif weblogic.descriptors_parsed:
        rows.append(
            MigrationStatusRow(
                area="WebLogic descriptors",
                status="Not detected",
                explanation="Standard web.xml found; no WebLogic-specific descriptors detected",
                tooltip="Descriptors: " + ", ".join(weblogic.descriptors_parsed),
            )
        )
    else:
        rows.append(
            MigrationStatusRow(
                area="WebLogic descriptors",
                status="Not detected",
                explanation="No WebLogic deployment descriptors found in this project",
            )
        )

    # Row 5: Runtime evidence
    if runtime_report is None:
        rows.append(
            MigrationStatusRow(
                area="Runtime evidence",
                status="Not imported",
                explanation="No runtime logs supplied",
            )
        )
    else:
        obs_cnt = len(runtime_report.runtime_errors)
        cls_cnt = len(runtime_report.observed_class_origins)
        rows.append(
            MigrationStatusRow(
                area="Runtime evidence",
                status="Imported",
                explanation=f"Imported runtime logs ({obs_cnt} observed error(s), {cls_cnt} classloading entries)",
                tooltip=f"Run label: {runtime_report.run_label}",
            )
        )

    return tuple(rows)


# ---------------------------------------------------------------------------
# Readable Detail Cards (Requirement 6: replace raw JSON in main UI)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class DetailCardSection:
    """Structured human-readable detail card with optional raw JSON for expert inspection."""

    title: str
    subtitle: str
    fields: tuple[tuple[str, str], ...]
    notes: tuple[str, ...] = ()
    raw_json_payload: dict[str, Any] = dataclasses.field(default_factory=dict)

    def to_html(self) -> str:
        """Render as a crisp, escaped HTML card for QTextBrowser/QLabel without raw JSON."""
        import html as html_lib

        rows_html = "".join(
            f"<tr><td style='padding:4px 10px 4px 0;color:#475569;font-weight:600;vertical-align:top;white-space:nowrap;'>"
            f"{html_lib.escape(k)}</td>"
            f"<td style='padding:4px 0;color:#0f172a;word-break:break-word;'>{html_lib.escape(v)}</td></tr>"
            for k, v in self.fields
        )
        notes_html = ""
        if self.notes:
            items = "".join(f"<li style='margin:2px 0;'>{html_lib.escape(n)}</li>" for n in self.notes)
            notes_html = (
                "<div style='margin-top:10px;padding-top:8px;border-top:1px solid #e2e8f0;'>"
                "<div style='font-weight:600;color:#334155;margin-bottom:4px;'>Notes</div>"
                f"<ul style='margin:0;padding-left:18px;color:#475569;'>{items}</ul></div>"
            )
        return (
            f"<div style='font-family:\"Segoe UI\",sans-serif;font-size:13px;color:#0f172a;'>"
            f"<div style='font-size:15px;font-weight:700;color:#0f172a;margin-bottom:2px;'>{html_lib.escape(self.title)}</div>"
            f"<div style='font-size:12px;color:#64748b;margin-bottom:10px;'>{html_lib.escape(self.subtitle)}</div>"
            f"<table style='border-collapse:collapse;width:100%;'>{rows_html}</table>"
            f"{notes_html}</div>"
        )


def build_module_detail_card(mod_data: dict[str, Any], pom: ParsedPom | None = None) -> DetailCardSection:
    """Create a readable detail card for a selected Maven module."""
    name = str(mod_data.get("artifact_id") or mod_data.get("module_id") or "Module")
    coord = str(mod_data.get("module_id") or name)
    packaging = str(mod_data.get("packaging") or (pom.packaging if pom else "jar"))
    role_raw = "reactor" if mod_data.get("is_reactor_module") else (
        f"conditional ({','.join(mod_data.get('conditional_profiles', []))})"
        if mod_data.get("conditional_profiles")
        else "unrelated"
    )
    fields: list[tuple[str, str]] = [
        ("Coordinate", coord),
        ("Packaging", packaging),
        ("Role", humanize_label(role_raw)),
        ("Location", str(mod_data.get("relative_path") or ".")),
    ]
    if pom is not None:
        fields.append(("Version", pom.version or "Inherited / unspecified"))
        fields.append(("Direct dependencies", str(len(pom.dependencies))))
        if pom.parent is not None:
            parent_coord = f"{pom.parent.group_id or ''}:{pom.parent.artifact_id or ''}"
            if pom.parent.version:
                parent_coord += f":{pom.parent.version}"
            fields.append(("Parent POM", parent_coord))
    notes: list[str] = []
    if pom and pom.errors:
        notes.extend(pom.errors[:5])
    if pom and pom.unresolved_items:
        notes.extend(pom.unresolved_items[:3])
    return DetailCardSection(
        title=name,
        subtitle="Maven Module Details",
        fields=tuple(fields),
        notes=tuple(notes),
        raw_json_payload=pom.to_dict() if pom is not None else dict(mod_data),
    )


def build_dependency_detail_card(
    dep_data: dict[str, Any],
    *,
    declaring_module: str | None = None,
    is_internal: bool = False,
) -> DetailCardSection:
    """Create a readable detail card for a selected Maven dependency."""
    ga = str(dep_data.get("ga") or f"{dep_data.get('group_id', '')}:{dep_data.get('artifact_id', '')}")
    ver = str(dep_data.get("effective_known_version") or dep_data.get("declared_version") or "Not resolved statically")
    scope = str(dep_data.get("scope") or "compile")
    ver_src = humanize_label(dep_data.get("version_source"))
    kind = "Internal project module" if is_internal else ("Optional external library" if dep_data.get("optional") else "External library")
    fields: list[tuple[str, str]] = [
        ("Library", ga),
        ("Version", ver),
        ("Scope", scope),
        ("Type", kind),
        ("Version source", ver_src),
    ]
    if declaring_module:
        fields.append(("Declared in", declaring_module))
    exclusions = dep_data.get("exclusions") or []
    if exclusions:
        fields.append(("Exclusions", ", ".join(str(x) for x in exclusions[:6])))
    notes: list[str] = []
    if dep_data.get("version_source") == "unresolved":
        notes.append("Run the optional Maven dependency check to resolve managed or property-based versions.")
    return DetailCardSection(
        title=str(dep_data.get("artifact_id") or ga),
        subtitle="Dependency Details",
        fields=tuple(fields),
        notes=tuple(notes),
        raw_json_payload=dict(dep_data),
    )


def build_snapshot_detail_card(snapshot: AnalysisSnapshot) -> DetailCardSection:
    """Create a readable summary card for a saved analysis snapshot."""
    res = snapshot.normalized_results
    mods = res.get("modules", [])
    deps = res.get("dependencies", [])
    arts = res.get("artifacts", [])
    findings = res.get("findings", [])
    cov_parts = [
        f"{area.replace('_', ' ').title()}: {humanize_label(val)}"
        for area, val in sorted(snapshot.coverage.items())
    ]
    fields: list[tuple[str, str]] = [
        ("Project", snapshot.project_name),
        ("Profile", snapshot.profile_name),
        ("Analysis status", humanize_label(snapshot.run_state.value)),
        ("Created", snapshot.created_utc[:19].replace("T", " ") + " UTC"),
        ("Modules", str(len(mods))),
        ("Dependencies", str(len(deps))),
        ("Artifacts", str(len(arts))),
        ("Findings", f"{len(findings):,}"),
        ("Coverage", " | ".join(cov_parts) if cov_parts else "None"),
    ]
    notes = tuple(str(x) for x in res.get("limitations", [])[:4])
    return DetailCardSection(
        title=snapshot.project_name,
        subtitle=f"Saved Snapshot ({snapshot.snapshot_id})",
        fields=tuple(fields),
        notes=notes,
        raw_json_payload=snapshot.to_dict(),
    )


def build_comparison_detail_card(comparison: SnapshotComparison) -> DetailCardSection:
    """Create a readable summary card for comparing two saved snapshots."""
    status_line = "Changes detected between snapshots" if comparison.has_result_changes else "No architecture changes detected"
    fields: list[tuple[str, str]] = [
        ("Baseline", comparison.baseline_id),
        ("Target", comparison.target_id),
        ("Summary", status_line),
        ("Modules added", ", ".join(comparison.modules_added) or "None"),
        ("Modules removed", ", ".join(comparison.modules_removed) or "None"),
        ("Dependencies added", str(len(comparison.libraries_added))),
        ("Dependencies removed", str(len(comparison.libraries_removed))),
        ("Version changes", str(len(comparison.libraries_changed))),
        ("Artifacts added / removed", f"{len(comparison.artifacts_added)} / {len(comparison.artifacts_removed)}"),
    ]
    notes: list[str] = []
    for ch in comparison.libraries_changed[:6]:
        notes.append(
            f"Version changed: {ch['ga']} ({ch.get('baseline_version', '?')} -> {ch.get('target_version', '?')})"
        )
    for cd in comparison.coverage_differences[:4]:
        notes.append(
            f"Coverage difference in {cd['area'].replace('_', ' ')}: "
            f"{humanize_label(cd['baseline'])} vs {humanize_label(cd['target'])}."
        )
    return DetailCardSection(
        title="Snapshot Comparison",
        subtitle=status_line,
        fields=tuple(fields),
        notes=tuple(notes),
        raw_json_payload=comparison.to_dict(),
    )
