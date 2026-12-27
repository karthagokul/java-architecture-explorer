"""Background QThread workers with progress reporting and cooperative cancellation."""

from __future__ import annotations

import dataclasses
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

from java_architecture_explorer.analyzers.archive_inspector import (
    ArchiveInventory,
    discover_project_artifacts,
    inspect_archive_file,
)
from java_architecture_explorer.analyzers.build_config import (
    ModuleBuildInventory,
    build_configuration_inventory,
)
from java_architecture_explorer.analyzers.bytecode_inspector import (
    BytecodeSummary,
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
from java_architecture_explorer.analyzers.pom_parser import ParsedPom, parse_pom_files
from java_architecture_explorer.analyzers.project_discovery import (
    ProjectStructure,
    discover_maven_project,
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
from java_architecture_explorer.core.subprocess_runner import CancellationToken
from java_architecture_explorer.graph.dependency_graph import DeclaredDependencyGraph
from java_architecture_explorer.storage.snapshot_store import AnalysisSnapshot, create_snapshot


@dataclasses.dataclass(frozen=True)
class StaticAnalysisBundle:
    """Complete or partial static analysis payload emitted from the background worker thread."""

    project_root: Path
    worker_thread_id: int
    cancelled: bool
    structure: ProjectStructure
    parsed_poms: dict[str, ParsedPom]
    dep_graph: DeclaredDependencyGraph
    build_inv: dict[str, ModuleBuildInventory]
    artifact_paths: tuple[Path, ...]
    inventories: list[ArchiveInventory]
    bytecode: BytecodeSummary
    source_analysis: JavaSourceAnalysis
    integrations: tuple[IntegrationFinding, ...]
    weblogic: WebLogicInspectionResult
    snapshot: AnalysisSnapshot


def execute_static_analysis_pipeline(
    project_root: Path,
    *,
    active_profiles: tuple[str, ...] = (),
    profile_name: str = "Static-Only",
    maven_jvm_version: str | None = None,
    cancel_token: CancellationToken | None = None,
    on_progress: Callable[[str, int], None] | None = None,
) -> StaticAnalysisBundle:
    """Run read-only static analysis off the UI thread with cooperative cancellation."""
    token = cancel_token or CancellationToken()

    def _emit(msg: str, pct: int) -> None:
        if on_progress:
            on_progress(msg, pct)

    resolved_root = project_root.expanduser().resolve()
    _emit("Discovering Maven project and modules...", 10)
    structure = discover_maven_project(resolved_root, active_profiles=active_profiles)
    modules_to_parse = (
        structure.reactor_modules if structure.reactor_modules else structure.all_modules()
    )
    pom_paths = [Path(m.pom_path) for m in modules_to_parse]

    _emit(f"Parsing {len(pom_paths)} POM file(s) and resolving local inheritance...", 25)
    parsed = parse_pom_files(pom_paths, resolved_root, active_profiles=active_profiles)
    dep_graph = DeclaredDependencyGraph.from_parsed_poms(parsed, project_structure=structure)
    build_inv = build_configuration_inventory(parsed, active_profiles=active_profiles)

    artifact_paths: tuple[Path, ...] = ()
    inventories: list[ArchiveInventory] = []
    if not token.is_cancelled:
        _emit("Discovering existing build artifacts (JAR/WAR/EAR)...", 40)
        artifact_paths = discover_project_artifacts(resolved_root)
        total_arts = max(1, len(artifact_paths))
        for idx, art_path in enumerate(artifact_paths, start=1):
            if token.is_cancelled:
                break
            pct = 40 + int((idx / total_arts) * 25)
            _emit(f"Inspecting artifact {idx}/{len(artifact_paths)}: {art_path.name}...", pct)
            inventories.append(inspect_archive_file(art_path))

    _emit("Analyzing bytecode versions and duplicate classes...", 68)
    bc_summary = analyze_bytecode_and_duplicates(inventories)

    if token.is_cancelled:
        src_analysis = JavaSourceAnalysis(
            files_scanned=0,
            units=(),
            internal_packages=(),
            package_edges=(),
            has_incomplete_wildcards=False,
            limitation="Java source scanning skipped due to user cancellation.",
        )
        integrations: tuple[IntegrationFinding, ...] = ()
        weblogic_res = WebLogicInspectionResult(
            is_weblogic_project=False,
            descriptors_parsed=(),
            prefer_application_packages=(),
            prefer_application_resources=(),
            prefer_web_inf_classes=None,
            library_refs=(),
            context_roots=(),
            configured_resources=(),
            provided_dependencies=(),
            server_supplied_candidates=(),
            warnings=("WebLogic inspection skipped due to user cancellation.",),
            evidence=(),
        )
        source_fp = "cancelled-partial"
    else:
        _emit("Scanning Java source packages and integration indicators...", 78)
        src_analysis = scan_java_sources(resolved_root)
        integrations = discover_integration_technologies(
            resolved_root, source_analysis=src_analysis, parsed_poms=parsed
        )
        _emit("Inspecting optional WebLogic descriptors...", 88)
        weblogic_res = inspect_weblogic_descriptors(resolved_root, parsed_poms=parsed)
        _emit("Computing read-only source fingerprint...", 95)
        source_fp = compute_source_fingerprint(resolved_root)

    run_state = (
        RunState.CANCELLED
        if token.is_cancelled
        else (RunState.COMPLETE if modules_to_parse else RunState.PARTIAL)
    )
    snapshot = create_snapshot(
        project_name=resolved_root.name,
        source_fingerprint=source_fp,
        profile_name=profile_name,
        run_state=run_state,
        tool_versions={"maven_jvm": maven_jvm_version or "static_only"},
        coverage={
            "static_pom": "verified" if modules_to_parse else "not_run",
            "maven_resolution": "not_run",
            "artifacts": bc_summary.status.value,
            "java_source": (
                "not_run"
                if token.is_cancelled
                else ("verified" if src_analysis.files_scanned > 0 else "not_run")
            ),
            "weblogic": (
                "not_run"
                if token.is_cancelled
                else ("verified" if weblogic_res.is_weblogic_project else "not_run")
            ),
            "runtime_evidence": "not_run",
        },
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
                for mid, pom in sorted(parsed.items())
                for dep in pom.dependencies
            ],
            "artifacts": [a.to_dict() for a in inventories],
            "findings": [
                {
                    "observation_id": f"dup-{d.fqcn}",
                    "coverage_area": "artifacts",
                    "severity": "warning",
                    "title": f"Duplicate class {d.fqcn}",
                    "summary": d.note,
                    "source": "archive_observed",
                }
                for d in bc_summary.duplicate_classes
            ],
            "limitations": [
                (
                    "Static scan was cancelled by user; partial results retained."
                    if token.is_cancelled
                    else "Static scan only; run authorized Maven resolution or JDK checks on Tab 5 for resolved trees and API checks."
                )
            ],
        },
    )

    _emit("Static analysis complete." if not token.is_cancelled else "Static analysis cancelled (partial results retained).", 100)
    return StaticAnalysisBundle(
        project_root=resolved_root,
        worker_thread_id=threading.get_ident(),
        cancelled=token.is_cancelled,
        structure=structure,
        parsed_poms=parsed,
        dep_graph=dep_graph,
        build_inv=build_inv,
        artifact_paths=artifact_paths,
        inventories=inventories,
        bytecode=bc_summary,
        source_analysis=src_analysis,
        integrations=integrations,
        weblogic=weblogic_res,
        snapshot=snapshot,
    )


class StaticAnalysisWorker(QThread):
    """QThread running static project analysis off the Qt UI thread."""

    progress = Signal(str, int)
    finished_result = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        project_root: Path,
        *,
        active_profiles: tuple[str, ...] = (),
        profile_name: str = "Static-Only",
        maven_jvm_version: str | None = None,
        cancel_token: CancellationToken | None = None,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.project_root = project_root
        self.active_profiles = active_profiles
        self.profile_name = profile_name
        self.maven_jvm_version = maven_jvm_version
        self.cancel_token = cancel_token or CancellationToken()

    def run(self) -> None:
        try:
            bundle = execute_static_analysis_pipeline(
                self.project_root,
                active_profiles=self.active_profiles,
                profile_name=self.profile_name,
                maven_jvm_version=self.maven_jvm_version,
                cancel_token=self.cancel_token,
                on_progress=lambda msg, pct: self.progress.emit(msg, pct),
            )
            self.finished_result.emit(bundle)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class BackgroundTaskWorker(QThread):
    """Generic QThread worker for consent-gated Maven resolution or JDK compatibility runs."""

    finished_result = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any], parent: Any = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn()
            self.finished_result.emit(result)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
