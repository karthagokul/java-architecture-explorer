"""CLI entrypoint for the shared Python setup/configuration engine."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from java_architecture_explorer.setup.catalog import (
    find_catalog_artifact,
    manual_installation_instructions,
)
from java_architecture_explorer.setup.config_store import ConfigStoreError
from java_architecture_explorer.setup.environment import (
    EnvironmentReadiness,
    evaluate_environment,
    write_bootstrap_state,
)
from java_architecture_explorer.setup.installer import (
    InstallConsentRequest,
    InstallResult,
    ToolchainInstaller,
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
    """Combine Python .venv readiness with Java/Maven discovery results.

    Unverified Maven wrappers never qualify for `ready_full` status.
    """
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
            "Valid Java and Maven toolchains detected. Full static and consent-gated Maven/JDK analysis supported."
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
                f"Missing verified toolchain(s): {', '.join(missing_parts)}. "
                "Static-only analysis is ready; register local installations via --add-java / --add-maven "
                "or install them via guided setup (T04)."
            )
            if any(m.is_wrapper and not m.trusted_for_execution for m in discovery.maven_candidates) or discovery.project_wrappers:
                extra_notes.append(
                    "Unverified Maven wrappers were detected but are never executed automatically "
                    "and do not grant ready_full status."
                )
        else:
            extra_notes.append(
                "Discovered Java and Maven installations are not mutually compatible. "
                "Static-only analysis remains available."
            )

    filtered_diags = [
        d for d in env_readiness.diagnostics if "T03-T05" not in d
    ]
    updated = dataclasses.replace(
        env_readiness,
        readiness_state=new_state,
        diagnostics=tuple([*filtered_diags, *extra_notes]),
    )
    return updated, extra_notes


def _format_human_summary(
    readiness: EnvironmentReadiness,
    storage_config_file: Path,
    storage_tools_dir: Path,
    discovery: DiscoveryReport,
    profile_validations: dict[str, ToolchainCompatibilityResult],
) -> str:
    lines = [
        "=== Java Architecture Explorer — Setup Readiness Summary ===",
        f"Repository root : {readiness.repo_root}",
        f"Platform        : {readiness.os_name} ({readiness.architecture})",
        f"Python          : {readiness.python_version} ({readiness.python_executable})",
        f"Project .venv   : {'yes' if readiness.in_project_venv else 'NO'}",
        f"Lockfile SHA256 : {readiness.lockfile_sha256 or 'MISSING'}",
        f"User config     : {storage_config_file}",
        f"Managed tools   : {storage_tools_dir}",
        f"Readiness state : {readiness.readiness_state}",
        "",
        "Dependency verification:",
    ]
    for check in readiness.import_checks:
        status = "OK" if check.ok else "FAIL"
        version_part = f" ({check.version})" if check.version else ""
        error_part = f" — {check.error}" if check.error else ""
        lines.append(f"  [{status}] {check.module_name}{version_part}{error_part}")

    lines.append("")
    lines.append(f"Discovered Java installations ({len(discovery.java_candidates)} valid):")
    if discovery.java_candidates:
        for item in discovery.java_candidates:
            lines.append(
                f"  [{item.kind} {item.raw_version} | Java {item.major_version} | {item.source}] "
                f"{item.java_executable}"
            )
    else:
        lines.append("  (none detected)")
    for bad in discovery.invalid_java_candidates:
        lines.append(f"  [INVALID | {bad.source}] {bad.home_dir}: {'; '.join(bad.diagnostics)}")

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
        lines.append("  (none detected)")
    for bad in discovery.invalid_maven_candidates:
        lines.append(
            f"  [INVALID | {bad.source}] {bad.mvn_executable or bad.home_dir}: {'; '.join(bad.diagnostics)}"
        )

    if discovery.project_wrappers:
        lines.append("")
        lines.append("Detected project Maven wrappers (not executed automatically):")
        for wrapper in discovery.project_wrappers:
            ver_label = wrapper.wrapper_properties_version or "unknown version"
            lines.append(f"  [WRAPPER {ver_label}] {wrapper.mvn_executable}")

    if profile_validations:
        lines.append("")
        lines.append("Configured profiles & effective executables:")
        for prof_name, res in sorted(profile_validations.items()):
            lines.append(ToolchainManager.format_effective_executables(prof_name, res))

    if readiness.diagnostics:
        lines.append("")
        lines.append("Notes / Diagnostics:")
        for note in readiness.diagnostics:
            lines.append(f"  - {note}")

    lines.append("")
    lines.append("Next commands:")
    lines.append(f"  Launch app : {readiness.next_commands['run']}")
    lines.append(f"  Run tests  : {readiness.next_commands['test']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Create argument parser for the shared setup engine."""
    parser = argparse.ArgumentParser(
        prog="python -m java_architecture_explorer.setup",
        description="Shared setup, toolchain discovery, and readiness engine for Java Architecture Explorer.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="Path to the Java Architecture Explorer repository root.",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="Optional Java/Maven project root to inspect for Maven wrappers (without executing them).",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        help="Override per-user configuration directory.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override per-user data/tools directory.",
    )
    parser.add_argument(
        "--add-java",
        action="append",
        default=[],
        help="Validate and register a manual Java/JDK folder or executable.",
    )
    parser.add_argument(
        "--add-maven",
        action="append",
        default=[],
        help="Validate and register a manual Maven folder, executable, or wrapper (without executing wrappers).",
    )
    parser.add_argument(
        "--search-dir",
        action="append",
        default=[],
        help="Additional bounded directory to scan for JDK/Maven installations (depth <= 2).",
    )
    parser.add_argument(
        "--add-search-dir",
        action="append",
        default=[],
        help="Persist an additional bounded discovery directory into per-user config.",
    )
    parser.add_argument(
        "--list-catalog",
        action="store_true",
        help="List supported portable JDK/Maven catalog entries for this platform.",
    )
    parser.add_argument(
        "--install-artifact",
        action="append",
        default=[],
        help="Install a supported catalog artifact ID into per-user tools dir (requires consent or --yes).",
    )
    parser.add_argument(
        "--local-archive",
        type=Path,
        default=None,
        help="Optional local pre-downloaded archive path for offline --install-artifact.",
    )
    parser.add_argument(
        "--expected-checksum",
        type=str,
        default=None,
        help="Optional expected SHA-256/SHA-512 checksum for offline --install-artifact verification.",
    )
    parser.add_argument(
        "--auto-configure-profiles",
        action="store_true",
        help="Automatically create or refresh Java 8 and Java 21 profiles from verified toolchains.",
    )
    parser.add_argument(
        "--no-standard-locations",
        action="store_true",
        help="Skip scanning standard OS JDK/Maven installation directories.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Operate strictly offline without network requests.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Non-interactive mode (consent already granted).",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON readiness and discovery output.",
    )
    parser.add_argument(
        "--no-write-state",
        action="store_true",
        help="Do not update .venv/.jae_bootstrap_state.json.",
    )
    return parser


def _cli_consent_prompt(assume_yes: bool) -> Any:
    def _ask(req: InstallConsentRequest) -> bool:
        if assume_yes:
            return True
        print("\n=== Toolchain Installation Approval ===")
        print(f"  Distribution : {req.artifact.distribution}")
        print(f"  Version      : {req.artifact.version}")
        print(f"  License      : {req.artifact.license_name}")
        print(f"  Source       : {req.source_location}")
        print(f"  Destination  : {req.destination_dir}")
        print(f"  Est. size    : ~{req.estimated_size_mb:.1f} MiB")
        print("  Global PATH  : NOT modified (per-user managed directory only)")
        if not sys.stdin.isatty():
            return False
        reply = input("Approve download/installation? [y/N]: ").strip().lower()
        return reply in {"y", "yes"}

    return _ask


def main(argv: list[str] | None = None) -> int:
    """Run the shared setup engine and return 0 when ready or non-zero on failure/blocked."""
    parser = build_parser()
    args = parser.parse_args(argv)

    storage = resolve_app_storage_paths(
        config_dir_override=args.config_dir,
        data_dir_override=args.data_dir,
    )
    manager = ToolchainManager(storage_paths=storage)
    installer = ToolchainInstaller(manager)

    if args.list_catalog:
        catalog = installer.available_catalog()
        if args.as_json:
            print(json.dumps([dataclasses.asdict(c) for c in catalog], indent=2))
        else:
            print("Supported portable toolchain catalog for this platform:")
            for item in catalog:
                print(
                    f"  - {item.artifact_id}: {item.distribution} {item.version} "
                    f"({item.license_name}, ~{item.estimated_size_mb:.1f} MiB)"
                )
            print("")
            print(manual_installation_instructions(installer.system_name))
        return 0

    registration_errors: list[str] = []
    install_results: list[InstallResult] = []
    try:
        for artifact_id in args.install_artifact:
            artifact = find_catalog_artifact(artifact_id, installer.available_catalog())
            if artifact is None:
                registration_errors.append(
                    f"--install-artifact '{artifact_id}': unknown or unsupported artifact for "
                    f"{installer.system_name}/{installer.architecture}."
                )
                continue
            res_inst = installer.install_artifact(
                artifact,
                consent_callback=_cli_consent_prompt(args.yes),
                local_archive_path=args.local_archive,
                expected_checksum_override=args.expected_checksum,
                offline=args.offline,
            )
            install_results.append(res_inst)
            if res_inst.status == "failed":
                registration_errors.append(
                    f"--install-artifact '{artifact_id}': {'; '.join(res_inst.diagnostics)}"
                )

        for raw_java in args.add_java:
            res = manager.select_manual_java(raw_java, persist=True)
            if not res.valid:
                registration_errors.append(f"--add-java '{raw_java}': {'; '.join(res.diagnostics)}")

        for raw_maven in args.add_maven:
            res = manager.select_manual_maven(raw_maven, persist=True, allow_execute_wrapper=False)
            if not res.valid:
                registration_errors.append(f"--add-maven '{raw_maven}': {'; '.join(res.diagnostics)}")

        for raw_dir in args.add_search_dir:
            dir_path = Path(raw_dir).expanduser()
            if not dir_path.is_dir():
                registration_errors.append(
                    f"--add-search-dir '{raw_dir}': directory does not exist."
                )
            else:
                manager.add_discovery_dir(dir_path)

        if args.auto_configure_profiles or any(
            r.status in {"installed", "already_installed"} for r in install_results
        ):
            installer.auto_configure_profiles(
                include_standard_locations=not args.no_standard_locations
            )

        env_readiness = evaluate_environment(args.repo_root)
        discovery = manager.discover(
            project_root=args.project_root,
            extra_search_dirs=args.search_dir,
            include_standard_locations=not args.no_standard_locations,
        )

        cfg = manager.load_config()
    except ConfigStoreError as exc:
        if args.as_json:
            print(json.dumps({"error": str(exc), "config_file": str(storage.config_file)}, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 3
    profile_validations: dict[str, ToolchainCompatibilityResult] = {
        name: manager.validate_profile(profile, run_live_maven_check=True)
        for name, profile in cfg.profiles.items()
    }

    final_readiness, _ = _compute_overall_readiness(env_readiness, discovery, profile_validations)

    if (
        final_readiness.readiness_state != "blocked"
        and final_readiness.in_project_venv
        and not args.no_write_state
    ):
        write_bootstrap_state(args.repo_root, final_readiness)

    if args.as_json:
        payload: dict[str, Any] = final_readiness.to_dict()
        payload["storage"] = {
            "config_dir": str(storage.config_dir),
            "config_file": str(storage.config_file),
            "tools_dir": str(storage.tools_dir),
        }
        payload["toolchains"] = discovery.to_dict()
        payload["profiles"] = {
            name: res.to_dict() for name, res in sorted(profile_validations.items())
        }
        if registration_errors:
            payload["registration_errors"] = registration_errors
        print(json.dumps(payload, indent=2))
    else:
        print(
            _format_human_summary(
                final_readiness,
                storage.config_file,
                storage.tools_dir,
                discovery,
                profile_validations,
            )
        )
        if registration_errors:
            print("\nManual registration errors:", file=sys.stderr)
            for err in registration_errors:
                print(f"  - {err}", file=sys.stderr)

    if registration_errors:
        return 3
    return 0 if final_readiness.readiness_state != "blocked" else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
