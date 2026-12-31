# Java Architecture Explorer — Project Plan (`v2.0.0`)

**Status:** Active CLI-only architecture (supersedes the v1.0 desktop GUI plan)  
**Target:** Windows and Linux command-line tool  
**Delivery model:** Python 3.10+ standard library only + repository files (zero third-party Python packages, zero `pip install`, zero downloads)  
**Primary validation project:** Synthetic Java Upgrade (kept strictly external as a validation target; analyzer remains generic for Java/Maven projects)

---

## Why the Plan Changed (v1.0 Desktop GUI → v2.0 Offline CLI + Standalone HTML Report)

Version 1.0 originally targeted a PySide6 / Qt WebEngine desktop GUI backed by `networkx`, `defusedxml`, `pytest`, bundled `Cytoscape.js`, and a download-capable JDK/Maven installer. In practice, that approach introduced unnecessary operational friction in closed, offline enterprise environments:

1. **Closed-environment deployment:** Requiring third-party wheels (`PySide6`, Qt WebEngine binaries, `networkx`, `defusedxml`, `pytest`) and `pip install` makes air-gapped setup brittle and slow, especially on Linux where Qt requires system GUI shared libraries.
2. **Simpler user workflow:** Engineers want to run **one command** against a Java/Maven project and get **one self-contained HTML file** that summarizes the project in 30 seconds and expands into full technical evidence — shareable offline without launching a desktop GUI.
3. **Strict offline safety:** Removing all download/install code ensures the tool never attempts network access or installs packages or tools.

The analysis core (Maven POM parsing, archive/bytecode inspection, duplicate-class detection, Java source/integration scanning, optional WebLogic/runtime evidence, optional consent-gated Maven/JDK checks, SQLite snapshots, and redaction) is preserved and refactored onto Python's standard library alone.

---

## 1. Objective

Provide a read-only, zero-dependency Python 3.10+ command-line tool that analyzes any Java/Maven project folder and produces a single, self-contained, offline HTML report containing both a quick executive summary and expandable detailed evidence.

Python 3.10+ must be present on the host machine (the repository does not bundle a Python runtime). No third-party Python packages, internet access, Java, or Maven are required for static analysis.

---

## 2. Scope and Design Principles

### In Scope

- Pure Python standard-library runtime (`argparse`, `xml.etree.ElementTree`, `xml.parsers.expat`, `zipfile`, `sqlite3`, `html`, `json`, `pathlib`, `hashlib`, `subprocess`, `unittest`).
- Read-only discovery of Maven modules, parent POMs, BOMs, properties, profiles, compiler settings, plugins, and dependencies grouped by scope (`compile`, `runtime`, `provided`, `test`).
- Pure-stdlib directed graph model (`SimpleDiGraph`) for module relationships, declared dependencies, and optional Maven-resolved transitive paths and conflicts.
- Read-only JAR/WAR/EAR inspection (zip-bomb, path-traversal, depth, and entry-count protected), Java class-file version distribution (`52`/`65`/etc.), multi-release JAR handling, and duplicate classes grouped by severity and library.
- Static Java source/package scanning and evidence-backed integration discovery (REST, SOAP, OData, JMS, JDBC, JPA/ORM).
- Optional application-server findings (WebLogic descriptors shown only when detected or supplied) and optional runtime log / server library inventory import.
- Optional explicitly approved local Maven (`--approve-maven`) and JDK (`--approve-jdk-checks`) inspection without mutating global environment variables.
- One self-contained offline HTML report (embedded CSS, inline SVG Maven module diagram, native `<details>` expandables usable without JavaScript, small authored vanilla JS search/filter, strict CSP, full HTML escaping, and secret/host-path redaction), plus optional JSON, CSV, and SQLite snapshot outputs.

### Out of Scope

- Desktop GUIs (PySide6, Tkinter, or any other graphical shell).
- Third-party Python packages, `pip install`, wheelhouses, or downloading Java, Maven, or project dependencies.
- Modifying analyzed source files, POMs, Git state, or global `PATH` / `JAVA_HOME` / `MAVEN_HOME`.
- Executing Maven wrappers, Maven plugins, or project code without explicit CLI approval.
- Claiming server-provided libraries solely from dependency names, or treating missing/skipped evidence as a pass.

---

## 3. Architecture

```text
python -m java_architecture_explorer analyze <project> --profile java21 --output report.html
  │
  ├─ cli.py / __main__.py        (argparse CLI, exit codes 0 / 2 / 1)
  ├─ pipeline.py                 (end-to-end read-only orchestrator & duplicate grouping)
  ├─ core/                       (stdlib Expat-guarded XML parser, redaction, consent-gated subprocess, evidence)
  ├─ analyzers/                  (POM discovery/parser, build config, archives, bytecode, source, integrations,
  │                               optional WebLogic, optional runtime importer, optional Maven/JDK adapters)
  ├─ graph/                      (stdlib SimpleDiGraph, declared graph, resolved conflict/path analyzer)
  ├─ setup/                      (local offline Python/Java/Maven discovery & isolated profile switching)
  ├─ storage/                    (optional SQLite snapshot store & coverage-aware comparator)
  └─ reporting/                  (inline SVG module diagram, standalone offline HTML report, JSON & CSV exporters)
```

---

## 4. Ordered Implementation Backlog (`C01 → C10`)

| Task ID | Title | Priority | Status |
|---|---|---|---|
| C01 | Remove desktop GUI, bundled JS assets, download installer, and third-party dependencies | P0 | **DONE** |
| C02 | Replace `defusedxml` with Expat-guarded stdlib XML parser (`core/xml_safe.py`) | P0 | **DONE** |
| C03 | Replace `networkx` with pure-stdlib `SimpleDiGraph` (`graph/simple_graph.py`) | P0 | **DONE** |
| C04 | Build unified read-only analysis pipeline & severity/library duplicate grouping (`pipeline.py`) | P0 | **DONE** |
| C05 | Build inline SVG Maven module relationship diagram (`reporting/svg_diagram.py`) | P0 | **DONE** |
| C06 | Build complete 11-section self-contained offline HTML report (`reporting/html_report.py`) | P0 | **DONE** |
| C07 | Build simple CLI entrypoint (`cli.py`, `__main__.py`) with exit codes `0` / `2` / `1` | P0 | **DONE** |
| C08 | Simplify Windows (`*.ps1`) and Linux (`*.sh`) scripts without `pip install` or `.venv` requirement | P0 | **DONE** |
| C09 | Migrate test suite to Python `unittest` with full CLI, HTML, SVG, safety, and Unicode/path coverage | P0 | **DONE** |
| C10 | Update README, PROGRESS, project plan, and docs; verify all tests pass on Windows | P0 | **DONE** |

---

## 5. Acceptance Gates

1. **Zero external Python dependencies:** `python -S` imports `java_architecture_explorer.cli` cleanly with `src/` on `sys.path`; `pyproject.toml` has `dependencies = []`.
2. **Offline static-only operation:** `python -m java_architecture_explorer analyze <project> --output report.html` succeeds without internet, Java, or Maven, leaving analyzed project SHA-256 hashes unchanged.
3. **Standalone HTML report:** Single file, strict CSP, zero remote URLs/CDNs, inline SVG module diagram, all 11 sections, `<details>` expandables readable without JavaScript, HTML-escaped against XSS, and free of credentials.
4. **Safety & honesty:** XXE/DTD/billion-laughs XML blocked; path-traversal/zip-bomb/corrupt archives contained; missing or skipped optional checks reported explicitly (never converted into a pass).
5. **Tests:** Full `unittest` suite passes via `.\scripts\test.ps1` (Windows) and `bash scripts/test.sh` (Linux — live Linux host verification pending Linux environment).
