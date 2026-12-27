# Implementation Progress Log

Sequential execution status for [Java_Architecture_Explorer_Project_Plan.md](Java_Architecture_Explorer_Project_Plan.md) (`T01 → T32`).

## Task Status Summary

| Milestone | Task ID | Title | Priority | Status |
|---|---|---|---|---|
| M0 | T01 | Define repository, supported platform and baseline requirements | P0 | **DONE** |
| M0 | T02 | Bootstrap development environment on Windows and Linux | P0 | **DONE** |
| M0 | T03 | Define toolchain discovery and configuration manager | P0 | **DONE** |
| M0 | T04 | Implement script-driven Java/Maven installation assistant | P0 | TODO |
| M0 | T05 | Implement switchable Java/Maven analysis profiles | P0 | TODO |
| M0 | T06 | Implement desktop shell and first-run wizard | P0 | TODO |
| M0 | T07 | Establish execution safety and evidence contract | P0 | TODO |
| M1 | T08 | Discover project and module structure | P0 | TODO |
| M1 | T09 | Parse Maven POMs and inheritance | P0 | TODO |
| M1 | T10 | Build declared dependency graph | P0 | TODO |
| M1 | T11 | Integrate optional Maven resolution | P0 | TODO |
| M1 | T12 | Implement transitive paths and version conflict analysis | P0 | TODO |
| M1 | T13 | Implement Maven build configuration inventory | P0 | TODO |
| M1 | T14 | Validate Maven explorer milestone | P0 | TODO |
| M2 | T15 | Build interactive graph visualization | P0 | TODO |
| M2 | T16 | Build project and dependency table/detail views | P0 | TODO |
| M2 | T17 | Inspect build artifacts and packaged libraries | P0 | TODO |
| M2 | T18 | Detect duplicate classes and bytecode compatibility | P0 | TODO |
| M2 | T19 | Analyze Java source/package relationships | P1 | TODO |
| M2 | T20 | Discover application integration technologies | P1 | TODO |
| M2 | T21 | Validate interactive architecture milestone | P0 | TODO |
| M3 | T22 | Add JDK compatibility analysis | P0 | TODO |
| M3 | T23 | Add explicit Java 8 vs Java 21 inspection workflow | P0 | TODO |
| M3 | T24 | Inspect WebLogic deployment descriptors and provided APIs | P1 | TODO |
| M3 | T25 | Import server and runtime evidence | P1 | TODO |
| M3 | T26 | Validate Java migration and runtime evidence milestone | P0 | TODO |
| M4 | T27 | Implement persistent analysis snapshots | P0 | TODO |
| M4 | T28 | Implement two-snapshot comparison | P0 | TODO |
| M4 | T29 | Export reports and portable analysis data | P0 | TODO |
| M4 | T30 | Finalize reproducible venv bootstrap and release scripts | P0 | TODO |
| M4 | T31 | Execute cross-platform end-to-end acceptance tests | P0 | TODO |
| M4 | T32 | Document and release v1.0 | P0 | TODO |

---

## Task Execution Log

### T01 — Define repository, supported platform and baseline requirements

- **Task ID:** `T01`
- **Status:** `DONE`
- **Implemented items:**
  - Created repository package and test skeleton (`src/java_architecture_explorer/` with `app.py`, `setup/`, `core/`, `analyzers/`, `graph/`, `storage/`, `reporting/`, `ui/`, `assets/`; `tests/unit/`, `tests/integration/`, `tests/fixtures/`, `tests/golden/`; `scripts/`; `docs/`).
  - Created `.gitignore` excluding `.venv/`, Python caches, `.local_evidence/`, local SQLite databases, logs, and machine-local config.
  - Created `pyproject.toml` with PEP 621 metadata, `src` package layout, Python `>=3.10,<3.13` baseline, and `pytest` configuration.
  - Documented Windows/Linux target OS releases, `x86_64` architecture, Python `3.10`–`3.12` (recommended `3.12`) baseline, Eclipse Temurin JDK 8/21 + Apache Maven 3.9.9 pairings, and provisional performance limits in `docs/SUPPORT_MATRIX.md`.
  - Documented Eclipse Temurin (`GPLv2+CE`) and Apache Maven (`Apache License 2.0`) licensing, official HTTPS endpoints, SHA-256/SHA-512 checksum verification, zip-slip/zip-bomb safety, offline provisioning, and per-user data directories in `docs/TOOLCHAIN_ACQUISITION_POLICY.md`.
  - Documented scope/out-of-scope, read-only policy, offline behavior, static-only mode, evidence provenance categories, security guardrails, P1 inclusion decision, and repository separation from the synthetic Java upgrade validation project in `docs/DESIGN_DECISIONS.md`.
  - Documented test tiers, dual-platform `.venv` test execution policy, mandatory acceptance test matrix, and definition of done in `docs/TEST_POLICY.md`.
  - Updated `README.md` with project overview, principles, supported environments, documentation links, and repository layout.
  - Added automated baseline verification tests in `tests/unit/test_t01_repository_baseline.py`.
- **Test commands:**
  - `python -I -m unittest discover -s tests/unit -p "test_t01_*.py" -v`
- **Test results:**
  - `Ran 9 tests in 0.038s — OK` (exit code `0`; isolated stdlib-only mode, zero global third-party packages used).
- **Remaining issues:**
  - Local `.venv`, pinned `requirements.lock`, and `scripts/bootstrap|run|test.{ps1,sh}` are intentionally deferred to **T02**.
  - Local machine currently has Python `3.10.11` (within the documented `>=3.10,<3.13` baseline); `java` and `mvn` are not currently on `PATH` (will be handled via T03/T04 discovery and guided setup).

---

### T02 — Bootstrap development environment on Windows and Linux

- **Task ID:** `T02`
- **Status:** `DONE` (Windows fully verified live; Linux `.sh` scripts verified via `bash -n` and static/contract tests — live Linux OS execution pending a Linux host/VM)
- **Implemented items:**
  - Added pinned cross-platform `requirements.lock` (`PySide6==6.8.1.1`, `PySide6-Addons==6.8.1.1`, `PySide6-Essentials==6.8.1.1`, `shiboken6==6.8.1.1`, `networkx==3.4.2`, `defusedxml==0.7.1`, `pytest==8.3.4`, `iniconfig==2.0.0`, `packaging==24.2`, `pluggy==1.5.0`, `colorama==0.4.6` on `win32`, `exceptiongroup==1.2.2` and `tomli==2.2.1` on Python `<3.11`, `setuptools==75.6.0`).
  - Added `.gitattributes` enforcing LF line endings on `*.sh`, `*.py`, `*.md`, `*.toml`, `*.lock`, `*.json` so Linux bash scripts never get corrupted with CRLF on Windows.
  - Implemented shared Python setup engine in `src/java_architecture_explorer/setup/environment.py`, `cli.py`, `__main__.py`, and `__init__.py` (validates platform, Python `3.10`–`3.12`, project-local `.venv`, `requirements.lock` SHA-256, required module imports, Linux Qt WebEngine library hints, readiness state, and persists `.venv/.jae_bootstrap_state.json`).
  - Implemented all six native scripts:
    - Windows: `scripts/bootstrap.ps1`, `scripts/run.ps1`, `scripts/test.ps1` (direct `.venv\Scripts\python.exe` invocation, WindowsApps Store stub filtering, missing-Python detection with `winget`/official installer guidance, consent gating, offline/wheelhouse support, idempotency, `-CheckOnly`, `-ForceReinstall`, space/Unicode path safety, zero global env mutations).
    - Linux: `scripts/bootstrap.sh`, `scripts/run.sh`, `scripts/test.sh` (direct `.venv/bin/python` invocation, missing-Python and missing-`python3-venv` distro guidance, consent gating, offline/wheelhouse support, idempotency, `--check-only`, `--force-reinstall`, quoted space/Unicode path safety, zero global env mutations).
  - Removed `scripts/.gitkeep`.
  - Updated `README.md` with Windows/Linux bootstrap, offline wheelhouse, launch, and test instructions.
  - Added T02 unit tests (`tests/unit/test_t02_setup_engine.py`) and integration tests (`tests/integration/test_t02_bootstrap_scripts.py`).
- **Test commands:**
  - `bash -n scripts/bootstrap.sh && bash -n scripts/run.sh && bash -n scripts/test.sh` (via Git Bash)
  - `.\scripts\bootstrap.ps1 -Yes` (clean `.venv` creation & pinned install from PyPI)
  - `.\scripts\bootstrap.ps1 -Offline` (idempotent offline re-run verification)
  - `.\scripts\run.ps1` (direct `.venv` launch verification)
  - `.\scripts\test.ps1 -v` (full pytest suite via project-local `.venv`)
- **Test results:**
  - `bash -n` syntax validation: exit code `0` (`All .sh scripts passed bash -n`).
  - `.\scripts\bootstrap.ps1 -Yes`: exit code `0`, installed all pinned packages into `.venv`, shared setup engine reported `Readiness state : ready_static_only` with all 6 required imports `[OK]`.
  - `.\scripts\test.ps1 -v`: exit code `0`, `27 passed, 4 skipped in 112.82s` (the 4 skipped tests are `TestLinuxBootstrapIntegration`, skipped on `win32` with reason `Linux Bash integration tests`).
- **Remaining issues:**
  - Live execution of `scripts/bootstrap.sh`, `scripts/run.sh`, and `scripts/test.sh` on a real Linux `x86_64` environment (Ubuntu/Debian/RHEL/VM) has not been executed from this Windows workstation yet (syntax and script contracts are verified; full Linux runtime execution is tracked for cross-platform milestone checks / `T31`).
  - Java/Maven toolchain discovery, guided acquisition, and Java 8/21 profiles are next in `T03`–`T05`.

---

### T03 — Define toolchain discovery and configuration manager

- **Task ID:** `T03`
- **Status:** `DONE`
- **Implemented items:**
  - Implemented per-user writable storage resolution in `src/java_architecture_explorer/setup/paths.py` (Windows `%LOCALAPPDATA%\JavaArchitectureExplorer\` and Linux XDG config/data directories, plus writable verification and `JAE_CONFIG_DIR`/`JAE_DATA_DIR` overrides).
  - Implemented cross-platform discovery, actual-output validation, wrapper safety, and compatibility verification in `src/java_architecture_explorer/setup/toolchains.py`:
    - Discovers Java and Maven candidates from explicit settings, `JAVA_HOME`/`MAVEN_HOME`/`M2_HOME`, `PATH`, app-managed tools directory, and standard OS locations, deduplicating while listing every valid and invalid candidate.
    - Validates candidates strictly from actual `java -version`, `javac -version`, and `mvn -version` outputs (stripping ANSI codes, distinguishing `JDK` vs `JRE`, never trusting directory names).
    - Detects project Maven wrappers (`mvnw` / `mvnw.cmd`) and parses `.mvn/wrapper/maven-wrapper.properties` without executing untrusted wrappers automatically (`trusted_for_execution=False`).
    - Validates Java/Maven pairings (rejecting Maven 4.x on Java 8, target major mismatches, missing/invalid binaries, and live effective JVM mismatches via isolated subprocess env without mutating `os.environ`).
  - Implemented atomic machine-local profile store in `src/java_architecture_explorer/setup/config_store.py` (`ToolchainProfile`, `AppConfig`, `ProfileConfigStore`, `ConfigStoreError`).
  - Implemented `ToolchainManager` facade in `src/java_architecture_explorer/setup/manager.py` with manual folder selection, profile validation, and effective executable path formatting before analysis.
  - Integrated toolchain discovery, manual registration (`--add-java`, `--add-maven`, `--project-root`), profile validation, and `ready_full` vs `ready_static_only` readiness reporting into `src/java_architecture_explorer/setup/cli.py`.
  - Updated `README.md` and added 14 automated unit/executable-stub tests in `tests/unit/test_t03_toolchains.py`.
- **Test commands:**
  - `.\scripts\bootstrap.ps1 -Offline`
  - `.\scripts\test.ps1 -v`
- **Test results:**
  - `.\scripts\bootstrap.ps1 -Offline`: exit code `0`, discovered real host JDK 8 (`[JDK 1.8.0_514 | Java 8 | standard_location] C:\Program Files\Eclipse Adoptium\jdk-8.0.514.1-hotspot\bin\java.exe`), cleanly reported sandbox-blocked `C:\tools\apache-maven-3.6.3\bin\mvn.cmd` as `[INVALID]` with actionable diagnostic, and reported `Readiness state : ready_static_only`.
  - `.\scripts\test.ps1 -v`: exit code `0`, `41 passed, 4 skipped in 134.47s` (14/14 new T03 tests passed; 4 skipped are `TestLinuxBootstrapIntegration` on `win32`). Evidence saved to `.local_evidence/t03_test_results.txt`.
- **Remaining issues:**
  - Guided consent-based JDK/Maven download and verified installation assistant is next in `T04`.
  - Dedicated Java 8 / Java 21 switchable profile runner workflow is next in `T05`.

#### T03 Corrective Patch (Workstation Discovery, Batch Safety, and Wrapper Readiness)

- **Root cause established for `[WinError 5] Access is denied`:**
  - Confirmed empirically: inside the Antigravity terminal sandbox, `C:\tools\` is outside the sandbox read/execute allowlist (`PermissionError` / `[Errno 13]` on `C:\tools\jdk-21.0.13.1+2\bin\java.exe`, `C:\tools\apache-maven-3.6.3\bin\mvn.cmd`, and even `icacls`/file read). Outside the sandbox, both `C:\tools\jdk-21.0.13.1+2` (`openjdk version "21.0.13.1"`) and `C:\tools\apache-maven-3.6.3\bin\mvn.cmd` (`Apache Maven 3.6.3`) execute cleanly with exit code `0`.
- **Implemented items:**
  - Added `C:\tools` to Windows standard Java discovery roots (`_standard_java_roots` in `src/java_architecture_explorer/setup/toolchains.py`).
  - Added configurable bounded additional discovery directories (depth `<= 2`, never unrestricted disk scans) via `AppConfig.extra_discovery_dirs`, `ToolchainManager.add_discovery_dir()`, `JAE_TOOL_SEARCH_DIRS`, and CLI flags `--search-dir` / `--add-search-dir`.
  - Hardened Windows `.cmd`/`.bat` probe invocation (`_validate_windows_batch_args`) to reject `cmd.exe` metacharacters (`&`, `|`, `<`, `>`, `^`, `%`, `!`, `\r`, `\n`, `\x00`) while supporting spaces, `+` (e.g., `jdk-21.0.13.1+2`), and Unicode paths, and normalized `Maven home` (`...\bin\..` → resolved path).
  - Enforced `verified_for_execution` on `ToolchainCompatibilityResult` so unverified Maven wrappers (`is_wrapper=True`, `trusted_for_execution=False`) can NEVER produce `ready_full` readiness status.
  - Added clean `ConfigStoreError` handling in `src/java_architecture_explorer/setup/cli.py` and isolated `JAE_CONFIG_DIR`/`JAE_DATA_DIR` in `tests/integration/test_t02_bootstrap_scripts.py`.
  - Validated against existing workstation installations without downloading/reinstalling or modifying global env vars (`JAVA_HOME=[]`, `MAVEN_HOME=[]`), and persisted machine-local `Java 8` and `Java 21` profiles in `%LOCALAPPDATA%\JavaArchitectureExplorer\config\config.json`:
    - `Java 8`: `C:\Program Files\Eclipse Adoptium\jdk-8.0.514.1-hotspot\bin\java.exe` + `C:\tools\apache-maven-3.6.3\bin\mvn.cmd` → Maven JVM `1.8.0_514`, runtime `C:\Program Files\Eclipse Adoptium\jdk-8.0.514.1-hotspot\jre` (`COMPATIBLE (VERIFIED)`).
    - `Java 21`: `C:\tools\jdk-21.0.13.1+2\bin\java.exe` + `C:\tools\apache-maven-3.6.3\bin\mvn.cmd` → Maven JVM `21.0.13.1`, runtime `C:\tools\jdk-21.0.13.1+2` (`COMPATIBLE (VERIFIED)`).
  - Added 4 targeted regression tests in `tests/unit/test_t03_toolchains.py`.
- **Test commands:**
  - `.\.venv\Scripts\python.exe -m java_architecture_explorer.setup --repo-root . --config-dir .local_evidence/empty_cfg_probe --data-dir .local_evidence/empty_data_probe --no-write-state` (verified automatic `standard_location` discovery of JDK 8, JDK 21, and Maven 3.6.3)
  - `.\scripts\bootstrap.ps1 -Offline` (verified both persisted profiles and `Readiness state : ready_full`)
  - `.\scripts\test.ps1 -v`
- **Test results:**
  - Empty-config automatic discovery: exit code `0`, discovered `JDK 1.8.0_514`, `JDK 21.0.13.1`, and `Maven 3.6.3` under `standard_location` → `Readiness state : ready_full`.
  - `.\scripts\bootstrap.ps1 -Offline` (with persisted profiles): exit code `0`, both `Java 8` and `Java 21` reported `[COMPATIBLE (VERIFIED)]`, `Readiness state : ready_full`, global `JAVA_HOME=[]`, `MAVEN_HOME=[]`.
  - `.\scripts\test.ps1 -v`: exit code `0`, `45 passed, 4 skipped in 126.89s` (18/18 T03 tests passed; 4 skipped are `TestLinuxBootstrapIntegration` on `win32`). Evidence saved to `.local_evidence/t03_patch_test_results.txt` and `.local_evidence/t03_patch_bootstrap.txt`.
- **Remaining issues:**
  - Linux script execution still awaits a Linux `x86_64` host/VM.
  - Note: when running inside an agent sandbox that blocks reads outside the workspace (such as `C:\tools`), live host toolchain validation outside `C:\Program Files` requires normal unsandboxed user execution.
