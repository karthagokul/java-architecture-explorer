# Java Architecture Explorer (`v1.0.0`)

A read-only Windows and Linux Python desktop application for analyzing Java/Maven projects and visualizing their modules, dependencies, packaged artifacts, Java 8/21 compatibility, and optional WebLogic / runtime evidence.

## Simplified 4-Section Desktop UX (Progressive Disclosure)

The desktop interface is designed so a user can understand project status within 30 seconds while experts can still inspect all detailed evidence on demand:

1. **Overview:** Simple first screen (project folder selector, Java 8 / Java 21 profile selector, one primary **Analyze Project** button, and an optional **Advanced Settings** link). After analysis, displays an executive summary card (modules, dependencies, artifacts, Java files, duplicate classes, Java profile, compiler source/target, and overall status: `Ready`, `Attention Required`, or `Incomplete`) plus a grouped duplicate-classes summary (**Critical**, **Important**, **Informational** by library) with a **Details...** button for the full class-level list.
2. **Dependencies:** Defaults to a clean **Maven module-only** architecture graph (auto-fitted with readable labels), an **Expand dependencies** action per selected module, a synchronized Dependency Tree & Table with readable detail cards (no raw JSON by default), and an advanced **Show all libraries** view.
3. **Java/WebLogic Migration:** Displays a clear 5-row readiness status table (`Java 8 profile`, `Java 21 profile`, `Compiler target`, `WebLogic descriptors`, `Runtime evidence`) with readable finding cards and consent-gated verification actions.
4. **Reports:** Save snapshots, compare Java 8 vs Java 21 runs using readable summary diffs, and export offline HTML, JSON, or CSV reports.

Toggle **Advanced Details** (top-right or `View → Advanced Details`) or click **View Evidence JSON** on any detail card to inspect full library graphs, raw JSON evidence, Maven provenance, class-level duplicates, bytecode versions, WebLogic classloader rules, and full command output.

## Implemented Capabilities (`T01 → T32`)

- **M0 — Foundation & Self-Configuration (`T01–T07`):** Native Windows (`*.ps1`) and Linux (`*.sh`) bootstrap/run/test scripts, pinned `requirements.lock` inside project-local `.venv`, cross-platform JDK/Maven discovery (including `C:\tools` and bounded configurable search dirs), safe non-executing Maven wrapper detection, checksum-verified portable JDK/Maven installation assistant, switchable isolated `Java 8` / `Java 21` profiles, PySide6 desktop shell + first-run wizard, and core execution safety / evidence / redaction / XXE-safe XML contract.
- **M1 — Maven Explorer (`T08–T14`):** Recursive Maven module discovery (reactor, conditional profile, unrelated POMs), POM/parent/BOM inheritance parser, NetworkX declared dependency graph, consent-gated offline-first Maven resolver (`dependency:tree -Dverbose`, `help:effective-pom`), transitive path & version conflict/mediation engine, and declared vs effective build configuration inventory.
- **M2 — Interactive Architecture & Artifacts (`T15–T21`):** Locally bundled offline Cytoscape.js v3.30.4 graph view (MIT, SHA-256 verified, zero CDN, strict CSP, XSS-escaped), synchronized project tree / dependency table / evidence pane, JAR/WAR/EAR inspector (zip-bomb & path-traversal protected, verified coordinates without filename guessing), multi-release-safe duplicate class & bytecode `52`/`65` detector, syntax-aware Java source/package scanner, and evidence-backed REST/SOAP/OData/JMS/JDBC/JPA integration scanner.
- **M3 — Java Compatibility & Optional Runtime Evidence (`T22–T26`):** Consent-gated `jdeps`/`jdeprscan` compatibility adapters (`jdeprscan` marked `not_supported` on Java 8), explicit 5-axis Java 8 vs Java 21 inspection workflow, safe WebLogic descriptor inspector (`web.xml`, `weblogic.xml`, `weblogic-application.xml`), and read-only server library & runtime log importer separating observed errors from inferred causes.
- **M4 — Snapshots, Comparison, Reporting & Release (`T27–T32`):** Atomic SQLite `SnapshotStore` (`v1 → v2` schema migration), coverage-aware two-snapshot comparator (unverified/not-run sections never become false removals), offline HTML / versioned JSON / formula-safe Unicode CSV exporters with secret & host-path redaction, and full local acceptance test suite.

## Quick Start

### Windows (PowerShell)
```powershell
git clone <repository-url>
cd java-architecture-explorer
.\scripts\bootstrap.ps1
.\scripts\run.ps1
.\scripts\test.ps1
```

### Linux (Bash)
```bash
git clone <repository-url>
cd java-architecture-explorer
bash scripts/bootstrap.sh
bash scripts/run.sh
bash scripts/test.sh
```

Offline installation with a local wheelhouse:
- Windows: `.\scripts\bootstrap.ps1 -Offline -Wheelhouse "C:\path\to\wheelhouse"`
- Linux: `bash scripts/bootstrap.sh --offline --wheelhouse /path/to/wheelhouse`

## Key Guarantees & Known Limitations

- **Read-only by default:** Never modifies analyzed source files, POMs, Git branches, or global `PATH`/`JAVA_HOME`/`MAVEN_HOME`.
- **Offline & static-only capable:** Launches and performs static POM/source/descriptor/archive/graph/export workflows even without Java, Maven, or network access.
- **No CI/CD, Docker, cloud, telemetry, or external AI services.**
- **Platform verification note:** Windows `x86_64` acceptance tests are verified live; Linux `.sh` scripts passed `bash -n`, LF line-ending checks, and contract tests, and require a Linux `x86_64` host/VM for live OS runtime verification. See [RELEASE_NOTES.md](RELEASE_NOTES.md) and [PROGRESS.md](PROGRESS.md).

## Documentation

- [Java_Architecture_Explorer_Project_Plan.md](Java_Architecture_Explorer_Project_Plan.md) — Authoritative specification (`T01 → T32`)
- [docs/USER_GUIDE.md](docs/USER_GUIDE.md) — Setup, profile switching, analysis workflow, exports
- [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md) — Architecture, module layout, invariants, testing
- [docs/SUPPORT_MATRIX.md](docs/SUPPORT_MATRIX.md) — OS, Python, JDK/Maven pairings, limits
- [docs/TOOLCHAIN_ACQUISITION_POLICY.md](docs/TOOLCHAIN_ACQUISITION_POLICY.md) — Distributions, checksums, per-user storage
- [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) — Scope, read-only policy, evidence contract, security
- [docs/TEST_POLICY.md](docs/TEST_POLICY.md) — Test tiers and acceptance matrix
- [docs/LINUX_PREREQUISITES.md](docs/LINUX_PREREQUISITES.md) — Distro Qt/venv packages and cleanup instructions
- [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md) — Bundled & pinned third-party licenses
- [RELEASE_NOTES.md](RELEASE_NOTES.md) — v1.0.0 verified features and known limitations
- [PROGRESS.md](PROGRESS.md) — Complete task-by-task execution and test record
