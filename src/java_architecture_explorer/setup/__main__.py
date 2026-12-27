"""Allow running the shared setup engine via `python -m java_architecture_explorer.setup`."""

from __future__ import annotations

import sys

from java_architecture_explorer.setup.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
