# Developer Guide — Java Architecture Explorer (`v2.0.0`)

## Package Layout (`src/java_architecture_explorer/`)

- `__main__.py`, `cli.py` — `argparse` CLI (`analyze`, `doctor`, `--version`) and exit codes (`0`, `2`, `1`).
- `pipeline.py` — Unified read-only analysis orchestrator and severity/library duplicate-class grouping.
- `core/` — Pure-stdlib Expat-guarded XML parser (`xml_safe.py`), secret redactor (`redaction.py`), consent-gated bounded subprocess runner (`subprocess_runner.py`), evidence contract (`evidence.py`), and externalized run logs (`logging_utils.py`).
- `analyzers/` — Maven project/module discovery, POM inheritance parser, compiler/build inventory, read-only `zipfile` archive inspector, bytecode & duplicate-class detector, Java source scanner, integration technology scanner, optional WebLogic descriptor inspector, optional runtime log importer, and optional consent-gated Maven/JDK adapters.
- `graph/` — Pure-stdlib `SimpleDiGraph`, declared dependency graph, and Maven-resolved conflict/path analyzer.
- `setup/` — Offline local Python/Java/Maven discovery, validation, and isolated profile switching (no downloads).
- `storage/` — Optional atomic SQLite snapshot store (`v1 → v2` migration) and coverage-aware comparator.
- `reporting/` — Inline SVG module relationship diagram (`svg_diagram.py`), 11-section standalone offline HTML report (`html_report.py`), and JSON/CSV exporters (`exporters.py`).

## Engineering Invariants

1. **Python standard library only:** `pyproject.toml` declares `dependencies = []`. Never add third-party runtime or test dependencies.
2. **Strict read-only behavior:** Never write inside an analyzed project folder or mutate global `PATH`/`JAVA_HOME`/`MAVEN_HOME`.
3. **Zero network downloads:** Never download packages, JDKs, Maven, or remote web assets.
4. **Honest evidence separation:** Keep declared POM data, Maven-resolved trees, observed archive contents, static inferences, and runtime logs distinct; never convert missing evidence into a pass.
5. **Security:** Parse all XML through `core/xml_safe.py` (DTD/XXE/entity expansion forbidden), escape all HTML/SVG output, and redact secrets/credentials before writing reports or logs.

## Running Tests

```powershell
# Windows
.\scripts\test.ps1

# Linux
bash scripts/test.sh
```
