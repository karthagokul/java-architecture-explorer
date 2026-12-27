"""Application entrypoint for Java Architecture Explorer desktop GUI (T06)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from java_architecture_explorer import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="java-architecture-explorer",
        description="Java Architecture Explorer — read-only Java/Maven desktop analyzer.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print application version and exit.",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Instantiate the PySide6 desktop shell offscreen, verify readiness, and exit.",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="Optional initial Java/Maven project root to prefill.",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        help="Override per-user config directory.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override per-user data/tools directory.",
    )
    parser.add_argument(
        "--no-standard-locations",
        action="store_true",
        help="Skip scanning standard OS JDK/Maven directories during launch.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Launch the PySide6 desktop application or run a headless launch smoke test."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.version:
        print(f"Java Architecture Explorer {__version__}")
        return 0

    if args.smoke_test and not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication

    from java_architecture_explorer.setup.paths import resolve_app_storage_paths
    from java_architecture_explorer.ui.main_window import MainWindow
    from java_architecture_explorer.ui.theme import apply_light_theme

    if QApplication.instance() is None:
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    apply_light_theme(app)
    storage = resolve_app_storage_paths(
        config_dir_override=args.config_dir,
        data_dir_override=args.data_dir,
    )
    window = MainWindow(
        storage_paths=storage,
        include_standard_locations=not args.no_standard_locations,
    )
    if args.project_root is not None:
        window.set_project_root(args.project_root)

    if args.smoke_test:
        print(
            f"Java Architecture Explorer {__version__} smoke-test OK "
            f"(readiness={window.current_readiness_state})"
        )
        window.close()
        return 0

    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
