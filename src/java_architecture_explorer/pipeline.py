"""End-to-end offline analysis pipeline orchestrator (Python standard library only)."""

from __future__ import annotations

import dataclasses
import datetime
import re
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from java_architecture_explorer import __version__
from java_architecture_explorer.analyzers.archive_inspector import (
    ArchiveInventory,
    JAVA_MAJOR_VERSION_MAP,
    compare_packaged_vs_declared,
    discover_project_artifacts,
    inspect_archive_file,
)
from java_architecture_explorer.analyzers.build_config import (
    ModuleBuildInventory,
    build_configuration_inventory,
)
from java_architecture_explorer.analyzers.bytecode_inspector import (
    BytecodeSummary,
    DuplicateClassFinding,
    analyze_bytecode_and_duplicates,
)
from java_architecture_explorer.analyzers.integration_scanner import (
    IntegrationFinding,
    discover_integration_technologies,
)
from java_architecture_explorer.analyzers.java_source_scanner import (
    JavaSourceAnalysis,
    scan_java_sources,
)
from java_architecture_explorer.analyzers.java_version_workflow import (
    JavaVersionInspectionReport,
    run_java_version_inspection,
)
from java_architecture_explorer.analyzers.maven_resolver import (
    MavenResolutionResult,
    run_maven_resolution,
)
from java_architecture_explorer.analyzers.pom_parser import ParsedPom, parse_pom_files
from java_architecture_explorer.analyzers.project_discovery import (
    ProjectStructure,
    discover_maven_project,
)
from java_architecture_explorer.analyzers.runtime_importer import (
    RuntimeEvidenceReport,
    import_runtime_evidence,
)
from java_architecture_explorer.analyzers.weblogic_inspector import (
    WebLogicInspectionResult,
    inspect_weblogic_descriptors,
)
from java_architecture_explorer.core.evidence import (
    ObservationStatus,
    RunState,
    compute_source_fingerprint,
)
from java_architecture_explorer.core.redaction import SecretRedactor
from java_architecture_explorer.core.subprocess_runner import ConsentGate
from java_architecture_explorer.graph.conflict_analyzer import (
    LibraryConflictReport,
    ResolvedDependencyAnalyzer,
)
from java_architecture_explorer.graph.dependency_graph import DeclaredDependencyGraph
from java_architecture_explorer.setup.config_store import ToolchainProfile
from java_architecture_explorer.setup.manager import ToolchainManager
from java_architecture_explorer.setup.paths import AppStoragePaths, resolve_app_storage_paths
from java_architecture_explorer.setup.profiles import ProfileExecutionContext
from java_architecture_explorer.setup.toolchains import (
    build_isolated_toolchain_env,
    validate_java_installation,
    validate_maven_installation,
    validate_toolchain_combination,
)
from java_architecture_explorer.storage.snapshot_store import (
    AnalysisSnapshot,
    create_snapshot,
)


@dataclasses.dataclass(frozen=True)
class DuplicateLibraryGroup:
    """Grouped duplicate-class finding aggregated by severity and library."""

    severity: str  # "Critical" | "Important" | "Informational"
    library_label: str
    libraries: tuple[str, ...]
    duplicate_class_count: int
    differing_hash_count: int
    explanation: str
    sample_classes: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class GroupedDuplicateSummary:
    """Summary of duplicate classes grouped by severity and library."""

    total_duplicate_classes: int
    affected_library_count: int
    summary_text: str
    counts_by_severity: dict[str, int]
    groups: tuple[DuplicateLibraryGroup, ...]
    has_artifacts: bool


@dataclasses.dataclass(frozen=True)
class AnalysisSummary:
    """High-level project summary metrics and status."""

    project_name: str
    project_root: str
    profile_label: str
    generated_utc: str
    analyzer_version: str
    module_count: int
    dependency_count: int
    top_level_artifact_count: int
    total_artifact_count: int
    java_file_count: int
    duplicate_class_count: int
    compiler_source_target: str
    compiler_source: str | None
    compiler_target: str | None
    compiler_release: str | None
    bytecode_summary_text: str
    overall_status: str  # "Ready" | "Attention Required" | "Incomplete"
    status_reason: str
    run_state: RunState


@dataclasses.dataclass(frozen=True)
class AnalysisResult:
    """Complete normalized result bundle produced by the CLI analyzer."""

    summary: AnalysisSummary
    structure: ProjectStructure
    parsed_poms: dict[str, ParsedPom]
    dependency_graph: DeclaredDependencyGraph
    build_inventories: dict[str, ModuleBuildInventory]
    artifact_paths: tuple[Path, ...]
    inventories: tuple[ArchiveInventory, ...]
    packaged_vs_declared: dict[str, Any]
    bytecode: BytecodeSummary
    duplicate_groups: GroupedDuplicateSummary
    source_analysis: JavaSourceAnalysis
    integrations: tuple[IntegrationFinding, ...]
    weblogic: WebLogicInspectionResult
    runtime_evidence: RuntimeEvidenceReport | None
    maven_resolution: MavenResolutionResult | None
    resolved_conflicts: tuple[LibraryConflictReport, ...]
    jdk_report: JavaVersionInspectionReport | None
    snapshot: AnalysisSnapshot
    coverage: dict[str, str]
    skipped_checks: tuple[str, ...]
    limitations: tuple[str, ...]
    partial_reasons: tuple[str, ...]
    redactor: SecretRedactor

    @property
    def is_partial(self) -> bool:
        return bool(self.partial_reasons) or self.summary.run_state == RunState.PARTIAL


def _extract_library_name(archive_location: str, coord_lookup: dict[str, str]) -> str:
    if archive_location in coord_lookup:
        coord = coord_lookup[archive_location]
        parts = coord.split(":")
        return f"{parts[0]}:{parts[1]}" if len(parts) >= 2 else coord
    inner = archive_location.split("!/")[-1]
    fname = PurePosixPath(inner.replace("\\", "/")).name
    stem = fname[:-4] if fname.lower().endswith((".jar", ".war", ".ear")) else fname
    base = re.sub(r"-\d+(?:\.\d+)*(?:[.-][A-Za-z0-9_]+)*$", "", stem)
    return base or fname


def group_duplicate_classes(
    inventories: list[ArchiveInventory] | tuple[ArchiveInventory, ...],
    bytecode: BytecodeSummary,
) -> GroupedDuplicateSummary:
    """Group duplicate class findings by severity (Critical/Important/Informational) and library."""
    has_artifacts = len(inventories) > 0
    if not bytecode.duplicate_classes:
        summary = (
            "No duplicate classes found across inspected artifacts."
            if has_artifacts
            else "No existing JAR, WAR, or EAR artifacts were found to inspect for duplicate classes."
        )
        return GroupedDuplicateSummary(
            total_duplicate_classes=0,
            affected_library_count=0,
            summary_text=summary,
            counts_by_severity={"Critical": 0, "Important": 0, "Informational": 0},
            groups=(),
            has_artifacts=has_artifacts,
        )

    coord_lookup: dict[str, str] = {}
    for top in inventories:
        for arch in top.all_nested_archives():
            if arch.maven_coordinates:
                coord_lookup[arch.display_location] = arch.maven_coordinates[0]

    buckets: dict[tuple[str, tuple[str, ...]], list[DuplicateClassFinding]] = defaultdict(list)
    all_libs: set[str] = set()
    counts = {"Critical": 0, "Important": 0, "Informational": 0}

    for dup in bytecode.duplicate_classes:
        libs = tuple(
            sorted(
                {
                    _extract_library_name(str(occ.get("archive_location", "")), coord_lookup)
                    for occ in dup.occurrences
                    if occ.get("archive_location")
                }
            )
        )
        if not libs:
            libs = ("Unknown archive",)
        all_libs.update(libs)

        if not dup.identical_hashes:
            severity = "Critical"
        elif len(libs) > 1:
            severity = "Important"
        else:
            severity = "Informational"

        counts[severity] += 1
        buckets[(severity, libs)].append(dup)

    rank = {"Critical": 0, "Important": 1, "Informational": 2}
    groups: list[DuplicateLibraryGroup] = []
    for (severity, libs), findings in sorted(
        buckets.items(), key=lambda kv: (rank[kv[0][0]], -len(kv[1]), kv[0][1])
    ):
        diff_cnt = sum(1 for f in findings if not f.identical_hashes)
        label = " / ".join(libs) if len(libs) <= 3 else f"{libs[0]} + {len(libs) - 1} libraries"
        if severity == "Critical":
            explanation = (
                f"{len(findings):,} class(es) have differing bytecode across {len(libs)} library/archive(s). "
                "Runtime class selection depends on JVM/server classloader order."
            )
        elif severity == "Important":
            explanation = (
                f"{len(findings):,} identical class(es) appear in multiple distinct libraries "
                "(overlapping classpath dependencies)."
            )
        else:
            explanation = (
                f"{len(findings):,} identical class(es) from the same library are packaged across multiple archives."
            )
        groups.append(
            DuplicateLibraryGroup(
                severity=severity,
                library_label=label,
                libraries=libs,
                duplicate_class_count=len(findings),
                differing_hash_count=diff_cnt,
                explanation=explanation,
                sample_classes=tuple(f.fqcn for f in findings[:6]),
            )
        )

    total_dups = len(bytecode.duplicate_classes)
    lib_count = len(all_libs)
    summary_text = (
        f"{total_dups:,} duplicate class{'es' if total_dups != 1 else ''} found across "
        f"{lib_count:,} librar{'ies' if lib_count != 1 else 'y'}."
    )
    return GroupedDuplicateSummary(
        total_duplicate_classes=total_dups,
        affected_library_count=lib_count,
        summary_text=summary_text,
        counts_by_severity=counts,
        groups=tuple(groups),
        has_artifacts=has_artifacts,
    )


def _normalize_profile_label(profile: str | None) -> tuple[str, int | None]:
    if not profile:
        return "Static-Only", None
    raw = profile.strip()
    low = raw.lower().replace(" ", "").replace("-", "").replace("_", "")
    if low in {"java8", "jdk8", "8"}:
        return "Java 8", 8
    if low in {"java11", "jdk11", "11"}:
        return "Java 11", 11
    if low in {"java17", "jdk17", "17"}:
        return "Java 17", 17
    if low in {"java21", "jdk21", "21"}:
        return "Java 21", 21
    if low in {"static", "staticonly"}:
        return "Static-Only", None
    m = re.search(r"(\d+)", raw)
    return raw, (int(m.group(1)) if m else None)


def _parse_java_major(value: str | None) -> int | None:
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.startswith("1."):
        cleaned = cleaned[2:]
    m = re.match(r"^(\d+)", cleaned)
    return int(m.group(1)) if m else None


def _resolve_optional_execution_context(
    *,
    profile_label: str,
    target_major: int | None,
    java_home: Path | None,
    maven_path: Path | None,
    active_maven_profiles: tuple[str, ...],
    storage_paths: AppStoragePaths,
    include_standard_locations: bool,
) -> tuple[ProfileExecutionContext | None, list[str]]:
    """Build an isolated subprocess context from explicit CLI paths, configured profiles, or local discovery."""
    notes: list[str] = []
    manager = ToolchainManager(storage_paths=storage_paths)

    java_inst = None
    maven_inst = None

    if java_home is not None:
        java_inst = validate_java_installation(java_home, source="cli_explicit")
        if not java_inst.valid:
            notes.append(f"Explicit --java-home rejected: {'; '.join(java_inst.diagnostics)}")
            java_inst = None

    if maven_path is not None:
        maven_inst = validate_maven_installation(
            maven_path, source="cli_explicit", allow_execute_wrapper=False
        )
        if not maven_inst.valid:
            notes.append(f"Explicit --maven-path rejected: {'; '.join(maven_inst.diagnostics)}")
            maven_inst = None

    if java_inst is None or maven_inst is None:
        cfg = manager.load_config()
        matched_profile = cfg.profiles.get(profile_label)
        if matched_profile is None and target_major is not None:
            for prof in cfg.profiles.values():
                if prof.target_java_major == target_major:
                    matched_profile = prof
                    break

        if matched_profile is not None:
            if java_inst is None and matched_profile.java_home:
                cand = validate_java_installation(matched_profile.java_home, source="configured_profile")
                if cand.valid:
                    java_inst = cand
            if maven_inst is None and matched_profile.maven_path:
                cand = validate_maven_installation(
                    matched_profile.maven_path, source="configured_profile", allow_execute_wrapper=False
                )
                if cand.valid:
                    maven_inst = cand

    if java_inst is None or maven_inst is None:
        discovery = manager.discover(include_standard_locations=include_standard_locations)
        if java_inst is None:
            if target_major is not None:
                java_inst = next(
                    (c for c in discovery.java_candidates if c.major_version == target_major), None
                )
            if java_inst is None and discovery.java_candidates:
                java_inst = discovery.java_candidates[0]
        if maven_inst is None:
            verified_mavens = [
                m
                for m in discovery.maven_candidates
                if not (m.is_wrapper and not m.trusted_for_execution) and m.version is not None
            ]
            if verified_mavens:
                maven_inst = verified_mavens[0]

    if java_inst is None and maven_inst is None:
        notes.append("No verified local Java or Maven installation found.")
        return None, notes

    validation = validate_toolchain_combination(
        java=java_inst,
        maven=maven_inst,
        expected_java_major=target_major,
        run_live_maven_check=False,
    )
    prof = ToolchainProfile(
        name=profile_label,
        target_java_major=target_major,
        java_home=java_inst.home_dir if java_inst else None,
        maven_path=maven_inst.mvn_executable if maven_inst else None,
        active_maven_profiles=active_maven_profiles,
    )
    env = build_isolated_toolchain_env(
        java_home=prof.java_home,
        maven_executable=prof.maven_path,
    )
    return ProfileExecutionContext(profile=prof, validation=validation, env=env), notes


def run_analysis(
    project_root: Path,
    *,
    profile: str | None = None,
    active_maven_profiles: tuple[str, ...] = (),
    approve_maven: bool = False,
    maven_online: bool = False,
    approve_jdk_checks: bool = False,
    java_home: Path | None = None,
    maven_path: Path | None = None,
    extra_artifact_paths: tuple[Path, ...] = (),
    server_inventory_paths: tuple[Path, ...] = (),
    runtime_log_paths: tuple[Path, ...] = (),
    timeout_seconds: float = 120.0,
    storage_paths: AppStoragePaths | None = None,
    include_standard_locations: bool = True,
    on_progress: Callable[[str], None] | None = None,
) -> AnalysisResult:
    """Execute read-only static analysis and optional explicitly approved Maven/JDK/runtime checks."""

    def _log(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    resolved_root = project_root.expanduser().resolve()
    profile_label, target_major = _normalize_profile_label(profile)
    generated_utc = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    redactor = SecretRedactor()
    eff_storage = storage_paths or resolve_app_storage_paths()

    skipped_checks: list[str] = []
    limitations: list[str] = []
    partial_reasons: list[str] = []

    # 1. Discover Maven modules
    _log(f"Discovering Maven modules under {resolved_root}...")
    structure = discover_maven_project(resolved_root, active_profiles=active_maven_profiles)
    modules_to_parse = (
        structure.reactor_modules if structure.reactor_modules else structure.all_modules()
    )
    pom_paths = [Path(m.pom_path) for m in modules_to_parse]
    if not modules_to_parse:
        partial_reasons.append("No Maven pom.xml files were discovered under the selected project root.")
        limitations.append("No Maven pom.xml files found; POM dependency and compiler analysis skipped.")

    # 2. Parse POMs & local inheritance
    _log(f"Parsing {len(pom_paths)} POM file(s)...")
    parsed_poms = parse_pom_files(
        pom_paths,
        resolved_root,
        active_profiles=active_maven_profiles,
        redactor=redactor,
    )

    # 3. Build static declared dependency graph & build config inventory
    _log("Building module relationship and declared dependency graph...")
    dep_graph = DeclaredDependencyGraph.from_parsed_poms(parsed_poms, project_structure=structure)
    build_inv = build_configuration_inventory(parsed_poms, active_profiles=active_maven_profiles)

    # 4. Discover & inspect existing JAR/WAR/EAR archives (plus optional user-supplied artifact paths)
    _log("Discovering existing JAR/WAR/EAR build artifacts...")
    discovered_artifacts = list(discover_project_artifacts(resolved_root))
    for extra in extra_artifact_paths:
        p = extra.expanduser().resolve()
        if p.is_file() and p.suffix.lower() in {".jar", ".war", ".ear"}:
            if p not in discovered_artifacts:
                discovered_artifacts.append(p)
        elif p.is_dir():
            for child in discover_project_artifacts(p):
                if child not in discovered_artifacts:
                    discovered_artifacts.append(child)
        else:
            limitations.append(f"Supplied artifact path not found or unsupported: {p}")

    artifact_paths = tuple(discovered_artifacts)
    _log(f"Inspecting {len(artifact_paths)} artifact archive(s) read-only...")
    inventories = tuple(inspect_archive_file(p) for p in artifact_paths)
    declared_scopes: dict[str, str] = {}
    for pom in parsed_poms.values():
        for dep in pom.dependencies:
            declared_scopes.setdefault(dep.ga, dep.scope)
    packaged_vs_declared = compare_packaged_vs_declared(inventories, declared_scopes)

    # 5. Bytecode versions & duplicate class grouping
    _log("Analyzing Java class-file versions and duplicate classes...")
    bytecode = analyze_bytecode_and_duplicates(inventories)
    duplicate_groups = group_duplicate_classes(inventories, bytecode)
    if not inventories:
        limitations.append(
            "No existing JAR/WAR/EAR artifacts found. Bytecode version and duplicate-class checks were not run."
        )

    # 6. Java source & integration technologies
    _log("Scanning Java source files and integration indicators...")
    source_analysis = scan_java_sources(resolved_root)
    if source_analysis.limitation:
        limitations.append(source_analysis.limitation)
    integrations = discover_integration_technologies(
        resolved_root,
        source_analysis=source_analysis,
        parsed_poms=parsed_poms,
        redactor=redactor,
    )

    # 7. Optional application-server descriptor inspection (WebLogic)
    _log("Checking for optional application-server descriptors...")
    weblogic = inspect_weblogic_descriptors(resolved_root, parsed_poms=parsed_poms)

    # 8. Optional runtime evidence import
    runtime_evidence: RuntimeEvidenceReport | None = None
    if server_inventory_paths or runtime_log_paths:
        _log("Importing supplied server inventory and runtime logs (read-only)...")
        runtime_evidence = import_runtime_evidence(
            run_label=f"cli-{profile_label.lower().replace(' ', '-')}",
            java_version=None,
            application_identity=resolved_root.name,
            server_inventory_paths=list(server_inventory_paths),
            log_paths=list(runtime_log_paths),
            app_archives=list(inventories),
            redactor=redactor,
        )
        limitations.extend(runtime_evidence.limitations)
    else:
        skipped_checks.append(
            "Runtime evidence import (not supplied; pass --server-inventory or --runtime-log to include)."
        )

    # 9. Optional approved Maven resolution & JDK compatibility checks
    exec_context: ProfileExecutionContext | None = None
    tool_notes: list[str] = []
    if approve_maven or approve_jdk_checks:
        exec_context, tool_notes = _resolve_optional_execution_context(
            profile_label=profile_label,
            target_major=target_major,
            java_home=java_home,
            maven_path=maven_path,
            active_maven_profiles=active_maven_profiles,
            storage_paths=eff_storage,
            include_standard_locations=include_standard_locations,
        )
        limitations.extend(tool_notes)

    maven_resolution: MavenResolutionResult | None = None
    resolved_conflicts: tuple[LibraryConflictReport, ...] = ()
    if approve_maven:
        if exec_context is None or not exec_context.validation.compatible:
            msg = (
                "Approved Maven resolution skipped: compatible local Java and Maven installations were not found. "
                "Continuing with static analysis."
            )
            _log(msg)
            partial_reasons.append(msg)
            skipped_checks.append(msg)
        else:
            _log(
                f"Running approved Maven resolution ({'online' if maven_online else 'offline -o'}) "
                f"using profile '{profile_label}'..."
            )
            maven_resolution = run_maven_resolution(
                resolved_root,
                exec_context,
                ConsentGate(tool_name="mvn", approved=True),
                allow_online=maven_online,
                use_temp_workspace=True,
                timeout_seconds=timeout_seconds,
                storage_paths=eff_storage,
                redactor=redactor,
            )
            if maven_resolution.dependency_tree_raw:
                resolved_analyzer = ResolvedDependencyAnalyzer.from_maven_tree_output(
                    maven_resolution.dependency_tree_raw
                )
                resolved_conflicts = resolved_analyzer.list_all_conflicts()
            if maven_resolution.status != ObservationStatus.VERIFIED:
                partial_reasons.append(
                    f"Maven resolution finished with status '{maven_resolution.status.value}'."
                )
            limitations.extend(maven_resolution.diagnostics)
    else:
        skipped_checks.append(
            "Maven dependency resolution (not approved; pass --approve-maven to run offline Maven resolution)."
        )
        limitations.append(
            "Static POM declarations only; full transitive dependency resolution requires --approve-maven."
        )

    jdk_report: JavaVersionInspectionReport | None = None
    if approve_jdk_checks:
        if exec_context is None or exec_context.validation.java is None or not exec_context.validation.java.valid:
            msg = (
                "Approved JDK compatibility checks skipped: no valid local JDK found. "
                "Continuing with static analysis."
            )
            _log(msg)
            partial_reasons.append(msg)
            skipped_checks.append(msg)
        else:
            _log(f"Running approved JDK compatibility checks (jdeps/jdeprscan) using '{profile_label}'...")
            jdk_report = run_java_version_inspection(
                context=exec_context,
                build_inventories=build_inv,
                artifact_paths=artifact_paths,
                archive_inventories=list(inventories),
                jdk_consent_gate=ConsentGate(tool_name="jdeps/jdeprscan", approved=True),
                has_runtime_evidence=runtime_evidence is not None,
            )
            limitations.extend(jdk_report.limitations)
            if not artifact_paths:
                partial_reasons.append("JDK compatibility tools had no built JAR/WAR/EAR artifacts to scan.")
    else:
        skipped_checks.append(
            "JDK API compatibility checks (not approved; pass --approve-jdk-checks to run jdeps/jdeprscan)."
        )

    # 10. Summarize compiler settings, bytecode, and overall status
    chosen_comp = next(
        (
            inv.declared_compiler
            for inv in build_inv.values()
            if inv.declared_compiler.source
            or inv.declared_compiler.target
            or inv.declared_compiler.release
        ),
        None,
    )
    comp_parts = []
    if chosen_comp:
        if chosen_comp.source:
            comp_parts.append(f"source={chosen_comp.source}")
        if chosen_comp.target:
            comp_parts.append(f"target={chosen_comp.target}")
        if chosen_comp.release:
            comp_parts.append(f"release={chosen_comp.release}")
    comp_text = ", ".join(comp_parts) if comp_parts else "Not specified in POM"

    majors = sorted(bytecode.major_version_counts.keys())
    if majors:
        labels = list(dict.fromkeys(JAVA_MAJOR_VERSION_MAP.get(m, f"major {m}") for m in majors))
        bc_text = labels[0] if len(labels) == 1 else f"{labels[0]} to {labels[-1]} ({len(majors)} versions)"
    else:
        bc_text = "No built classes inspected"

    mod_count = len(modules_to_parse)
    dep_count = sum(len(p.dependencies) for p in parsed_poms.values())
    total_arts = sum(len(top.all_nested_archives()) for top in inventories)
    dup_count = len(bytecode.duplicate_classes)

    attention_reasons: list[str] = []
    if mod_count == 0:
        overall_status = "Incomplete"
        status_reason = "No Maven pom.xml files were found in the target folder."
    else:
        diff_hash_dups = duplicate_groups.counts_by_severity.get("Critical", 0)
        if diff_hash_dups > 0:
            attention_reasons.append(
                f"{diff_hash_dups:,} duplicate class(es) differ in bytecode across libraries"
            )
        elif dup_count > 0:
            attention_reasons.append(f"{dup_count:,} duplicate classes found across packaged libraries")

        eff_target_major = _parse_java_major(
            (chosen_comp.release or chosen_comp.target or chosen_comp.source) if chosen_comp else None
        )
        if eff_target_major is not None and target_major is not None and eff_target_major < target_major:
            attention_reasons.append(
                f"Project compiler targets Java {eff_target_major} under {profile_label} profile"
            )
        elif eff_target_major is not None and eff_target_major <= 8:
            attention_reasons.append(f"Project compiler targets Java {eff_target_major}")

        if weblogic.is_weblogic_project:
            attention_reasons.append("WebLogic deployment descriptors detected")

        unresolved_deps = sum(
            1
            for pom in parsed_poms.values()
            for dep in pom.dependencies
            if dep.version_source == "unresolved"
        )
        if unresolved_deps > 0:
            attention_reasons.append(f"{unresolved_deps} dependency version(s) unresolved statically")

        if resolved_conflicts:
            attention_reasons.append(f"{len(resolved_conflicts)} Maven version conflict(s) observed")

        if attention_reasons:
            overall_status = "Attention Required"
            status_reason = "; ".join(attention_reasons[:3]) + "."
        elif len(inventories) == 0 and source_analysis.files_scanned > 0:
            overall_status = "Incomplete"
            status_reason = "POM and Java source files analyzed, but no built JAR/WAR/EAR archives were present."
        else:
            overall_status = "Ready"
            status_reason = "Project structure, declared dependencies, and available artifacts analyzed cleanly."

    run_state = RunState.PARTIAL if partial_reasons else RunState.COMPLETE

    coverage: dict[str, str] = {
        "static_pom": "verified" if mod_count > 0 else "not_run",
        "maven_resolution": maven_resolution.status.value if maven_resolution else "not_run",
        "artifacts_and_bytecode": bytecode.status.value,
        "java_source": "verified" if source_analysis.files_scanned > 0 else "not_run",
        "integrations": "verified" if integrations else ("verified" if (mod_count > 0 or source_analysis.files_scanned > 0) else "not_run"),
        "app_server_descriptors": "verified" if weblogic.descriptors_parsed else "not_detected",
        "jdk_compatibility": (
            jdk_report.jdk_compatibility.jdeps_status.value
            if (jdk_report and jdk_report.jdk_compatibility)
            else "not_run"
        ),
        "runtime_evidence": "verified" if runtime_evidence is not None else "not_run",
    }

    _log("Computing read-only source fingerprint and snapshot model...")
    source_fp = compute_source_fingerprint(resolved_root)
    tool_versions: dict[str, str] = {"analyzer": __version__, "profile": profile_label}
    if exec_context and exec_context.validation.java and exec_context.validation.java.raw_version:
        tool_versions["java"] = exec_context.validation.java.raw_version
    if exec_context and exec_context.validation.maven and exec_context.validation.maven.version:
        tool_versions["maven"] = exec_context.validation.maven.version

    dedup_limitations = tuple(dict.fromkeys(limitations))
    snapshot = create_snapshot(
        project_name=resolved_root.name,
        source_fingerprint=source_fp,
        profile_name=profile_label,
        run_state=run_state,
        tool_versions=tool_versions,
        coverage=coverage,
        normalized_results={
            "modules": [m.to_dict() for m in modules_to_parse],
            "dependencies": [
                {
                    "module": mid,
                    "ga": dep.ga,
                    "version": dep.effective_known_version or dep.declared_version or "<unresolved>",
                    "scope": dep.scope,
                    "evidence_source": "declared",
                    "status": dep.version_source,
                }
                for mid, pom in sorted(parsed_poms.items())
                for dep in pom.dependencies
            ],
            "artifacts": [a.to_dict() for a in inventories],
            "findings": [
                {
                    "observation_id": f"dup-{d.fqcn}",
                    "coverage_area": "artifacts",
                    "severity": "critical" if not d.identical_hashes else "info",
                    "title": f"Duplicate class {d.fqcn}",
                    "summary": d.note,
                    "source": "archive_observed",
                }
                for d in bytecode.duplicate_classes
            ],
            "limitations": list(dedup_limitations),
        },
        redactor=redactor,
    )

    summary = AnalysisSummary(
        project_name=resolved_root.name,
        project_root=str(resolved_root),
        profile_label=profile_label,
        generated_utc=generated_utc,
        analyzer_version=__version__,
        module_count=mod_count,
        dependency_count=dep_count,
        top_level_artifact_count=len(inventories),
        total_artifact_count=total_arts,
        java_file_count=source_analysis.files_scanned,
        duplicate_class_count=dup_count,
        compiler_source_target=comp_text,
        compiler_source=chosen_comp.source if chosen_comp else None,
        compiler_target=chosen_comp.target if chosen_comp else None,
        compiler_release=chosen_comp.release if chosen_comp else None,
        bytecode_summary_text=bc_text,
        overall_status=overall_status,
        status_reason=status_reason,
        run_state=run_state,
    )

    return AnalysisResult(
        summary=summary,
        structure=structure,
        parsed_poms=parsed_poms,
        dependency_graph=dep_graph,
        build_inventories=build_inv,
        artifact_paths=artifact_paths,
        inventories=inventories,
        packaged_vs_declared=packaged_vs_declared,
        bytecode=bytecode,
        duplicate_groups=duplicate_groups,
        source_analysis=source_analysis,
        integrations=integrations,
        weblogic=weblogic,
        runtime_evidence=runtime_evidence,
        maven_resolution=maven_resolution,
        resolved_conflicts=resolved_conflicts,
        jdk_report=jdk_report,
        snapshot=snapshot,
        coverage=coverage,
        skipped_checks=tuple(skipped_checks),
        limitations=dedup_limitations,
        partial_reasons=tuple(partial_reasons),
        redactor=redactor,
    )
