"""Consent-gated optional Maven effective-POM and dependency:tree resolver (T11)."""

from __future__ import annotations

import dataclasses
import shutil
import uuid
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
from java_architecture_explorer.setup.paths import AppStoragePaths, resolve_app_storage_paths
from java_architecture_explorer.setup.profiles import ProfileExecutionContext

PINNED_HELP_PLUGIN_GOAL = "org.apache.maven.plugins:maven-help-plugin:3.4.0:effective-pom"
PINNED_DEPENDENCY_TREE_GOAL = "org.apache.maven.plugins:maven-dependency-plugin:3.6.1:tree"
MAVEN_NON_SANDBOX_WARNING = (
    "Running Maven against an untrusted project executes Maven plugins and extensions and can "
    "run arbitrary code. Copying the project into a temporary workspace protects source files "
    "from modification, but is NOT a security sandbox. Offline mode (-o) is used by default "
    "and is also NOT a security sandbox."
)


@dataclasses.dataclass(frozen=True)
class MavenResolutionResult:
    """Outcome and retained redacted evidence from consent-gated Maven resolution."""

    status: ObservationStatus
    offline_mode: bool
    used_temp_workspace: bool
    maven_version: str | None
    maven_jvm_version: str | None
    dependency_tree_raw: str
    effective_pom_raw: str
    commands_executed: tuple[str, ...]
    diagnostics: tuple[str, ...]
    evidence: tuple[EvidenceRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "offline_mode": self.offline_mode,
            "used_temp_workspace": self.used_temp_workspace,
            "maven_version": self.maven_version,
            "maven_jvm_version": self.maven_jvm_version,
            "dependency_tree_raw": self.dependency_tree_raw,
            "effective_pom_raw": self.effective_pom_raw,
            "commands_executed": list(self.commands_executed),
            "diagnostics": list(self.diagnostics),
            "evidence": [e.to_dict() for e in self.evidence],
        }


def _copy_project_to_temp_workspace(project_root: Path, workspaces_dir: Path) -> Path:
    """Copy project metadata/sources into a tool-owned temp workspace outside the source repo."""
    workspaces_dir.mkdir(parents=True, exist_ok=True)
    dest = workspaces_dir / f"mvn-work-{uuid.uuid4().hex[:10]}"

    def _ignore(_src: str, names: list[str]) -> set[str]:
        return {n for n in names if n in {".git", ".venv", "node_modules"}}

    shutil.copytree(project_root, dest, ignore=_ignore, symlinks=False)
    return dest


def run_maven_resolution(
    project_root: Path,
    context: ProfileExecutionContext,
    consent_gate: ConsentGate,
    *,
    allow_online: bool = False,
    use_temp_workspace: bool = True,
    storage_paths: AppStoragePaths | None = None,
    timeout_seconds: float = 180.0,
    cancel_token: CancellationToken | None = None,
    redactor: SecretRedactor | None = None,
    include_effective_pom: bool = True,
) -> MavenResolutionResult:
    """Run consent-gated Maven dependency:tree (-Dverbose) and optional effective-pom.

    Offline (-o) is default. Never silently retries online on failure.
    Never modifies the original project repository when use_temp_workspace=True.
    """
    consent_gate.require_approval()
    effective_redactor = redactor or SecretRedactor()
    paths = storage_paths or resolve_app_storage_paths()

    if not context.ready_for_maven or not context.validation.effective_mvn_executable:
        return MavenResolutionResult(
            status=ObservationStatus.FAILED,
            offline_mode=not allow_online,
            used_temp_workspace=False,
            maven_version=None,
            maven_jvm_version=None,
            dependency_tree_raw="",
            effective_pom_raw="",
            commands_executed=(),
            diagnostics=(
                "Selected profile is not verified for Maven execution: "
                + ("; ".join(context.validation.errors) or "missing verified JDK/Maven"),
            ),
            evidence=(
                EvidenceRecord(
                    source=EvidenceSource.MAVEN_RESOLVED,
                    provenance=str(project_root),
                    status=ObservationStatus.FAILED,
                    limitation="Static analysis results remain available.",
                ),
            ),
        )

    mvn_exe = context.validation.effective_mvn_executable
    mvn_ver = context.validation.maven.version if context.validation.maven else None
    jvm_ver = context.runtime_distinction.maven_jvm_version
    tool_ver_label = f"Apache Maven {mvn_ver or '?'} / Java {jvm_ver or '?'}"

    temp_dir: Path | None = None
    working_dir = project_root.resolve()
    diagnostics: list[str] = [MAVEN_NON_SANDBOX_WARNING]
    commands_run: list[str] = []

    try:
        if use_temp_workspace:
            temp_dir = _copy_project_to_temp_workspace(working_dir, paths.workspaces_dir)
            working_dir = temp_dir

        common_flags = ["-B", "--no-transfer-progress"]
        if not allow_online:
            common_flags.append("-o")
        common_flags.extend(context.maven_base_args)

        # 1. Dependency tree (-Dverbose)
        tree_cmd = [mvn_exe, *common_flags, PINNED_DEPENDENCY_TREE_GOAL, "-Dverbose"]
        tree_res = run_safe_subprocess(
            tree_cmd,
            cwd=working_dir,
            env=context.subprocess_env,
            timeout_seconds=timeout_seconds,
            cancel_token=cancel_token,
            consent_gate=consent_gate,
            redactor=effective_redactor,
        )
        commands_run.append(tree_res.redacted_command)

        if tree_res.cancelled:
            diagnostics.append("Maven dependency:tree execution was cancelled by user.")
            return MavenResolutionResult(
                status=ObservationStatus.NOT_RUN,
                offline_mode=not allow_online,
                used_temp_workspace=use_temp_workspace,
                maven_version=mvn_ver,
                maven_jvm_version=jvm_ver,
                dependency_tree_raw=tree_res.stdout,
                effective_pom_raw="",
                commands_executed=tuple(commands_run),
                diagnostics=tuple(diagnostics),
                evidence=(
                    EvidenceRecord(
                        source=EvidenceSource.MAVEN_RESOLVED,
                        provenance="maven:dependency:tree",
                        status=ObservationStatus.NOT_RUN,
                        tool_version=tool_ver_label,
                        command=tree_res.redacted_command,
                        limitation="Cancelled before completion; static results retained.",
                    ),
                ),
            )

        tree_failed = tree_res.returncode != 0 or tree_res.timed_out
        if tree_failed:
            reason = (
                "Timed out while running Maven dependency:tree."
                if tree_res.timed_out
                else f"Maven dependency:tree failed with exit code {tree_res.returncode}."
            )
            if not allow_online:
                reason += (
                    " Offline mode (-o) did NOT retry online. Missing plugins/dependencies in "
                    "the local Maven repository require explicit online opt-in or local cache priming."
                )
            diagnostics.append(reason)

        effective_pom_text = ""
        epom_failed = False
        if include_effective_pom and not tree_failed:
            epom_out = working_dir / ".jae_effective_pom.xml"
            epom_cmd = [
                mvn_exe,
                *common_flags,
                PINNED_HELP_PLUGIN_GOAL,
                f"-Doutput={epom_out}",
            ]
            epom_res = run_safe_subprocess(
                epom_cmd,
                cwd=working_dir,
                env=context.subprocess_env,
                timeout_seconds=timeout_seconds,
                cancel_token=cancel_token,
                consent_gate=consent_gate,
                redactor=effective_redactor,
            )
            commands_run.append(epom_res.redacted_command)
            if epom_res.returncode == 0 and epom_out.is_file():
                effective_pom_text = effective_redactor.redact_text(
                    epom_out.read_text(encoding="utf-8", errors="replace")
                )
            else:
                epom_failed = True
                diagnostics.append(
                    f"Maven effective-pom failed (exit {epom_res.returncode}); dependency:tree output retained."
                )

        if tree_failed:
            final_status = ObservationStatus.FAILED
        elif epom_failed:
            final_status = ObservationStatus.INFERRED
        else:
            final_status = ObservationStatus.VERIFIED

        return MavenResolutionResult(
            status=final_status,
            offline_mode=not allow_online,
            used_temp_workspace=use_temp_workspace,
            maven_version=mvn_ver,
            maven_jvm_version=jvm_ver,
            dependency_tree_raw=tree_res.stdout + ("\n" + tree_res.stderr if tree_res.stderr else ""),
            effective_pom_raw=effective_pom_text,
            commands_executed=tuple(commands_run),
            diagnostics=tuple(diagnostics),
            evidence=(
                EvidenceRecord(
                    source=EvidenceSource.MAVEN_RESOLVED,
                    provenance="maven:dependency:tree",
                    status=final_status,
                    tool_version=tool_ver_label,
                    command="; ".join(commands_run),
                    limitation=(
                        "Offline Maven cache only; online repositories were not contacted."
                        if not allow_online
                        else None
                    ),
                ),
            ),
        )
    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
