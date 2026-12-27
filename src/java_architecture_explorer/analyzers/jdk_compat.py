"""Consent-gated JDK compatibility adapters for jdeps and jdeprscan (T22)."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)
from java_architecture_explorer.core.redaction import SecretRedactor
from java_architecture_explorer.core.subprocess_runner import (
    CancellationToken,
    ConsentGate,
    run_safe_subprocess,
)
from java_architecture_explorer.setup.profiles import ProfileExecutionContext
from java_architecture_explorer.setup.toolchains import JavaInstallation

_JDEPS_INTERNAL_RE = re.compile(r"->\s+([^\s]+)\s+JDK internal API\s*\(([^)]+)\)", re.IGNORECASE)
_JDEPS_NOT_FOUND_RE = re.compile(r"->\s+([^\s]+)\s+not found", re.IGNORECASE)
_JDEPR_RE = re.compile(
    r"(?:class|interface|method|field|enum)\s+([^\s]+).*?uses deprecated\s+(.+)",
    re.IGNORECASE,
)


@dataclasses.dataclass(frozen=True)
class JdkToolCapabilities:
    """Discovered JDK compatibility tool capabilities for a Java installation."""

    java_major: int | None
    java_version: str | None
    jdeps_executable: str | None
    jdeprscan_executable: str | None
    supports_jdeps: bool
    supports_jdeprscan: bool
    supports_multi_release_flag: bool

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class JdkCompatibilityFinding:
    """Individual JDK internal, unresolved, or deprecated API finding."""

    tool: str  # "jdeps" | "jdeprscan"
    kind: str  # "jdk_internal_api" | "unresolved_reference" | "deprecated_api" | "deprecated_for_removal"
    symbol: str
    detail: str
    provenance: str

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class JdkCompatibilityResult:
    """Aggregated consent-gated jdeps / jdeprscan results with explicit limitations."""

    jdeps_status: ObservationStatus
    jdeprscan_status: ObservationStatus
    capabilities: JdkToolCapabilities
    findings: tuple[JdkCompatibilityFinding, ...]
    commands_executed: tuple[str, ...]
    limitations: tuple[str, ...]
    raw_jdeps_output: str
    raw_jdeprscan_output: str
    evidence: tuple[EvidenceRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "jdeps_status": self.jdeps_status.value,
            "jdeprscan_status": self.jdeprscan_status.value,
            "capabilities": self.capabilities.to_dict(),
            "findings": [f.to_dict() for f in self.findings],
            "commands_executed": list(self.commands_executed),
            "limitations": list(self.limitations),
            "evidence": [e.to_dict() for e in self.evidence],
        }


def discover_jdk_capabilities(java: JavaInstallation | None) -> JdkToolCapabilities:
    """Determine which compatibility tools and flags a discovered JDK supports."""
    if java is None or not java.valid:
        return JdkToolCapabilities(
            java_major=None,
            java_version=None,
            jdeps_executable=None,
            jdeprscan_executable=None,
            supports_jdeps=False,
            supports_jdeprscan=False,
            supports_multi_release_flag=False,
        )
    major = java.major_version
    supports_mr = major is not None and major >= 9
    supports_jdepr = bool(java.jdeprscan_executable) and (major is None or major >= 9)
    return JdkToolCapabilities(
        java_major=major,
        java_version=java.raw_version,
        jdeps_executable=java.jdeps_executable,
        jdeprscan_executable=java.jdeprscan_executable if supports_jdepr else None,
        supports_jdeps=bool(java.jdeps_executable),
        supports_jdeprscan=supports_jdepr,
        supports_multi_release_flag=supports_mr,
    )


def parse_jdeps_output(output: str, artifact_label: str) -> list[JdkCompatibilityFinding]:
    findings: list[JdkCompatibilityFinding] = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        m_int = _JDEPS_INTERNAL_RE.search(stripped)
        if m_int:
            findings.append(
                JdkCompatibilityFinding(
                    tool="jdeps",
                    kind="jdk_internal_api",
                    symbol=m_int.group(1),
                    detail=f"JDK internal API ({m_int.group(2)}): {stripped}",
                    provenance=f"jdeps:{artifact_label}",
                )
            )
            continue
        m_nf = _JDEPS_NOT_FOUND_RE.search(stripped)
        if m_nf:
            findings.append(
                JdkCompatibilityFinding(
                    tool="jdeps",
                    kind="unresolved_reference",
                    symbol=m_nf.group(1),
                    detail=f"Unresolved reference: {stripped}",
                    provenance=f"jdeps:{artifact_label}",
                )
            )
    return findings


def parse_jdeprscan_output(output: str, artifact_label: str) -> list[JdkCompatibilityFinding]:
    findings: list[JdkCompatibilityFinding] = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("Scanning "):
            continue
        m_dep = _JDEPR_RE.search(stripped)
        if m_dep:
            detail = m_dep.group(2).strip()
            kind = "deprecated_for_removal" if "for removal" in detail.lower() else "deprecated_api"
            findings.append(
                JdkCompatibilityFinding(
                    tool="jdeprscan",
                    kind=kind,
                    symbol=m_dep.group(1),
                    detail=detail,
                    provenance=f"jdeprscan:{artifact_label}",
                )
            )
    return findings


def run_jdk_compatibility_analysis(
    artifact_paths: list[Path] | tuple[Path, ...],
    context: ProfileExecutionContext,
    consent_gate: ConsentGate,
    *,
    classpath_entries: tuple[Path, ...] = (),
    target_release: int | None = None,
    timeout_seconds: float = 120.0,
    cancel_token: CancellationToken | None = None,
    redactor: SecretRedactor | None = None,
) -> JdkCompatibilityResult:
    """Execute consent-gated jdeps and jdeprscan where supported by the selected JDK."""
    consent_gate.require_approval()
    caps = discover_jdk_capabilities(context.validation.java)
    effective_redactor = redactor or SecretRedactor()

    valid_artifacts = [p.resolve() for p in artifact_paths if p.is_file()]
    if not valid_artifacts:
        lim = "No built artifacts supplied for JDK compatibility inspection; status is NOT RUN (not a clean pass)."
        return JdkCompatibilityResult(
            jdeps_status=ObservationStatus.NOT_RUN,
            jdeprscan_status=(
                ObservationStatus.NOT_RUN if caps.supports_jdeprscan else ObservationStatus.NOT_SUPPORTED
            ),
            capabilities=caps,
            findings=(),
            commands_executed=(),
            limitations=(lim,),
            raw_jdeps_output="",
            raw_jdeprscan_output="",
            evidence=(
                EvidenceRecord(
                    source=EvidenceSource.UNKNOWN,
                    provenance="jdk:compatibility",
                    status=ObservationStatus.NOT_RUN,
                    tool_version=caps.java_version,
                    limitation=lim,
                ),
            ),
        )

    findings: list[JdkCompatibilityFinding] = []
    commands: list[str] = []
    limitations: list[str] = []
    evidence: list[EvidenceRecord] = []

    if not classpath_entries:
        limitations.append(
            "No external dependency classpath supplied; unresolved jdeps references may reflect missing classpath entries."
        )

    sep = ";" if Path("C:\\").anchor == "C:\\" else ":"
    cp_str = sep.join(str(p.resolve()) for p in classpath_entries if p.exists()) if classpath_entries else ""

    # 1. jdeps
    jdeps_raw_parts: list[str] = []
    if not caps.supports_jdeps or not caps.jdeps_executable:
        jdeps_status = ObservationStatus.NOT_SUPPORTED
        limitations.append("jdeps is unavailable in the selected Java installation (JRE or missing tool).")
    else:
        jdeps_status = ObservationStatus.VERIFIED
        for art in valid_artifacts:
            cmd = [caps.jdeps_executable, "-jdkinternals"]
            if caps.supports_multi_release_flag and (target_release or caps.java_major):
                cmd.extend(["--multi-release", str(target_release or caps.java_major)])
            if cp_str:
                cmd.extend(["-cp", cp_str])
            cmd.append(str(art))

            res = run_safe_subprocess(
                cmd,
                cwd=art.parent,
                env=context.subprocess_env,
                timeout_seconds=timeout_seconds,
                cancel_token=cancel_token,
                consent_gate=consent_gate,
                redactor=effective_redactor,
            )
            commands.append(res.redacted_command)
            combined = (res.stdout + "\n" + res.stderr).strip()
            jdeps_raw_parts.append(combined)
            findings.extend(parse_jdeps_output(combined, art.name))
            if res.cancelled:
                jdeps_status = ObservationStatus.NOT_RUN
                limitations.append("jdeps cancelled by user.")
                break
            if res.returncode != 0 or res.timed_out:
                jdeps_status = ObservationStatus.FAILED
                limitations.append(f"jdeps exited with code {res.returncode} on '{art.name}'.")
            evidence.append(
                EvidenceRecord(
                    source=EvidenceSource.STATICALLY_INFERRED,
                    provenance=f"jdeps:{art.name}",
                    status=jdeps_status,
                    tool_version=f"JDK {caps.java_version or '?'}",
                    command=res.redacted_command,
                    limitation="Incomplete classpath" if not cp_str else None,
                )
            )

    # 2. jdeprscan (Java 9+ only; explicitly NOT_SUPPORTED on Java 8)
    jdepr_raw_parts: list[str] = []
    if not caps.supports_jdeprscan or not caps.jdeprscan_executable:
        jdepr_status = ObservationStatus.NOT_SUPPORTED
        limitations.append(
            f"jdeprscan is not supported on Java {caps.java_major or 'unknown'} (requires JDK 9+)."
        )
        evidence.append(
            EvidenceRecord(
                source=EvidenceSource.UNKNOWN,
                provenance="jdeprscan",
                status=ObservationStatus.NOT_SUPPORTED,
                tool_version=f"JDK {caps.java_version or '?'}",
                limitation="Tool unavailable in Java 8 / selected runtime.",
            )
        )
    else:
        jdepr_status = ObservationStatus.VERIFIED
        for art in valid_artifacts:
            cmd = [caps.jdeprscan_executable]
            if target_release or caps.java_major:
                cmd.extend(["--release", str(target_release or caps.java_major)])
            if cp_str:
                cmd.extend(["--class-path", cp_str])
            cmd.append(str(art))

            res = run_safe_subprocess(
                cmd,
                cwd=art.parent,
                env=context.subprocess_env,
                timeout_seconds=timeout_seconds,
                cancel_token=cancel_token,
                consent_gate=consent_gate,
                redactor=effective_redactor,
            )
            commands.append(res.redacted_command)
            combined = (res.stdout + "\n" + res.stderr).strip()
            jdepr_raw_parts.append(combined)
            findings.extend(parse_jdeprscan_output(combined, art.name))
            if res.cancelled:
                jdepr_status = ObservationStatus.NOT_RUN
                limitations.append("jdeprscan cancelled by user.")
                break
            if res.returncode != 0 or res.timed_out:
                jdepr_status = ObservationStatus.FAILED
                limitations.append(f"jdeprscan exited with code {res.returncode} on '{art.name}'.")
            evidence.append(
                EvidenceRecord(
                    source=EvidenceSource.STATICALLY_INFERRED,
                    provenance=f"jdeprscan:{art.name}",
                    status=jdepr_status,
                    tool_version=f"JDK {caps.java_version or '?'}",
                    command=res.redacted_command,
                )
            )

    return JdkCompatibilityResult(
        jdeps_status=jdeps_status,
        jdeprscan_status=jdepr_status,
        capabilities=caps,
        findings=tuple(findings),
        commands_executed=tuple(commands),
        limitations=tuple(dict.fromkeys(limitations)),
        raw_jdeps_output="\n".join(jdeps_raw_parts),
        raw_jdeprscan_output="\n".join(jdepr_raw_parts),
        evidence=tuple(evidence),
    )
