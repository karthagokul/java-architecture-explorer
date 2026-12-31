"""Command-line interface for Java Architecture Explorer (Python standard library only)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from java_architecture_explorer import __version__
from java_architecture_explorer.pipeline import run_analysis
from java_architecture_explorer.reporting.exporters import (
    export_csv_dependencies,
    export_json_report,
)
from java_architecture_explorer.reporting.html_report import write_standalone_html_report
from java_architecture_explorer.setup import cli as setup_cli
from java_architecture_explorer.setup.paths import resolve_app_storage_paths
from java_architecture_explorer.storage.snapshot_store import SnapshotStore

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_PARTIAL = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m java_architecture_explorer",
        description=(
            "Offline, read-only Java/Maven architecture analyzer (Python standard library only). "
            "Generates a complete self-contained HTML report."
        ),
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print analyzer version and exit.",
    )

    subparsers = parser.add_subparsers(dest="command")

    # Subcommand: analyze
    analyze_p = subparsers.add_parser(
        "analyze",
        help="Analyze a Java/Maven project folder and generate a standalone HTML report.",
    )
    analyze_p.add_argument(
        "project_root",
        type=Path,
        help="Path to the Java/Maven project folder to analyze (read-only).",
    )
    analyze_p.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Destination HTML report file path (default: ./<project-name>-architecture-report.html).",
    )
    analyze_p.add_argument(
        "-p",
        "--profile",
        type=str,
        default="static-only",
        help="Optional analysis profile label (e.g. java8, java21, 'Java 8', 'Java 21').",
    )
    analyze_p.add_argument(
        "--maven-profiles",
        type=str,
        default="",
        help="Optional comma-separated active Maven POM profiles (e.g. dev,weblogic).",
    )
    analyze_p.add_argument(
        "--approve-maven",
        action="store_true",
        help=(
            "Explicitly approve running local Maven (dependency:tree -Dverbose and effective-pom). "
            "Uses offline mode (-o) by default. Without this flag, Maven is never executed."
        ),
    )
    analyze_p.add_argument(
        "--maven-online",
        action="store_true",
        help="Allow Maven to access repositories online (only effective with --approve-maven).",
    )
    analyze_p.add_argument(
        "--approve-jdk-checks",
        action="store_true",
        help="Explicitly approve running local jdeps/jdeprscan on discovered or supplied archives.",
    )
    analyze_p.add_argument(
        "--java-home",
        type=Path,
        default=None,
        help="Optional explicit JDK directory or java executable for approved checks.",
    )
    analyze_p.add_argument(
        "--maven-path",
        type=Path,
        default=None,
        help="Optional explicit Maven directory or mvn executable for approved checks.",
    )
    analyze_p.add_argument(
        "--artifacts",
        action="append",
        type=Path,
        default=[],
        help="Optional additional JAR/WAR/EAR file or directory to inspect (repeatable).",
    )
    analyze_p.add_argument(
        "--server-inventory",
        action="append",
        type=Path,
        default=[],
        help="Optional server library inventory file (read-only, repeatable).",
    )
    analyze_p.add_argument(
        "--runtime-log",
        action="append",
        type=Path,
        default=[],
        help="Optional JVM or application-server runtime/classloading log file (read-only, repeatable).",
    )
    analyze_p.add_argument(
        "--json-output",
        type=Path,
        default=None,
        help="Optional path to also write a redacted portable JSON report.",
    )
    analyze_p.add_argument(
        "--csv-output",
        type=Path,
        default=None,
        help="Optional path to also write a formula-safe UTF-8-SIG dependency CSV.",
    )
    analyze_p.add_argument(
        "--save-snapshot",
        action="store_true",
        help="Persist a normalized analysis snapshot in local SQLite storage.",
    )
    analyze_p.add_argument(
        "--timeout",
        type=float,
        default=120.0,
        help="Timeout in seconds for approved external Java/Maven commands (default: 120).",
    )
    analyze_p.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        help="Override per-user configuration directory.",
    )
    analyze_p.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override per-user data directory.",
    )
    analyze_p.add_argument(
        "--no-standard-locations",
        action="store_true",
        help="Skip scanning standard OS directories for optional local JDK/Maven tools.",
    )
    analyze_p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print detailed step-by-step progress and diagnostics.",
    )

    # Subcommand: doctor (check Python, Java, Maven without modifying anything)
    doctor_p = subparsers.add_parser(
        "doctor",
        help="Inspect local Python, Java, and Maven availability without modifying anything.",
    )
    doctor_p.add_argument("--json", action="store_true", dest="as_json")
    doctor_p.add_argument("--no-standard-locations", action="store_true")
    doctor_p.add_argument("--config-dir", type=Path, default=None)
    doctor_p.add_argument("--data-dir", type=Path, default=None)

    return parser


def _is_inside_dir(candidate: Path, root: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _run_analyze(args: argparse.Namespace) -> int:
    project_root: Path = args.project_root.expanduser()
    if not project_root.exists() or not project_root.is_dir():
        print(
            f"ERROR: Project folder does not exist or is not a directory: '{project_root}'",
            file=sys.stderr,
        )
        return EXIT_FAILURE

    resolved_root = project_root.resolve()
    output_path: Path = (
        args.output.expanduser().resolve()
        if args.output is not None
        else (Path.cwd() / f"{resolved_root.name}-architecture-report.html").resolve()
    )

    if _is_inside_dir(output_path, resolved_root):
        print(
            f"WARNING: Output path '{output_path}' is inside the analyzed project folder. "
            "Prefer writing reports outside the source repository to keep it strictly untouched.",
            file=sys.stderr,
        )

    active_maven_profiles = tuple(
        p.strip() for p in (args.maven_profiles or "").split(",") if p.strip()
    )

    storage = resolve_app_storage_paths(
        config_dir_override=args.config_dir,
        data_dir_override=args.data_dir,
    )

    def _progress(msg: str) -> None:
        if args.verbose:
            print(f"[analyze] {msg}")

    try:
        result = run_analysis(
            resolved_root,
            profile=args.profile,
            active_maven_profiles=active_maven_profiles,
            approve_maven=bool(args.approve_maven),
            maven_online=bool(args.maven_online),
            approve_jdk_checks=bool(args.approve_jdk_checks),
            java_home=args.java_home,
            maven_path=args.maven_path,
            extra_artifact_paths=tuple(args.artifacts),
            server_inventory_paths=tuple(args.server_inventory),
            runtime_log_paths=tuple(args.runtime_log),
            timeout_seconds=float(args.timeout),
            storage_paths=storage,
            include_standard_locations=not args.no_standard_locations,
            on_progress=_progress,
        )

        written_html = write_standalone_html_report(result, output_path)

        if args.json_output is not None:
            export_json_report(
                result.snapshot,
                args.json_output.expanduser().resolve(),
                redactor=result.redactor,
            )
        if args.csv_output is not None:
            export_csv_dependencies(
                result.snapshot,
                args.csv_output.expanduser().resolve(),
                redactor=result.redactor,
            )
        if args.save_snapshot:
            store = SnapshotStore(storage_paths=storage)
            store.save_snapshot(result.snapshot)
            if args.verbose:
                print(f"[analyze] Saved snapshot {result.snapshot.snapshot_id} to {store.db_path}")

    except Exception as exc:
        print(f"ERROR: Analysis failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    s = result.summary
    print(f"Java Architecture Explorer v{__version__} — Analysis Complete")
    print(f"  Project      : {s.project_name}")
    print(f"  Profile      : {s.profile_label}")
    print(f"  Status       : {s.overall_status} ({s.status_reason})")
    print(
        f"  Totals       : {s.module_count} modules, {s.dependency_count} dependencies, "
        f"{s.total_artifact_count} artifacts, {s.java_file_count} Java files, "
        f"{s.duplicate_class_count} duplicate classes"
    )
    print(f"  Compiler     : {s.compiler_source_target}")
    print(f"  HTML Report  : {written_html}")

    if result.partial_reasons:
        print("  Partial Notes:")
        for note in result.partial_reasons:
            print(f"    - {note}")
        return EXIT_PARTIAL

    return EXIT_SUCCESS


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.version:
        print(f"Java Architecture Explorer {__version__}")
        return EXIT_SUCCESS

    if args.command == "analyze":
        return _run_analyze(args)

    if args.command == "doctor":
        setup_args: list[str] = ["--repo-root", str(Path(__file__).resolve().parents[2])]
        if args.as_json:
            setup_args.append("--json")
        if args.no_standard_locations:
            setup_args.append("--no-standard-locations")
        if args.config_dir is not None:
            setup_args.extend(["--config-dir", str(args.config_dir)])
        if args.data_dir is not None:
            setup_args.extend(["--data-dir", str(args.data_dir)])
        return setup_cli.main(setup_args)

    parser.print_help()
    return EXIT_FAILURE


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
