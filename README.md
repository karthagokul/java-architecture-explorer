# Java Architecture Explorer

A read-only Windows and Linux Python desktop application for analyzing Java/Maven projects and visualizing their modules, dependencies, packaged artifacts, Java 8/21 compatibility, and optional WebLogic evidence.

## Project Status

Currently implementing **M0 — Foundation and self-configuration** strictly in task order (`T01 → T32`) according to [Java_Architecture_Explorer_Project_Plan.md](Java_Architecture_Explorer_Project_Plan.md). See [PROGRESS.md](PROGRESS.md) for current task status and verification records.

- **T01 (DONE):** Repository skeleton, platform support matrix, toolchain acquisition policy, design decisions, and test policy.
- **T02 (DONE):** Project-local `.venv` bootstrap, pinned `requirements.lock`, shared Python setup engine (`java_architecture_explorer.setup`), and Windows/Linux `bootstrap`/`run`/`test` scripts.
- **T03 (DONE):** Cross-platform Java/Maven discovery, actual-output executable validation (JDK vs JRE, Maven version & effective JVM), safe non-executing Maven wrapper detection, compatibility validation, and per-user machine-local profile store.

## Key Principles

- **Read-only by default:** Never modifies the analyzed Java repository, its POM files, Java source files, Git branches, or global OS environment variables (`PATH`, `JAVA_HOME`, `MAVEN_HOME`).
- **Project-local Python `.venv`:** Uses no global third-party Python packages; dependencies are pinned and installed strictly into `.venv`.
- **Switchable Java 8 / Java 21 profiles:** Profile changes apply only to application-managed subprocesses and verify Maven's effective JVM before analysis.
- **Consent-gated tool execution:** Never runs Maven plugins, Maven wrappers (`mvnw`), or JDK tools without explicit user approval.
- **Offline-first & static-only capable:** Core static analysis, locally bundled Cytoscape.js graph rendering, snapshot comparison, and report export work offline and even when Java and Maven are not installed.
- **Explicit evidence provenance:** Clearly distinguishes `declared`, `maven_resolved`, `archive_observed`, `statically_inferred`, `runtime_observed`, and `unknown` results.
- **Local-only delivery:** No CI/CD, cloud services, Docker, telemetry, or external AI services.

## Supported Environments

See [docs/SUPPORT_MATRIX.md](docs/SUPPORT_MATRIX.md) for full details:
- **OS:** Windows 10/11 (`x86_64`) and Linux (`x86_64`: Ubuntu 22.04/24.04 LTS, Debian 12, RHEL 9 / Rocky 9, Fedora 40+)
- **Python:** `3.10`–`3.12` (recommended `3.12`) in a project-local `.venv`
- **Toolchains:** Eclipse Temurin OpenJDK 8 (`8u432-b06`) and OpenJDK 21 (`21.0.5+11`) paired with Apache Maven `3.9.9` (or user-selected compatible local installations)

## Getting Started (Local `.venv` Scripts)

All Python dependencies are pinned in [requirements.lock](requirements.lock) and installed strictly into a project-local `.venv` (never into global Python site-packages). The scripts never modify global `PATH`, `JAVA_HOME`, `MAVEN_HOME`, Windows Registry keys, or shell startup files.

### Windows (PowerShell)
```powershell
.\scripts\bootstrap.ps1          # Interactive consent-gated .venv setup
.\scripts\bootstrap.ps1 -Yes     # Non-interactive approved setup
.\scripts\run.ps1                # Launch application via .venv\Scripts\python.exe
.\scripts\test.ps1               # Run pytest suite via .venv\Scripts\python.exe
```

Offline installation with a local wheelhouse:
```powershell
.\scripts\bootstrap.ps1 -Offline -Wheelhouse "C:\path\to\wheelhouse"
```

### Linux (Bash)
```bash
bash scripts/bootstrap.sh        # Interactive consent-gated .venv setup
bash scripts/bootstrap.sh --yes  # Non-interactive approved setup
bash scripts/run.sh              # Launch application via .venv/bin/python
bash scripts/test.sh             # Run pytest suite via .venv/bin/python
```

Offline installation with a local wheelhouse:
```bash
bash scripts/bootstrap.sh --offline --wheelhouse /path/to/wheelhouse
```

Both bootstrap scripts are idempotent: re-running them reuses a valid `.venv` and skips reinstalling packages when `requirements.lock` and required imports are already healthy. Useful flags:
- `-PythonPath <exe>` / `--python <exe>`: specify a supported Python `3.10`–`3.12` interpreter explicitly.
- `-CheckOnly` / `--check-only`: verify `.venv` and pinned dependencies without modifying anything.
- `-ForceReinstall` / `--force-reinstall`: reinstall pinned dependencies into `.venv`.

## Documentation

- [Java_Architecture_Explorer_Project_Plan.md](Java_Architecture_Explorer_Project_Plan.md) — Authoritative project specification (`T01 → T32`)
- [docs/SUPPORT_MATRIX.md](docs/SUPPORT_MATRIX.md) — Target OS releases, Python baseline, JDK/Maven pairings, performance targets
- [docs/TOOLCHAIN_ACQUISITION_POLICY.md](docs/TOOLCHAIN_ACQUISITION_POLICY.md) — Approved distributions, licensing, download endpoints, checksum & archive verification, per-user storage layout
- [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) — Scope, read-only policy, offline behavior, evidence contract, security guardrails
- [docs/TEST_POLICY.md](docs/TEST_POLICY.md) — Test structure, mandatory coverage matrix, verification rules
- [PROGRESS.md](PROGRESS.md) — Sequential task execution log and test results

## Repository Layout

```text
java-architecture-explorer/
  README.md
  Java_Architecture_Explorer_Project_Plan.md
  PROGRESS.md
  pyproject.toml
  .gitignore
  docs/
  scripts/
  src/java_architecture_explorer/
    app.py
    setup/
    core/
    analyzers/
    graph/
    storage/
    reporting/
    ui/
    assets/
  tests/
    unit/
    integration/
    fixtures/
    golden/
```
