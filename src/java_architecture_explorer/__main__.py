"""Package entrypoint enabling `python -m java_architecture_explorer ...`."""

from __future__ import annotations

import sys

from java_architecture_explorer.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
