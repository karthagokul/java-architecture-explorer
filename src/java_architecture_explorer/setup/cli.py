"""CLI entrypoint for the shared Python setup/configuration engine."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from java_architecture_explorer.setup.environment import (
    EnvironmentReadiness,
    evaluate_environment,
    write_bootstrap_state,
)


def _format_human_summary(readiness: EnvironmentReadiness) -> str:
    lines = [
        "=== Java Architecture Explorer — Setup Readiness Summary ===",
        f"Repository root : {readiness.repo_root}",
        f"Platform        : {readiness.os_name} ({readiness.architecture})",
        f"Python          : {readiness.python_version} ({readiness.python_executable})",
        f"Project .venv   : {'yes' if readiness.in_project_venv else 'NO'}",
        f"Lockfile SHA256 : {readiness.lockfile_sha256 or 'MISSING'}",
        f"Readiness state : {readiness.readiness_state}",
        "",
        "Dependency verification:",
    ]
    for check in readiness.import_checks:
        status = "OK" if check.ok else "FAIL"
        version_part = f" ({check.version})" if check.version else ""
        error_part = f" — {check.error}" if check.error else ""
        lines.append(f"  [{status}] {check.module_name}{version_part}{error_part}")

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
        description="Shared setup and environment verification engine for Java Architecture Explorer.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="Path to the Java Architecture Explorer repository root.",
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
        help="Emit machine-readable JSON readiness output.",
    )
    parser.add_argument(
        "--no-write-state",
        action="store_true",
        help="Do not update .venv/.jae_bootstrap_state.json.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the shared setup engine and return 0 when ready or 2 when blocked."""
    parser = build_parser()
    args = parser.parse_args(argv)

    readiness = evaluate_environment(args.repo_root)

    if readiness.readiness_state != "blocked" and readiness.in_project_venv and not args.no_write_state:
        write_bootstrap_state(args.repo_root, readiness)

    if args.as_json:
        print(json.dumps(readiness.to_dict(), indent=2))
    else:
        print(_format_human_summary(readiness))

    return 0 if readiness.readiness_state != "blocked" else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
