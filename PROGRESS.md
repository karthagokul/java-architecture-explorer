# Implementation Progress Log

Execution and verification record for [Java_Architecture_Explorer_Project_Plan.md](Java_Architecture_Explorer_Project_Plan.md).

## v2.0.0 — CLI-Only & Python Standard Library Simplification (`C01 → C10`)

| Task ID | Title | Priority | Status |
|---|---|---|---|
| C01 | Remove desktop GUI (`PySide6`), bundled JS assets, download installer, and third-party deps | P0 | **DONE** |
| C02 | Replace `defusedxml` with Expat-guarded stdlib XML parser (`core/xml_safe.py`) | P0 | **DONE** |
| C03 | Replace `networkx` with pure-stdlib `SimpleDiGraph` (`graph/simple_graph.py`) | P0 | **DONE** |
| C04 | Build unified read-only analysis pipeline & severity/library duplicate grouping (`pipeline.py`) | P0 | **DONE** |
| C05 | Build inline SVG Maven module relationship diagram (`reporting/svg_diagram.py`) | P0 | **DONE** |
| C06 | Build complete 11-section self-contained offline HTML report (`reporting/html_report.py`) | P0 | **DONE** |
| C07 | Build simple CLI entrypoint (`cli.py`, `__main__.py`) with exit codes `0` / `2` / `1` | P0 | **DONE** |
| C08 | Simplify Windows (`*.ps1`) and Linux (`*.sh`) scripts without `pip install` | P0 | **DONE** |
| C09 | Migrate test suite to Python `unittest` with full CLI, HTML, SVG, safety, and Unicode/path coverage | P0 | **DONE** |
| C10 | Update project plan, README, PROGRESS, and docs; verify all tests pass | P0 | **DONE** |

### Summary of Changes (`v2.0.0`)

- **Removed desktop GUI & third-party packages:**
  - Deleted `src/java_architecture_explorer/ui/`, `src/java_architecture_explorer/assets/` (`cytoscape.min.js`), `src/java_architecture_explorer/app.py`, `src/java_architecture_explorer/setup/{installer,catalog}.py`, `requirements.lock`, `scripts/bootstrap.{ps1,sh}`, obsolete GUI docs (`LINUX_PREREQUISITES.md`, `TOOLCHAIN_ACQUISITION_POLICY.md`, `THIRD_PARTY_NOTICES.md`), and legacy `pytest`/GUI test modules.
  - Updated `pyproject.toml` to `dependencies = []` and CLI script entrypoint `java_architecture_explorer.cli:main`.
- **Pure Python standard library core:**
  - Rewrote `src/java_architecture_explorer/core/xml_safe.py` using `xml.parsers.expat` + `xml.etree.ElementTree` to block DTD declarations, XXE external entities, billion-laughs entity expansion, malformed XML, and oversize files.
  - Added `src/java_architecture_explorer/graph/simple_graph.py` (`SimpleDiGraph`) and removed `networkx` from `graph/dependency_graph.py` and `graph/conflict_analyzer.py`.
  - Updated `core/subprocess_runner.py` (Windows `proc.kill()` fallback after `taskkill`) and `storage/snapshot_store.py` (deterministic SQLite connection closing via `contextlib.contextmanager`).
  - Simplified `setup/environment.py` and `setup/cli.py` to check Python 3.10+ stdlib and local Java/Maven discovery without third-party dependencies or download logic.
- **CLI & Standalone Offline HTML Report:**
  - Added `src/java_architecture_explorer/pipeline.py` (`run_analysis`, `group_duplicate_classes`), `src/java_architecture_explorer/cli.py`, and `src/java_architecture_explorer/__main__.py` supporting `python -m java_architecture_explorer analyze <project> --profile java21 --output report.html` and `doctor` with exit codes `0` (complete), `2` (partial), and `1` (failure).
  - Added `src/java_architecture_explorer/reporting/svg_diagram.py` (offline inline SVG Maven module diagram) and `src/java_architecture_explorer/reporting/html_report.py` (single-file offline HTML report with all 11 sections, strict CSP `default-src 'none'`, zero external URLs, native `<details>` expandables readable without JS, lightweight vanilla JS search/filter, full HTML escaping, and secret/host-path redaction).
- **Simple Windows & Linux Scripts:**
  - Rewrote `scripts/run.ps1`, `scripts/run.sh`, `scripts/test.ps1`, and `scripts/test.sh` to check Python 3.10+ and launch the CLI or `unittest` directly without running `pip install` or modifying global environment settings.
- **Pure `unittest` Test Suite:**
  - `tests/unit/test_core_safety_and_xml.py`
  - `tests/unit/test_maven_poms_and_graph.py`
  - `tests/unit/test_archives_bytecode_integrations.py`
  - `tests/unit/test_toolchains_and_profiles.py`
  - `tests/integration/test_cli_and_html_report.py`

### Actual Test Commands & Results (Windows `x86_64`, Python `3.10.11`)

1. `.\scripts\test.ps1`
   - Result: **exit code `0` — `Ran 22 tests in 11.567s — OK`**
2. Pure-stdlib isolation check outside `.venv` (`site-packages` disabled via `-S`):
   - Command: `$env:PYTHONPATH = "$PWD\src"; python -S -c "import sys; sys.path.append(r'$PWD\src'); import java_architecture_explorer.cli; print('Pure stdlib -S import OK')"`
   - Result: **exit code `0` — `Pure stdlib -S import OK`**
3. Direct CLI end-to-end report generation:
   - Command: `python -m java_architecture_explorer analyze "tests\fixtures\maven_multi_module" --profile java21 --output "$env:TEMP\jae_demo_report.html" --no-standard-locations --config-dir "$env:TEMP\jae_cfg" --data-dir "$env:TEMP\jae_data"`
   - Result: **exit code `0`** — generated standalone HTML report with 3 modules, 7 dependencies, compiler `source=1.8, target=1.8`, inline SVG module diagram, and zero external URLs.

### Remaining Limitations

- Live execution of `scripts/run.sh` and `scripts/test.sh` has not been performed on a Linux host (verified on Windows only for LF line endings and non-downloading script contracts).
- Static POM analysis does not compute full external transitive dependency closure unless the user explicitly approves local Maven resolution (`--approve-maven`).
- Python 3.10+ must already be installed on the target machine; the tool does not bundle Python.

---

## Historical Note (`v1.0.0`)

The prior `v1.0.0` PySide6 desktop GUI milestones (`T01 → T32`) and UI simplification commit (`b928206`) are preserved in Git history and superseded by the `v2.0.0` CLI-only pure-stdlib architecture above.
