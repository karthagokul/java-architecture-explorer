"""Explicit Java 8 vs Java 21 inspection workflow with 5-axis provenance separation (T23)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from java_architecture_explorer.analyzers.archive_inspector import (
    ArchiveInventory,
    JAVA_MAJOR_VERSION_MAP,
    inspect_archive_file,
)
from java_architecture_explorer.analyzers.build_config import ModuleBuildInventory
from java_architecture_explorer.analyzers.bytecode_inspector import (
    BytecodeSummary,
    analyze_bytecode_and_duplicates,
)
from java_architecture_explorer.analyzers.jdk_compat import (
    JdkCompatibilityResult,
    discover_jdk_capabilities,
    run_jdk_compatibility_analysis,
)
from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    Observation,
    ObservationStatus,
)
from java_architecture_explorer.core.subprocess_runner import ConsentGate
from java_architecture_explorer.setup.profiles import ProfileExecutionContext

JAVA_TARGET_TO_MAX_CLASS_MAJOR: dict[int, int] = {
    8: 52,
    11: 55,
    17: 61,
    21: 65,
}


@dataclasses.dataclass(frozen=True)
class JavaVersionInspectionReport:
    """Single-profile Java compatibility report strictly separating all 5 evidence axes."""

    profile_name: str
    target_java_major: int | None
    maven_jvm_version: str | None
    maven_jvm_runtime_path: str | None
    compiler_configs: dict[str, dict[str, Any]]
    bytecode_summary: BytecodeSummary
    jdk_compatibility: JdkCompatibilityResult | None
    runtime_observations_status: ObservationStatus
    observations: tuple[Observation, ...]
    limitations: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_name": self.profile_name,
            "target_java_major": self.target_java_major,
            "maven_jvm_version": self.maven_jvm_version,
            "maven_jvm_runtime_path": self.maven_jvm_runtime_path,
            "compiler_configs": dict(self.compiler_configs),
            "bytecode_summary": self.bytecode_summary.to_dict(),
            "jdk_compatibility": (
                self.jdk_compatibility.to_dict() if self.jdk_compatibility else None
            ),
            "runtime_observations_status": self.runtime_observations_status.value,
            "observations": [o.to_dict() for o in self.observations],
            "limitations": list(self.limitations),
        }


def run_java_version_inspection(
    *,
    context: ProfileExecutionContext,
    build_inventories: dict[str, ModuleBuildInventory],
    artifact_paths: list[Path] | tuple[Path, ...] = (),
    archive_inventories: list[ArchiveInventory] | None = None,
    jdk_consent_gate: ConsentGate | None = None,
    has_runtime_evidence: bool = False,
) -> JavaVersionInspectionReport:
    """Evaluate Java 8 / Java 21 compatibility without mutating project source or global env."""
    target_major = (
        context.profile.target_java_major
        or (context.validation.java.major_version if context.validation.java else None)
    )
    inventories = (
        archive_inventories
        if archive_inventories is not None
        else [inspect_archive_file(p) for p in artifact_paths if p.is_file()]
    )
    bc_summary = analyze_bytecode_and_duplicates(inventories)

    observations: list[Observation] = []
    limitations: list[str] = []

    # Check bytecode major versions against target Java runtime
    max_supported_class = JAVA_TARGET_TO_MAX_CLASS_MAJOR.get(target_major or 0)
    if bc_summary.status == ObservationStatus.VERIFIED and max_supported_class is not None:
        unsupported_majors = [
            m for m in sorted(bc_summary.major_version_counts.keys()) if m > max_supported_class
        ]
        if unsupported_majors:
            labels = ", ".join(
                f"{m} ({JAVA_MAJOR_VERSION_MAP.get(m, '?')})" for m in unsupported_majors
            )
            observations.append(
                Observation(
                    observation_id=f"bytecode-exceeds-target-{target_major}",
                    category="bytecode_compatibility",
                    title=f"Class file version exceeds Java {target_major} maximum ({max_supported_class})",
                    summary=(
                        f"Observed bytecode major version(s) {labels} cannot execute on a Java {target_major} JVM "
                        f"(UnsupportedClassVersionError risk)."
                    ),
                    severity="error",
                    source=EvidenceSource.ARCHIVE_OBSERVED,
                    status=ObservationStatus.VERIFIED,
                    evidence=(
                        EvidenceRecord(
                            source=EvidenceSource.ARCHIVE_OBSERVED,
                            provenance="bytecode:class-headers",
                            status=ObservationStatus.VERIFIED,
                        ),
                    ),
                )
            )

        lower_majors = [
            m for m in sorted(bc_summary.major_version_counts.keys()) if m < max_supported_class
        ]
        if lower_majors and target_major and target_major >= 17:
            observations.append(
                Observation(
                    observation_id=f"bytecode-lower-caution-{target_major}",
                    category="bytecode_compatibility",
                    title=f"Older bytecode observed under Java {target_major} target (not a compatibility guarantee)",
                    summary=(
                        f"Observed bytecode major version(s) {lower_majors} are below Java {target_major} ({max_supported_class}). "
                        "Lower bytecode major version alone NEVER guarantees runtime compatibility on a newer JVM "
                        "(removed JDK/EE APIs, strong JPMS encapsulation, or reflection failures may still occur)."
                    ),
                    severity="info",
                    source=EvidenceSource.ARCHIVE_OBSERVED,
                    status=ObservationStatus.INFERRED,
                    evidence=(
                        EvidenceRecord(
                            source=EvidenceSource.ARCHIVE_OBSERVED,
                            provenance="bytecode:class-headers",
                            status=ObservationStatus.INFERRED,
                        ),
                    ),
                )
            )
    elif bc_summary.status == ObservationStatus.NOT_RUN:
        limitations.append("No packaged artifacts available; bytecode compatibility was not analyzed.")

    # Optional consent-gated JDK tool run (jdeps / jdeprscan)
    jdk_res: JdkCompatibilityResult | None = None
    if jdk_consent_gate is not None and jdk_consent_gate.approved:
        jdk_res = run_jdk_compatibility_analysis(
            artifact_paths=artifact_paths,
            context=context,
            consent_gate=jdk_consent_gate,
            target_release=target_major,
        )
        limitations.extend(jdk_res.limitations)
    else:
        caps = discover_jdk_capabilities(context.validation.java)
        limitations.append(
            "JDK compatibility tools (jdeps/jdeprscan) were not run (explicit user consent required)."
        )
        if not caps.supports_jdeprscan:
            limitations.append(
                f"jdeprscan is not supported on Java {caps.java_major or 'unknown'} (requires JDK 9+)."
            )

    runtime_status = (
        ObservationStatus.VERIFIED if has_runtime_evidence else ObservationStatus.NOT_RUN
    )
    if not has_runtime_evidence:
        limitations.append(
            "No runtime/server logs imported; runtime compatibility and classloader behavior remain unknown."
        )

    compiler_map = {
        mod_id: {
            "declared": inv.declared_compiler.to_dict(),
            "effective": inv.effective_compiler.to_dict() if inv.effective_compiler else None,
        }
        for mod_id, inv in sorted(build_inventories.items())
    }

    return JavaVersionInspectionReport(
        profile_name=context.profile.name,
        target_java_major=target_major,
        maven_jvm_version=context.runtime_distinction.maven_jvm_version,
        maven_jvm_runtime_path=context.runtime_distinction.maven_jvm_runtime_path,
        compiler_configs=compiler_map,
        bytecode_summary=bc_summary,
        jdk_compatibility=jdk_res,
        runtime_observations_status=runtime_status,
        observations=tuple(observations),
        limitations=tuple(dict.fromkeys(limitations)),
    )
