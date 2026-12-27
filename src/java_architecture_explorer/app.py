"""Application entrypoint for Java Architecture Explorer.

The full PySide6 desktop shell and first-run wizard are implemented in T06.
"""

from __future__ import annotations

import sys

from java_architecture_explorer import __version__


def main(argv: list[str] | None = None) -> int:
    """Placeholder entrypoint established in T01."""
    _ = argv
    print(f"Java Architecture Explorer {__version__} (desktop shell pending T06)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
