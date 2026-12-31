"""CLI entrypoint for inspecting local Python, Java, and Maven toolchains (offline, no downloads)."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from java_architecture_explorer.setup.config_store import ConfigStoreError
from java_architecture_explorer.setup.environment import (
    EnvironmentReadiness,
    evaluate_environment,
)
from java_architecture_explorer.setup.manager import ToolchainManager
from java_architecture_explorer.setup.paths import resolve_app_storage_paths
from java_architecture_explorer.setup.toolchains import (
    DiscoveryReport,
    ToolchainCompatibilityResult,
    validate_toolchain_combination,
)


def _compute_overall_readiness(
    env_readiness: EnvironmentReadiness,
    discovery: DiscoveryReport,
    profile_validations: dict[str, ToolchainCompatibilityResult],
) -> tuple[EnvironmentReadiness, list[str]]:
    """Combine Python runtime readiness with discovered local Java/Maven toolchains."""
    if env_readiness.readiness_state == "blocked":
        return env_readiness, []

    extra_notes: list[str] = []
    has_verified_profile = any(
        res.compatible and res.verified_for_execution for res in profile_validations.values()
    )
    has_verified_discovered = False
    verified_mavens = [
        m
        for m in discovery.maven_candidates
        if not (m.is_wrapper and not m.trusted_for_execution) and m.version is not None
    ]

    if not has_verified_profile and discovery.java_candidates and verified_mavens:
        for java_cand in discovery.java_candidates:
            for maven_cand in verified_mavens:
                combo = validate_toolchain_combination(
                    java=java_cand,
                    maven=maven_cand,
                    run_live_maven_check=False,
                )
                if combo.compatible and combo.verified_for_execution:
                    has_verified_discovered = True
                    break
            if has_verified_discovered:
                break

    if has_verified_profile or has_verified_discovered:
        new_state = "ready_full"
        extra_notes.append(
            "Valid local Java and Maven toolchains detected. Static and approved Maven/JDK checks are supported."
        )
    else:
        new_state = "ready_static_only"
        missing_parts: list[str] = []
        if not discovery.java_candidates:
            missing_parts.append("Java/JDK")
        if not verified_mavens:
            missing_parts.append("Apache Maven")
        if missing_parts:
            extra_notes.append(
                f"Optional toolchain(s) not detected: {', '.join(missing_parts)}. "
                "Static analysis works without Java or Maven; pass --java-home / --maven-path or register local folders if needed."
            )
            if any(m.is_wrapper and not m.trusted_for_execution for m in discovery.maven_candidates) or discovery.project_wrappers:
                extra_notes.append(
                    "Unverified Maven wrappers were detected but are never executed automatically "
                    "and do not grant ready_full status."
                )
        else:
            extra_notes.append(
                "Discovered Java and Maven installations are not mutually compatible. "
                "Static analysis remains available."
            )

    updated = dataclasses.replace(
        env_readiness,
        readiness_state=new_state,
        diagnostics=tuple([*env_readiness.diagnostics, *extra_notes]),
    )
    return updated, extra_notes


def _format_human_summary(
    readiness: EnvironmentReadiness,
    storage_config_file: Path,
    discovery: DiscoveryReport,
    profile_validations: dict[str, ToolchainCompatibilityResult],
) -> str:
    lines = [
        "=== Java Architecture Explorer — Local Environment & Toolchain Check ===",
        f"Platform        : {readiness.os_name} ({readiness.architecture})",
        f"Python          : {readiness.python_version} ({readiness.python_executable})",
        f"User config     : {storage_config_file}",
        f"Readiness state : {readiness.readiness_state}",
        "",
        f"Discovered Java installations ({len(discovery.java_candidates)} valid):",
    ]
    if discovery.java_candidates:
        for item in discovery.java_candidates:
            lines.append(
                f"  [{item.kind} {item.raw_version} | Java {item.major_version} | {item.source}] "
                f"{item.java_executable}"
            )
    else:
        lines.append("  (none detected — static analysis does not require Java)")

    lines.append("")
    lines.append(f"Discovered Maven installations ({len(discovery.maven_candidates)} valid):")
    if discovery.maven_candidates:
        for item in discovery.maven_candidates:
            if item.is_wrapper:
                ver_label = item.wrapper_properties_version or "unverified"
                lines.append(
                    f"  [WRAPPER {ver_label} | NOT EXECUTED | {item.source}] {item.mvn_executable}"
                )
            else:
                jvm_label = f"JVM {item.effective_java_version}" if item.effective_java_version else "JVM unknown"
                lines.append(
                    f"  [Maven {item.version} | {jvm_label} | {item.source}] {item.mvn_executable}"
                )
    else:
        lines.append("  (none detected — static analysis does not require Maven)")

    if profile_validations:
        lines.append("")
        lines.append("Configured profiles & effective executables:")
        for prof_name, res in sorted(profile_validations.items()):
            lines.append(ToolchainManager.format_effective_executables(prof_name, res))

    if readiness.diagnostics:
        lines.append("")
        lines.append("Notes:")
        for note in readiness.diagnostics:
            lines.append(f"  - {note}")

    lines.append("")
    lines.append("Example commands:")
    lines.append(f"  Analyze : {readiness.next_commands['analyze']}")
    lines.append(f"  Tests   : {readiness.next_commands['test']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m java_architecture_explorer.setup",
        description="Offline local Python/Java/Maven toolchain discovery and profile configuration.",
    )
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--project-root", type=Path, default=None)
    parser.add_argument("--config-dir", type=Path, default=None)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--add-java", action="append", default=[])
    parser.add_argument("--add-maven", action="append", default=[])
    parser.add_argument("--search-dir", action="append", default=[])
    parser.add_argument("--add-search-dir", action="append", default=[])
    parser.add_argument("--no-standard-locations", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    env_readiness = evaluate_environment(args.repo_root)
    storage_paths = resolve_app_storage_paths(
        config_dir_override=args.config_dir,
        data_dir_override=args.data_dir,
    )
    manager = ToolchainManager(storage_paths=storage_paths)

    registration_errors: list[str] = []
    for search_dir in args.add_search_dir:
        try:
            manager.add_discovery_dir(search_dir)
        except Exception as exc:
            registration_errors.append(f"Failed to register discovery dir '{search_dir}': {exc}")

    for java_path in args.add_java:
        res = manager.select_manual_java(java_path, persist=True)
        if not res.valid:
            registration_errors.append(
                f"Manual Java path rejected ('{java_path}'): {'; '.join(res.diagnostics)}"
            )

    for maven_path in args.add_maven:
        res = manager.select_manual_maven(maven_path, persist=True, allow_execute_wrapper=False)
        if not res.valid:
            registration_errors.append(
                f"Manual Maven path rejected ('{maven_path}'): {'; '.join(res.diagnostics)}"
            )

    try:
        cfg = manager.load_config()
    except ConfigStoreError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    discovery = manager.discover(
        project_root=args.project_root,
        extra_search_dirs=args.search_dir,
        include_standard_locations=not args.no_standard_locations,
    )

    profile_validations: dict[str, ToolchainCompatibilityResult] = {
        pname: manager.validate_profile(prof, run_live_maven_check=False)
        for pname, prof in cfg.profiles.items()
    }

    final_readiness, _ = _compute_overall_readiness(env_readiness, discovery, profile_validations)
    if registration_errors:
        final_readiness = dataclasses.replace(
            final_readiness,
            diagnostics=tuple([*final_readiness.diagnostics, *registration_errors]),
        )

    if args.as_json:
        payload: dict[str, Any] = final_readiness.to_dict()
        payload["storage_paths"] = {
            "config_dir": str(storage_paths.config_dir),
            "config_file": str(storage_paths.config_file),
            "data_dir": str(storage_paths.data_dir),
        }
        payload["toolchains"] = discovery.to_dict()
        payload["profiles"] = {
            name: res.to_dict() for name, res in sorted(profile_validations.items())
        }
        print(json.dumps(payload, indent=2))
    else:
        print(
            _format_human_summary(
                final_readiness,
                storage_paths.config_file,
                discovery,
                profile_validations,
            )
        )

    if registration_errors or final_readiness.readiness_state == "blocked":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
