# User Guide — Java Architecture Explorer

## 1. Setup and Launch

### Windows (PowerShell)
```powershell
git clone <repository-url>
cd java-architecture-explorer
.\scripts\bootstrap.ps1
.\scripts\run.ps1
```

### Linux (Bash)
```bash
git clone <repository-url>
cd java-architecture-explorer
bash scripts/bootstrap.sh
bash scripts/run.sh
```

- **Offline setup with wheelhouse:** pass `-Offline -Wheelhouse <dir>` (Windows) or `--offline --wheelhouse <dir>` (Linux).
- **Static-only mode:** if neither Java nor Maven is installed, click **Proceed in Static-Only Mode** in the first-run wizard to inspect POMs, declared graphs, source packages, descriptors, and existing archives offline.

## 2. Managing Java 8 and Java 21 Profiles

- Profiles are stored per-user outside the repository (`%LOCALAPPDATA%\JavaArchitectureExplorer\config\config.json` on Windows; `~/.config/java-architecture-explorer/config.json` on Linux).
- Switching between `Java 8` and `Java 21` changes only application subprocesses (`JAVA_HOME`, `MAVEN_HOME`, `PATH`) and never alters global OS environment variables or the analyzed project.
- Maven wrappers (`mvnw`/`mvnw.cmd`) are detected safely without automatic execution; unverified wrappers never produce `ready_full` status.

## 3. Running Analysis & Reading Evidence

- **Read-only guarantee:** Default analysis never modifies source files, POMs, or Git branches.
- **Consent-gated tools:** Maven goals (`dependency:tree -Dverbose`, `help:effective-pom`) and JDK tools (`jdeps`, `jdeprscan`) run only after explicit user consent. Offline mode (`-o`) is default and never silently retries online.
- **Evidence distinctions:** Every result explicitly identifies whether it is `declared`, `maven_resolved`, `archive_observed`, `statically_inferred`, `runtime_observed`, or `unknown`.
- **Snapshots & Exports:** Save runs to SQLite snapshots, compare two snapshots side-by-side (including complete vs partial coverage differences), and export offline HTML, versioned JSON, or formula-safe Unicode CSV reports.
