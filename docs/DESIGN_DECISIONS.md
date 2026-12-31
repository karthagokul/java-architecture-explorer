# Design Decisions (`v2.0.0`)

1. **CLI-Only + Single Standalone HTML Report:** Removed the v1.0 PySide6 desktop GUI and bundled Cytoscape.js assets so the tool deploys effortlessly in closed, air-gapped environments as Python 3.10+ plus source files.
2. **Zero Third-Party Python Dependencies:** Replaced `PySide6`, `networkx`, `defusedxml`, and `pytest` with Python's standard library (`argparse`, `xml.parsers.expat` + `xml.etree.ElementTree`, custom `SimpleDiGraph`, inline SVG, and `unittest`).
3. **Strict Offline Operation:** Removed all download/installer code. Local Java and Maven installations are discovered read-only or passed explicitly via CLI flags.
4. **Concept & Evidence Separation:** Java compiler settings, Maven dependency scopes, Java/Maven tool installations, and application servers (e.g., optional WebLogic descriptors) are presented separately. Missing or skipped checks are labeled explicitly rather than reported as passing.
5. **Security & Read-Only Guarantees:** Analyzed projects are never modified; Maven wrappers and plugins are never executed without explicit approval (`--approve-maven` / `--approve-jdk-checks`); HTML/SVG outputs are strictly escaped under `Content-Security-Policy: default-src 'none'`; secrets and user-home paths are redacted.
