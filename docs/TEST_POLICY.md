# Test Policy (`v2.0.0`)

All tests use Python's built-in **`unittest`** framework with zero third-party test packages.

## Running Tests

- **Windows:** `.\scripts\test.ps1` (invokes `python -m unittest discover -s tests -p "test_*.py" -v`)
- **Linux:** `bash scripts/test.sh` (invokes `python3 -m unittest discover -s tests -p "test_*.py" -v`)

## Test Modules

- `tests/unit/test_core_safety_and_xml.py` — Stdlib Expat XML safety (XXE, billion laughs, malformed, oversize), redaction, consent-gated bounded subprocesses, read-only directory hashes.
- `tests/unit/test_maven_poms_and_graph.py` — Multi-module Maven discovery, parent POMs, BOMs, compile/runtime/provided/test scopes, compiler source/target/release, unresolved properties, stdlib `SimpleDiGraph`, conflict/mediation analysis.
- `tests/unit/test_archives_bytecode_integrations.py` — JAR/WAR/EAR inspection, bytecode versions (`52`/`65`), multi-release JARs, duplicate-class grouping by severity and library, malformed/corrupt/traversal/zip-bomb archives, integration evidence, optional WebLogic descriptors, runtime logs.
- `tests/unit/test_toolchains_and_profiles.py` — Local Java/Maven validation, non-executing wrappers, isolated Java 8/21 profile switching, JDK/Maven consent gates, stdlib environment checks.
- `tests/integration/test_cli_and_html_report.py` — End-to-end CLI execution, exit codes (`0`/`2`/`1`), standalone offline HTML & inline SVG verification, XSS escaping, spaces/Unicode paths, invalid XML & corrupt JAR resilience, source immutability, SQLite snapshots & CSV/JSON exports, repository zero-dependency hygiene.

## Cross-Platform Honesty Rule

Only report test runs that were actually executed on that OS. On Windows, Linux `.sh` scripts are verified for LF line endings and non-downloading content contracts, while live Linux execution is reported as requiring a Linux host.
