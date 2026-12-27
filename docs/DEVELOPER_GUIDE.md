# Developer Guide — Java Architecture Explorer

## Architecture Overview

- `src/java_architecture_explorer/setup/`: Environment verification, per-user storage paths, cross-platform JDK/Maven discovery, checksum-verified portable installer (`catalog.py`, `installer.py`), machine-local `ProfileConfigStore`, and isolated `ProfileSwitchManager`.
- `src/java_architecture_explorer/core/`: Typed `EvidenceRecord` / `Observation` contract, `SecretRedactor`, `defusedxml`-based `xml_safe`, consent-gated cancellable `run_safe_subprocess`, and per-user `AnalysisRunLogger`.
- `src/java_architecture_explorer/analyzers/`: Read-only project discovery, POM/inheritance parser, consent-gated Maven resolver, build config inventory, JAR/WAR/EAR & bytecode (52/65) + multi-release duplicate inspector, syntax-aware Java source scanner, integration technology scanner, `jdeps`/`jdeprscan` compatibility adapters, Java 8/21 workflow, WebLogic descriptor parser, and runtime evidence importer.
- `src/java_architecture_explorer/graph/`: NetworkX declared dependency graph and Maven `-Dverbose` transitive path/conflict mediation engine.
- `src/java_architecture_explorer/storage/`: Atomic SQLite `SnapshotStore` with schema migrations (`v1 → v2`) and coverage-aware `compare_snapshots`.
- `src/java_architecture_explorer/reporting/`: Offline CSP-locked HTML, versioned JSON (`1.0`), and formula-safe UTF-8-SIG CSV exporters.
- `src/java_architecture_explorer/ui/`: PySide6 `MainWindow`, first-run setup wizard, `ProjectExplorerWidget`, and locally bundled Cytoscape.js `GraphExplorerWidget`.

## Running Tests

Always run tests via the project-local `.venv` scripts:
- Windows: `.\scripts\test.ps1 -v`
- Linux: `bash scripts/test.sh -v`

## Engineering Invariants

1. Zero global third-party Python dependencies; pin every dependency in `requirements.lock`.
2. Zero network requests or CDN calls during core analysis or graph rendering.
3. Zero mutation of analyzed repositories (verified via SHA-256 directory manifests).
4. Zero CI/CD pipelines, Dockerfiles, cloud services, telemetry, or external AI dependencies.
