# Architecture and Design Decisions (T01 Baseline)

This document captures the authoritative engineering decisions, scope boundaries, read-only policy, offline behavior, evidence model, and security guardrails for **Java Architecture Explorer**.

## 1. Repository Separation and Validation Target

- All explorer application source code, scripts, documentation, unit/integration tests, and lightweight deterministic fixtures live strictly inside this repository (`java-architecture-explorer`).
- The **Synthetic Java Upgrade** project (Java 8 and Java 21 / WebLogic validation target) remains a completely separate, external repository/directory. It is never vendored into `src/` and is never modified by analysis runs.
- No CI/CD pipelines (`.github/workflows`, GitLab CI, Jenkinsfiles), Dockerfiles, cloud integrations, telemetry, or external AI services are introduced.

## 2. Scope and Non-Goals

### In Scope (v1.0)
- **M0 (T01–T07):** Cross-platform script bootstrap (`.venv`), toolchain discovery, consent-gated portable JDK/Maven installation, isolated Java 8 / Java 21 profiles, PySide6 desktop shell, execution safety and evidence contract.
- **M1 (T08–T14):** Read-only Maven module discovery, POM & inheritance parsing, declared dependency graph, consent-gated Maven effective POM / dependency tree resolution, transitive paths & conflict mediation, build configuration inventory.
- **M2 (T15–T21):** Locally bundled Cytoscape.js interactive graph, synchronized tables/details, JAR/WAR/EAR archive inspection, duplicate class & bytecode version (52/65) detection, Java source/package analysis (P1), integration technology detection (P1).
- **M3 (T22–T26):** Consent-gated `jdeps`/`jdeprscan` compatibility analysis, explicit Java 8 vs Java 21 workflow, WebLogic deployment descriptor inspection (P1), read-only server/runtime evidence import (P1).
- **M4 (T27–T32):** SQLite snapshot persistence with schema migrations, two-snapshot comparison, offline HTML / versioned JSON / formula-safe CSV export, reproducible local venv release scripts, cross-platform acceptance verification.

### P1 Scope Decision
All P1 items (**T19, T20, T24, T25**) are **planned for v1.0 inclusion** in task order. If any P1 item is later deferred, dependent milestone acceptance criteria will be explicitly updated rather than silently marked passed.

### Out of Scope
- Modifying target Java source files, POM files, Git branches, WebLogic domains, or application configuration.
- Running arbitrary Maven builds, deploying WARs/EARs, or starting Docker/WebLogic without explicit user action.
- Claiming runtime classloader behavior solely from static dependencies or archive presence.
- Cloud services, external AI APIs, telemetry, CI/CD pipelines, or native binary packaging (PyInstaller, etc.).
- Gradle or non-Maven build systems in v1.0.

## 3. Read-Only Policy

1. **Default Read-Only Target Access:** Every default analysis operation opens target project files strictly read-only. Before/after SHA-256 hashes of fixture and validation projects must remain identical.
2. **Externalized Tool Storage:** Logs, SQLite databases, settings, managed JDK/Maven toolchains, and temporary copied workspaces are always written to per-user tool directories outside the analyzed repository.
3. **Isolated Maven Workspace:** When the user explicitly authorizes Maven resolution (T11), the default strategy copies project metadata into a tool-owned temporary workspace where feasible so Maven cannot pollute the analyzed source tree (while explicitly warning that copying is not a security sandbox against malicious plugins).

## 4. Offline Behavior and Limitations

- **100% Offline Core:** Static POM/source analysis, archive/bytecode inspection, WebLogic descriptor inspection, graph visualization (bundled Cytoscape.js), snapshot storage/comparison, and report exports require zero network connectivity.
- **Static-Only Mode:** Missing Java and/or Maven degrades cleanly to static-only mode; missing capabilities are shown as `not_run` / `not_supported` / `unknown`, never as a false pass.
- **Offline-First Maven Resolution:** When Maven resolution is explicitly approved, offline mode (`-o`) is the default. If required artifacts or plugins are absent from the local Maven repository, the tool reports the resolution failure, preserves static analysis results, and never silently retries online. Online resolution requires explicit user opt-in.
- **Explicit Limitations:**
  - Static dependency graphs cannot guarantee full transitive closure or runtime classpath order.
  - Lower bytecode major versions (e.g., Java 8 / class version 52) never guarantee runtime compatibility on Java 21 (removed APIs, JPMS encapsulation, JAXB/EE namespace changes, etc.).
  - Presence of a dependency or descriptor does not prove runtime invocation or network reachability.

## 5. Evidence and Provenance Contract (Foundation for T07+)

Every analytical finding, dependency edge, and capability result must clearly distinguish its evidence source and status:

| Evidence Category | Meaning |
|---|---|
| `declared` | Directly declared in project POM / build files |
| `maven_resolved` | Produced by consent-gated Maven effective POM or dependency tree execution |
| `archive_observed` | Observed directly inside an existing packaged JAR, WAR, or EAR archive |
| `statically_inferred` | Inferred from Java source syntax, annotations, imports, or configuration descriptors |
| `runtime_observed` | Extracted from user-imported server/runtime logs, inventories, or test outputs |
| `unknown` | Missing, unavailable, unconfigured, or not analyzed (never reported as clean) |

Observation statuses: `verified`, `inferred`, `unknown`, `failed`, `not_run`, `not_supported`.

## 6. Security and Execution Safety Guardrails

1. **Explicit Consent Gate:** No Maven goal, Maven wrapper (`mvnw`/`mvnw.cmd`), or JDK tool (`jdeps`, `jdeprscan`, `javac`) is ever executed automatically against an untrusted project without explicit user approval and clear risk disclosure.
2. **Safe Subprocess Execution:** All subprocesses invoke executable paths with argument arrays (`shell=False`), explicit `cwd`, isolated per-profile `env`, strict timeouts, bounded stdout/stderr capture, and child-process tree cancellation.
3. **Safe XML Parsing:** All XML inputs (POMs, Maven settings, `web.xml`, `weblogic.xml`, `weblogic-application.xml`) are parsed using `defusedxml` with DTD processing, entity expansion, and external entity resolution disabled.
4. **Archive Safety:** All ZIP/JAR/WAR/EAR/tar.gz archives enforce path-traversal rejection, symlink containment, nesting depth limits, and uncompressed size/ratio limits.
5. **Secret Redaction & Output Escaping:**
   - Logs, snapshots, and default exports redact passwords, tokens, bearer headers, private repository credentials, and configured secret fields.
   - HTML reports and Cytoscape.js graph views strictly escape untrusted project strings to prevent script/HTML injection.
   - CSV exports neutralize spreadsheet formula injection (`=`, `+`, `-`, `@`, tab, carriage return prefixes).
