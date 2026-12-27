# Java Architecture Explorer — Project Plan

**Status:** Proposed implementation backlog  
**Target:** Windows and Linux desktop application  
**Delivery model:** Git clone + project-local Python venv + native bootstrap/run/test scripts; no CI/CD or native application packaging  
**Primary validation project:** Synthetic Java Upgrade (Java 8 and Java 21 / WebLogic profiles)

## 1. Objective

Build a Python desktop tool running in a dedicated project-local virtual environment (venv) that allows an engineer to select the root folder of an existing Java/Maven project and understand its architecture, dependencies, packaging, integration technologies and migration risks through interactive visualizations.

The tool must automatically configure its own environment, discover Java and Maven, guide the user through missing prerequisites, and support switching analysis between installed Java versions without modifying the project or the machine's global Java configuration.

It is a general-purpose architecture explorer, not a Java Migration Advisor. Migration analysis is an optional capability built on top of trustworthy architecture and dependency evidence.

## 2. Scope and design principles

### In scope

- Windows and Linux script-driven configuration, project-local Python venv and prerequisite management.
- Read-only discovery of Maven modules, parent POMs, BOMs, properties, profiles, plugins and dependencies.
- Declared and resolved dependency graphs, dependency paths, scopes, version conflicts and missing dependencies.
- Source structure and package relationships, where evidence permits.
- JAR/WAR/EAR contents, duplicate classes and Java bytecode versions.
- Discovery of REST, SOAP, OData, JMS, persistence and database connectivity indicators.
- Optional analysis of WebLogic descriptors, supplied server libraries and runtime logs.
- Java 8/21 compatibility inspection using installed JDK tools.
- Search, filtering, comparison of analysis snapshots and portable reports.

### Out of scope

- Automatically changing Java source, POM versions, application-server libraries or application configuration.
- Running application builds, starting Docker or WebLogic, or deploying WARs without explicit user action.
- Replacing Maven, the JVM, WebLogic, IDEs, or a full security/vulnerability scanner.
- Claiming actual runtime classloader selection from static dependency information alone.
- Cloud services, external AI, telemetry, mandatory network connectivity, CI/CD and native executable packaging.
- Gradle and non-Maven build systems in the first release.

### Engineering guardrails

1. Never silently change the selected source repository. Use a tool-owned workspace for logs, databases, temporary output and, when needed, copied source.
2. Setup can use the network with consent; all core analysis and rendering must remain usable offline, with clear partial-result states.
3. No administrator rights required for the default portable installation. Do not silently modify PATH, JAVA_HOME, MAVEN_HOME, registries or shell profiles.
4. Maven commands and JDK tools that process untrusted project data run only after clear user consent, with arguments passed as a list, bounded execution, cancellation and captured output. Maven builds/plugins/extensions can execute arbitrary code; offline mode is not a security sandbox.
5. Preserve source evidence and explain whether results are declared, Maven-resolved, archive-observed, statically inferred or runtime-observed. Missing evidence is unknown, not a clean bill of health.
6. No project credentials, tokens, private repository URLs containing secrets or environment secrets in exported reports or logs.

## 3. User workflow

1. Clone the repository on Windows or Linux.
2. Run `scripts/bootstrap.ps1` or `scripts/bootstrap.sh`; the script creates or repairs the local `.venv`, installs pinned Python packages, and discovers Java and Maven.
3. Select existing JDK/Maven installations or approve the script's verified, user-local installation; otherwise follow the printed manual instructions. Run the corresponding launch script. The application Settings page shows and can reconfigure the detected tools.
4. Select the Maven project root. Choose an analysis profile (for example Java 8 or Java 21), active Maven profiles and optional offline Maven settings.
5. Run static analysis, then optionally authorize Maven resolution and JDK analysis.
6. Explore modules, dependency paths, artifacts, architecture and findings; inspect the evidence behind every result.
7. Save a snapshot, switch the Java/Maven profile or project version, analyze again and compare.
8. Export results without modifying the original project.

## 4. Proposed architecture

```mermaid
flowchart TD
    UI[PySide6 desktop UI] --> SETUP[Setup and toolchain manager]
    UI --> CTRL[Analysis controller]
    SETUP --> TOOLS[JDK / Maven discovery and approved installation]
    CTRL --> STATIC[Static POM and source scanners]
    CTRL --> MAVEN[Optional Maven resolver]
    CTRL --> ARCHIVE[Archive and bytecode inspector]
    CTRL --> RUNTIME[Optional runtime evidence importer]
    CTRL --> COMPAT[Optional JDK compatibility tools]
    STATIC --> MODEL[Normalized evidence model]
    MAVEN --> MODEL
    ARCHIVE --> MODEL
    RUNTIME --> MODEL
    COMPAT --> MODEL
    MODEL --> DB[SQLite snapshot store]
    MODEL --> GRAPH[NetworkX graph model]
    DB --> COMPARE[Snapshot comparator]
    GRAPH --> VIEW[Local Cytoscape.js graph view]
    MODEL --> REPORT[JSON / HTML reports]
    VIEW --> UI
    COMPARE --> UI
```

| Layer | Technology / approach |
|---|---|
| Desktop UI | Python 3.12 baseline; PySide6 (Qt), Qt WebEngine for interactive graphs |
| Graph visualization | Bundled local Cytoscape.js assets; no CDN |
| Analysis core | Python, typed data models, isolated analyzers, NetworkX |
| Persistence | SQLite with versioned schema and atomic snapshot commits |
| Tool integration | Maven CLI/wrapper, java, javac, jar, jdeps, jdeprscan where available |
| Installation | Native PowerShell/Bash bootstrap and launch scripts, shared Python setup engine, project-local `.venv`, pinned dependencies, bundled local graph assets; no PyInstaller in v1 |
| Tests | pytest, fixture projects, Qt smoke tests, deterministic golden outputs, local test scripts |

**Assumptions:** Windows x64 and Linux x86_64 are the first supported targets. Select supported OS releases and JDK/Maven distributions during task T01; verify exact versions and licensing before bundling or downloading third-party packages. ARM and macOS are future targets.

### Suggested repository structure

```text
java-architecture-explorer/
  README.md
  PROJECT_PLAN.md
  pyproject.toml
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
  scripts/
    bootstrap.ps1
    bootstrap.sh
    test.ps1
    test.sh
    run.ps1
    run.sh
  docs/
  requirements.lock
  .gitignore
```

## 5. Milestones in execution order

| Milestone | Tasks | Usable outcome | Gate |
|---|---|---|---|
| M0 — Foundation & setup | T01–T07 | Application launches and discovers/configures JDK and Maven on both OSes | Missing-tool onboarding and offline operation tested |
| M1 — Maven explorer | T08–T14 | Project, module, POM and dependency explorer | Fixture and Maven-resolved dependency results match expected evidence |
| M2 — Interactive architecture | T15–T21 | Interactive graph, artifact and integration architecture analysis | Core findings explainable and traceable |
| M3 — Migration & runtime evidence | T22–T26 | Compatibility checks and optional WebLogic/runtime evidence | Java 8/21 analysis does not conflate static and runtime behavior |
| M4 — Comparison & release | T27–T32 | Snapshot comparisons, export and reproducible venv-based releases | Full local acceptance tests on Windows and Linux |

**Implementation rule:** Work through tasks in number order. Dependencies below indicate prerequisites; finish each acceptance checklist before beginning the next task. A later feature must not be used to circumvent a failed earlier gate.

## 6. Ordered task backlog and acceptance criteria

Priority: **P0** = required for first release; **P1** = extended first-release capability, defer only explicitly.  
All tasks are initially **TODO**. Acceptance checkboxes are deliberately unchecked until verified.

### M0 — Foundation and self-configuration

#### T01 — Define repository, supported platform and baseline requirements (P0)
**Depends on:** None  
**Deliverable:** Repository skeleton, project README, support matrix, design decisions, test policy.

- [ ] Windows and Linux target OS releases, architectures, Python baseline and supported JDK/Maven pairings are documented.
- [ ] A chosen JDK distribution and Maven acquisition method have documented licensing, approved download endpoints and integrity-verification approach.
- [ ] Scope, read-only policy, offline behavior and limitations are documented; no CI/CD introduced.
- [ ] All source lives in a dedicated explorer repository; synthetic Java project remains a separate validation target.

#### T02 — Bootstrap development environment on Windows and Linux (P0)
**Depends on:** T01  
**Deliverable:** PowerShell/Bash bootstrap and local test scripts; pinned Python dependencies.

- [ ] On a clean supported Windows and Linux machine, the respective bootstrap script creates a project-local `.venv` using the selected supported Python and installs pinned Python packages into that venv only, after consent when needed.
- [ ] If supported Python is absent, bootstrap detects it before invoking Python, offers verified platform-specific installation guidance (or an approved install when supported), and can be rerun after Python is available.
- [ ] Repeat execution is idempotent; reuse a valid `.venv` and installed tools, repair missing dependencies after approval, and report actionable failures. Launch/test scripts invoke the venv interpreter directly; activation is optional.
- [ ] Both local test scripts run the same initial test set and return nonzero on failure.
- [ ] Paths containing spaces and non-ASCII characters are supported.

#### T03 — Define toolchain discovery and configuration manager (P0)
**Depends on:** T02  
**Deliverable:** Cross-platform Java/Maven discovery, profile store and executable validator.

- [ ] Detect valid JDK and Maven installations from explicit settings, JAVA_HOME/MAVEN_HOME, PATH, standard OS locations and app-managed locations; list every valid candidate.
- [ ] Validate candidates using actual version outputs, not the directory name; show JDK vs JRE and Java/Maven versions.
- [ ] Permit manual folder selection, including Maven wrappers found in selected projects, without executing untrusted wrappers automatically.
- [ ] Store machine-local profiles in the appropriate writable per-user application data directory.
- [ ] Reject invalid/missing executables and incompatible tool combinations with actionable diagnostics; display the effective executable paths before analysis.

#### T04 — Implement script-driven Java/Maven installation assistant (P0)
**Depends on:** T03  
**Deliverable:** Shared Python toolchain setup invoked by both bootstrap scripts, with guided JDK/Maven acquisition and offline/manual fallback.

- [ ] From either bootstrap script, a user with neither Java nor Maven installed can choose approved Java 8 and/or Java 21 JDKs and a compatible Maven release from a supported catalog, then configure analysis profiles automatically.
- [ ] The user sees the distribution, version, source, destination, estimated download size where available, and must explicitly approve each download/install.
- [ ] Portable verified archives install into a per-user tool directory without requiring admin rights; official package-manager/manual instructions are available when portable installation is unsuitable.
- [ ] Verify archive integrity using trusted published checksums or signatures before extraction; reject corrupted archives, unsafe archive paths and unsupported architectures.
- [ ] Download failures, proxy restrictions, lack of connectivity and insufficient disk space do not break existing installations; manual selection and offline static analysis remain available.
- [ ] After installation, re-run version checks and make the tool available for selection without restarting the computer or editing global PATH.
- [ ] Test absent Java only, absent Maven only, both absent, denied install, failed checksum, cancelled download and already-installed scenarios.

#### T05 — Implement switchable Java/Maven analysis profiles (P0)
**Depends on:** T03, T04  
**Deliverable:** Profiles such as Java 8 and Java 21 with isolated subprocess environments.

- [ ] Create two named profiles with independent JDK path, Maven path, Maven settings file, optional local repository and active project profiles.
- [ ] Selecting Java 8 or Java 21 changes the Java executable and subprocess JAVA_HOME/PATH only; existing global environment remains unchanged.
- [ ] Validate Maven's effective Java runtime via Maven version output. A Java 8 profile must not select a Maven release requiring a later Java version.
- [ ] Consecutive runs Java 8 → Java 21 → Java 8 report the correct runtime for each run and retain appropriate settings.
- [ ] The UI clearly distinguishes the JDK used to run Maven, compiler target/release from project configuration, and observed artifact bytecode.

#### T06 — Implement desktop shell and first-run wizard (P0)
**Depends on:** T04, T05  
**Deliverable:** Launchable GUI with prerequisites page, project picker, analysis profile selector and preferences.

- [ ] After venv setup, the application starts even with Java and Maven absent; the GUI reports the same configuration and prerequisite readiness as bootstrap.
- [ ] User can invoke the shared setup service to install, locate manually, skip optional tools, retry setup or proceed with static-only mode; the GUI is not a second independent installer.
- [ ] Selected configuration persists across restarts and can be changed through Settings.
- [ ] After initial script-based setup and launch, normal analysis, navigation and settings require no command-line interaction and are keyboard accessible.
- [ ] Windows and Linux launch smoke tests pass.

#### T07 — Establish execution safety and evidence contract (P0)
**Depends on:** T06  
**Deliverable:** Typed result schema, subprocess service, progress/cancellation, redaction and local logs.

- [ ] Each observation carries source type, provenance (path/coordinate/log reference), tool version where applicable and status (verified, inferred, unknown, failed or not run).
- [ ] Subprocesses use argument lists, explicit working directories, selected environment, timeouts, bounded output and cancellation of child processes.
- [ ] No Maven execution without explicit approval; static analysis parses XML with unsafe entity expansion/external references disabled.
- [ ] Analysis logs redact configured secret fields and distinguish complete, partial, cancelled and failed runs.
- [ ] Before/after hashes of fixture project files match for all default operations; logs and outputs are written outside source.

**M0 exit:** Both platforms can launch the tool, run static-only mode without Java/Maven, and configure and switch verified Java 8/21 toolchains.

### M1 — Maven project and dependencies

#### T08 — Discover project and module structure (P0)
**Depends on:** T07  
**Deliverable:** Scanner and normalized project/module model.

- [ ] Select root folder, discover root POM and declared child modules recursively; show packaging, coordinates and relative paths.
- [ ] Distinguish reactor modules from unrelated POMs; collect profile-specific modules as conditional unless the profile is confirmed active.
- [ ] Handle duplicate paths, missing POMs, cyclic module references, symlinks and invalid XML without a crash.
- [ ] Every fixture module and declared module edge matches its expected inventory.

#### T09 — Parse Maven POMs and inheritance (P0)
**Depends on:** T08  
**Deliverable:** POM parser for coordinates, properties, parent relationships, dependency management, plugins and profiles.

- [ ] Extract groupId/artifactId/version/packaging, parent coordinates, dependency declarations, properties, BOM imports, repositories, plugin declarations and profile conditions.
- [ ] Resolve locally available parent/property inheritance with cycle detection and retain original source location.
- [ ] Distinguish dependencyManagement from actual dependencies and pluginManagement from executed plugins.
- [ ] Unresolved expressions, external parents and missing BOMs remain marked unresolved rather than guessed.
- [ ] Tests cover inherited versions, property overrides, missing parents, BOM imports and profile-specific values.

#### T10 — Build declared dependency graph (P0)
**Depends on:** T09  
**Deliverable:** Static module/library graph model.

- [ ] Each declared dependency edge includes declaring module, group/artifact coordinates, declared/effective-known version, scope, optional flag and exclusions.
- [ ] Internal module relationships are identified separately from external dependencies.
- [ ] Version placeholders and omitted managed versions remain explicit.
- [ ] Graph supports direct dependencies, reverse references and all available paths without claiming static graph includes all transitive libraries.

#### T11 — Integrate optional Maven resolution (P0)
**Depends on:** T10  
**Deliverable:** Consent-gated Maven adapter for effective POM and dependency tree output.

- [ ] Use selected Maven/JDK profile, supplied settings, repository configuration and profiles; offline is default when resolution is authorized.
- [ ] Execute version-pinned, supported Maven goals with structured output when available; identify cache/plugin requirements and retain raw evidence.
- [ ] Maven execution risk is displayed before approval. Default run uses a temporary copied project where feasible; warn that this is not a security sandbox.
- [ ] On missing dependencies/plugins or blocked repositories, show resolution failure and retain static results; never silently retry online.
- [ ] User may explicitly opt into network resolution; no credentials printed in diagnostics.
- [ ] Resolved dependency tree matches an independently captured Maven tree for fixture modules and the selected active profiles.

#### T12 — Implement transitive paths and version conflict analysis (P0)
**Depends on:** T11  
**Deliverable:** Dependency path explorer, conflict and mediation engine based on resolved evidence.

- [ ] For a selected library, display the direct and transitive paths known from Maven evidence and requesting modules.
- [ ] Separate actual resolved version from conflicting requested versions and omitted dependencies; classify evidence limitations.
- [ ] Show scopes, optional/excluded edges and unavailable conflict details accurately rather than infer omitted paths.
- [ ] Fixtures demonstrate managed versions, exclusions, transitive dependencies and conflicting versions against Maven output.

#### T13 — Implement Maven build configuration inventory (P0)
**Depends on:** T09, T11  
**Deliverable:** Build plugin, compiler, packaging and active-profile views.

- [ ] Display compiler source/target/release, inherited configuration and effective Java-related settings where available.
- [ ] Inventory plugin coordinates, versions, executions and phases from declared/effective evidence; show plugin dependencies separately from application dependencies.
- [ ] Distinguish compile-time, runtime, test and provided dependency scopes.
- [ ] User can inspect declared vs Maven-effective configuration for a module.

#### T14 — Validate Maven explorer milestone (P0)
**Depends on:** T08–T13  
**Deliverable:** Fixture corpus and repeatable local integration test results.

- [ ] Fixtures include multi-module projects, parent inheritance, BOMs, profiles, external/transitive dependencies, version conflicts, exclusions, plugin configuration and partial/offline resolution.
- [ ] Static and resolved views match expected fixture values; missing inputs produce clear unknown or partial states.
- [ ] Run against the synthetic Java upgrade project, verify module inventory and spot-check dependencies using independently produced Maven evidence.
- [ ] All M0 and M1 regression tests pass on both supported platforms.

**M1 exit:** Engineer can reliably understand Maven structure and dependency resolution without needing an IDE or modifying source.

### M2 — Interactive architecture and artifact inspection

#### T15 — Build interactive graph visualization (P0)
**Depends on:** T14  
**Deliverable:** Embedded locally bundled Cytoscape.js graph UI.

- [ ] Graph renders modules, libraries and typed edges distinctively; selecting nodes opens evidence/details.
- [ ] Pan, zoom, fit, search, expand/collapse, incoming/outgoing edges and filters by module/scope/version are functional.
- [ ] Highlight all available dependency paths for a selected library without incorrectly labeling incomplete paths as exhaustive.
- [ ] Graph assets load with network disabled and no remote CDN; loading invalid project data cannot execute injected HTML/script.
- [ ] A graph with 500 nodes/2,000 edges remains navigable on the documented reference machine; larger graphs support filtering or lazy expansion.

#### T16 — Build project and dependency table/detail views (P0)
**Depends on:** T15  
**Deliverable:** Project tree, sortable/filterable dependency inventory and details pane.

- [ ] Search by coordinate, package name, version and module; filters synchronize with graph selection.
- [ ] Direct/transitive status, scope, resolution state and module usage are visible and sortable.
- [ ] Selected item shows Maven evidence and original source locations when available.
- [ ] Empty, loading, cancelled and partial-result views remain explicit and usable.

#### T17 — Inspect build artifacts and packaged libraries (P0)
**Depends on:** T07, T14  
**Deliverable:** JAR/WAR/EAR inventory scanner.

- [ ] Inspect existing artifacts in project targets or user-selected paths without extracting into the project or executing them.
- [ ] Inventory manifests, class files, embedded JARs, WEB-INF/lib, WEB-INF/classes and EAR modules when present.
- [ ] Calculate SHA-256 and identify available artifact coordinates without guessing from filenames alone.
- [ ] Handle corrupted archives, zip bombs, nested archive size/depth limits and missing artifacts safely.
- [ ] Distinguish packaged contents from Maven-declared/resolved dependencies; fixtures verify provided/test libraries are not incorrectly reported as bundled.

#### T18 — Detect duplicate classes and bytecode compatibility (P0)
**Depends on:** T17  
**Deliverable:** Class index, duplicate findings, bytecode summary.

- [ ] Report fully qualified class names appearing in multiple archives, with archive locations and identical/different hashes where measured.
- [ ] Handle multi-release JAR variants separately so versioned entries are not falsely reported as duplicates.
- [ ] Parse class file major versions from headers and verify known Java 8 (52) / Java 21 (65) fixtures.
- [ ] Archive findings have precise evidence and do not claim classloader failure merely because duplicate classes exist.

#### T19 — Analyze Java source/package relationships (P1)
**Depends on:** T14, T16  
**Deliverable:** Lightweight syntax-aware Java scanner and package relationship view.

- [ ] Discover packages, imports, classes/interfaces and source roots; distinguish production, test and generated sources where identifiable.
- [ ] Build package/module reference edges with source file and line evidence.
- [ ] Ignore misleading comments/string literals; unresolved symbols and wildcard imports are labeled incomplete.
- [ ] Static source references are not represented as a definitive call graph or actual runtime traffic.

#### T20 — Discover application integration technologies (P1)
**Depends on:** T17, T19  
**Deliverable:** Evidence-backed technology and integration view.

- [ ] Detect REST (e.g. JAX-RS), SOAP/JAX-WS/CXF, OData/Olingo, JMS/ActiveMQ/Artemis, JDBC and ORM (JPA/Hibernate) indicators when present.
- [ ] Correlate source annotations/imports, relevant config descriptors and dependency evidence; a dependency alone indicates presence, not use.
- [ ] Extract endpoints, JNDI names and persistence units where configured and safe to display; redact credentials and sensitive URLs.
- [ ] Render application-to-component relationships as configured/static/inferred; do not invent external connections or claim they are reachable.
- [ ] Fixture tests cover positive and negative detections for each technology.

#### T21 — Validate interactive architecture milestone (P0)
**Depends on:** T15–T20  
**Deliverable:** Local architecture inspection and graph usability test report.

- [ ] All required views work against the synthetic project and deterministic fixtures.
- [ ] User can navigate from module to dependency path to packaged class evidence within the application.
- [ ] Re-run graph view fully offline; verify no external data request.
- [ ] Confirm archive/class findings against independently inspected fixture artifacts.
- [ ] Verify UI remains responsive during long analyses, and cancellation leaves valid partial results.

**M2 exit:** A user can visualize project structure, dependency pathways, packaged libraries and integration technologies.

### M3 — Java compatibility and optional runtime evidence

#### T22 — Add JDK compatibility analysis (P0)
**Depends on:** T05, T18  
**Deliverable:** JDK analysis adapters and compatibility evidence view.

- [ ] Discover jdeps and jdeprscan capabilities for each installed JDK; run only supported commands after consent.
- [ ] Capture JDK internal API references, unresolved references and deprecated API findings where the selected tool supports them.
- [ ] Use supplied artifact classpaths and correct target/multi-release options where applicable; record actual command, tool version and limitations.
- [ ] Missing artifacts, unavailable tools and incomplete classpaths appear as not analyzed or partial, not pass.
- [ ] Fixtures demonstrate known incompatibility, deprecated/internal API evidence and a clean case.

#### T23 — Add explicit Java 8 vs Java 21 inspection workflow (P0)
**Depends on:** T05, T22  
**Deliverable:** Version comparison setup and per-run provenance.

- [ ] Execute the same available evidence analysis using Java 8 and Java 21 profiles without changing project source.
- [ ] Distinguish Maven JVM, compiler target, observed bytecode, API checks and runtime observations in the report.
- [ ] Flag unsupported class file versions relative to selected target; lower bytecode version alone never guarantees compatibility on a newer Java runtime.
- [ ] Java 8-specific unavailable commands are marked not supported; supported tools use compatible arguments.
- [ ] Sample runs preserve separate toolchain configurations and logs.

#### T24 — Inspect WebLogic deployment descriptors and provided APIs (P1)
**Depends on:** T17, T20  
**Deliverable:** Application-server configuration evidence view.

- [ ] Parse available web.xml, weblogic.xml, weblogic-application.xml and related deployment descriptors without executing them.
- [ ] Display classloading preference declarations, library references, deployment modules and configured resources where present.
- [ ] Mark provided-scope dependencies and identify candidate server-supplied APIs only when supported by descriptor/catalog evidence.
- [ ] Distinguish application-packaged libraries from separately supplied server libraries; no automatic server dependency download is claimed.
- [ ] Application-server features are optional and do not affect non-WebLogic projects.

#### T25 — Import server and runtime evidence (P1)
**Depends on:** T24  
**Deliverable:** Read-only import of user-selected server library inventories, classloading logs and test outputs.

- [ ] Identify server inventory libraries and correlate duplicate/app-provided candidates with archive evidence.
- [ ] Display observed class origin/classloader only when logs or supplied runtime probes support that observation.
- [ ] Attribute evidence to its run, Java version, WebLogic version and application identity if available.
- [ ] Unsupported or missing logs remain explicitly unknown; user can still inspect static candidates.
- [ ] Include sample evidence for reflective-access failure or class/provider conflict, with a clear distinction between observed error and inferred cause.
- [ ] Tool does not start WebLogic, edit domains, deploy applications or require Docker.

#### T26 — Validate Java migration and runtime evidence milestone (P0)
**Depends on:** T22–T25  
**Deliverable:** Validation report with Java 8 and Java 21 evidence runs.

- [ ] Inspect synthetic Java 8 baseline and Java 21 target using the corresponding profiles.
- [ ] Use existing archived artifacts, test results and runtime evidence where available, or ask user to supply them.
- [ ] Independently verify selected bytecode, dependency and runtime findings against the actual supplied evidence.
- [ ] Known Experiment B regressions are represented only if imported evidence supports them; absence of evidence is not reported as absence of failures.
- [ ] Demonstrate that switching back to Java 8 does not change global Java configuration or either project branch.

**M3 exit:** The tool provides evidence-driven Java compatibility insight and optional WebLogic investigation without claiming an automatic migration.

### M4 — Snapshot comparison, reporting, release

#### T27 — Implement persistent analysis snapshots (P0)
**Depends on:** T07, T21, T26  
**Deliverable:** SQLite snapshot store, schema migrations and history UI.

- [ ] Save each run with timestamp, source fingerprint, selected profiles, actual tool versions, active Maven settings identity (no secrets), evidence coverage and normalized results.
- [ ] Previously saved sessions can be reopened without rerunning Maven or accessing the original project.
- [ ] Atomic writes prevent corrupt committed snapshots on cancellation/failure; partial runs are explicitly labeled.
- [ ] Repeat identical inputs yield the same normalized result fingerprint excluding run metadata/time.
- [ ] Provide deletion of local snapshots and test schema upgrade from previous version.

#### T28 — Implement two-snapshot comparison (P0)
**Depends on:** T27  
**Deliverable:** Side-by-side comparison and changed-node graph.

- [ ] Show module additions/removals, library additions/removals/version/scope changes, artifact changes and findings differences.
- [ ] Compare Java 8 vs Java 21 snapshots or independent project versions without requiring Git checkout or branch changes.
- [ ] Display changed active profiles, JDK/Maven versions, resolution mode and source identity.
- [ ] Differences in coverage are explicit: not analyzed in one run must not become a false removal or fix.
- [ ] Golden fixture comparison matches the expected change set, including identical-input no-change case.

#### T29 — Export reports and portable analysis data (P0)
**Depends on:** T28  
**Deliverable:** Offline HTML report, versioned JSON export and CSV dependency inventory.

- [ ] Export contains project/module overview, dependencies, findings, comparison (when selected), toolchain metadata and coverage/limitations.
- [ ] HTML opens locally without network; reports escape untrusted project values and do not contain executable project content.
- [ ] JSON schema version and stable identifiers are present; validate output with automated tests.
- [ ] CSV opens correctly with Unicode and protects against spreadsheet formula injection.
- [ ] Default exports omit credentials, environment secrets and sensitive absolute host paths where possible; user controls destination.

#### T30 — Finalize reproducible venv bootstrap and release scripts (P0)
**Depends on:** T29  
**Deliverable:** Versioned source release and native bootstrap/launch/test scripts.

- [ ] Both bootstrap scripts install and validate Python dependencies including PySide6/Qt WebEngine into `.venv`, verify bundled graph assets, invoke the shared toolchain setup engine, and exit with clear readiness results.
- [ ] On clean supported machines without Python, Java or Maven, bootstrap guides Python installation first, then creates the venv and installs or locates Java/Maven as approved. It can resume after manual prerequisite installation.
- [ ] User can install or select compatible Java/Maven tools through bootstrap, or skip Java/Maven and launch in static-only mode; rerunning bootstrap does not download already-valid tools.
- [ ] Release includes pinned dependencies, version identification, third-party notices, verified toolchain catalog, setup/cleanup instructions and both native launch scripts.
- [ ] Confirm `.venv` is project-local and gitignored; application settings, snapshots and managed Java/Maven tools live in per-user data directories outside the source repository. Cleanup preserves user data and tools unless explicitly requested.
- [ ] Linux documentation identifies required system GUI/runtime dependencies; bootstrap or launch checks them and prints explicit distro-appropriate guidance.

#### T31 — Execute cross-platform end-to-end acceptance tests (P0)
**Depends on:** T30  
**Deliverable:** Test evidence for Windows and Linux, results and known limitations.

- [ ] Repeat clean startup, missing-prerequisite setup (including offline/denied/failed scenarios), project selection, static scan and authorized Maven scan.
- [ ] Run Java 8 → Java 21 → Java 8 selection, check actual executable/runtime outputs and verify unchanged global environment.
- [ ] Inspect synthetic project graphs, artifact inventory, findings, optional runtime evidence, snapshot comparison and exports.
- [ ] Execute all unit, integration, regression and UI smoke tests through platform-local scripts; zero failing required tests.
- [ ] Verify fixture and synthetic repository source hashes/status unchanged by default analysis; scan captured outputs for seeded secret values.
- [ ] Record tool/OS versions, commands, actual pass/fail/skip counts, timings, evidence paths and reproduction steps. Every skip has a reason and impact.

#### T32 — Document and release v1.0 (P0)
**Depends on:** T31  
**Deliverable:** Release artifacts, README, user guide, developer guide and test report.

- [ ] README explains features, supported environments, setup, Java/Maven selection, offline usage and known limitations.
- [ ] Local bootstrap/run/test commands work from a fresh clone on both documented platforms.
- [ ] Release notes state which features are implemented/verified and which remain deferred; no unverified compatibility or runtime claims.
- [ ] Git working tree is clean; logical commits are present; a release tag references the tested revision.
- [ ] User can clone or extract the versioned source release, run the platform bootstrap and launch scripts, select a Java project, and analyze it without manually installing Python libraries.

**M4 exit:** A fresh clone can be configured, launched and tested with the two platform-specific script sets. No installer/executable packaging or CI/CD is required.


## 7. Mandatory bootstrap contract

Keep platform scripts thin. They handle initial Python discovery, virtual environment creation and invocation of the shared Python configuration engine. Avoid duplicating Java/Maven installation logic between PowerShell and Bash.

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

These are the **planned command interfaces**, not already implemented scripts. The repository URL is a placeholder for the actual GitHub repository.

### Bootstrap execution sequence

| Step | Action | Failure behavior |
|---|---|---|
| 1 | Resolve repository root from script location; detect OS and CPU architecture | Stop with supported-platform message |
| 2 | Discover supported Python; offer supported installation/manual guidance if absent | Stop safely; allow rerun once Python is installed |
| 3 | Create or validate local `.venv` using the chosen interpreter | Explain missing venv support/disk/permission issues |
| 4 | Install pinned Python dependencies into `.venv`; check imports | Report dependency failure; offline wheelhouse option if supplied |
| 5 | Run shared setup command with the venv Python | Report setup engine failure without corrupting valid configuration |
| 6 | Scan and validate existing JDK/Maven installations | List missing/invalid tools |
| 7 | Ask for consent to acquire missing selected toolchains; validate integrity before installing | Offer manual selection or static-only mode |
| 8 | Create or refresh Java 8/Java 21 profiles and verify Maven's effective JVM | Mark incompatible or incomplete profiles unavailable |
| 9 | Print a readiness summary and exact launch command | Distinguish full, static-only and blocked readiness |

Implementation details:

- Windows invokes `.venv\Scripts\python.exe`; Linux invokes `.venv/bin/python`. Neither requires globally activating the venv or changing execution policies.
- Python package installation must use the venv interpreter's `-m pip`. Pin dependencies and record the lockfile revision. Support per-platform dependency locks if required.
- User-supplied offline wheelhouse, existing JDK/Maven installations and local archives are supported; bootstrap cannot magically install absent dependencies without connectivity or local packages.
- Store downloaded verified JDK/Maven versions side by side under the application-managed per-user tools directory. Acquire them only with user permission.
- Project root and tools directories must not need administrator access in the normal case. Where OS prerequisites require elevation, provide instructions instead of escalating automatically.
- Toolchain changes affect only app subprocesses. No global modifications to Java/Maven configuration.
- `run.ps1` / `run.sh` start the GUI; if the venv is missing, point to bootstrap rather than installing silently.
- `test.ps1` / `test.sh` run the same pytest suite with the same venv.
- Gitignore `.venv/`, caches, temporary artifacts and local configuration containing machine-specific paths.

## 8. Required acceptance test matrix

| Scenario | Expected result |
|---|---|
| Clean Windows/Linux; supported Python installed | Bootstrap creates venv and launches GUI |
| Python absent or unsupported | Clear install guidance; rerunnable setup |
| Linux Python venv support missing | Explain missing prerequisite and platform-appropriate remedy |
| Java missing, Maven present | Offer Java installation or manual selection |
| Maven missing, Java present | Offer compatible Maven installation or manual selection |
| Java and Maven both absent | Consent-based acquisition or static-only mode |
| No network and no local dependencies | Clearly report what cannot be installed; never claim setup completed |
| No network with local wheelhouse/cache and toolchain archives | Bootstrap succeeds using supplied local resources |
| Corrupt toolchain download | Refuse extraction/install; retain existing working tools |
| Re-run bootstrap | Reuse valid venv/dependencies/toolchains |
| Source path contains spaces/Unicode | Setup, scan and launch succeed |
| Java 8 → Java 21 → Java 8 | Correct effective Maven JVM each time; global state unchanged |
| Offline Maven cache incomplete | Preserve static analysis, explain resolver failure |
| POM contains untrusted plugin/extensions | No execution without approval |
| Large/invalid source or archive | Bounded scan, diagnostics, responsive UI |
| No existing build artifacts | Artifact/bytecode analysis marked not run |
| Duplicate classes and mixed bytecode | Correct evidence-backed findings |
| WebLogic without runtime logs | Static observations only; runtime origin unknown |
| Compare complete vs partial snapshot | Coverage difference visible; no false removals |
| Export with malicious labels or seeded secret | Escaped values; secrets absent from default output |

## 9. Definition of done for every task

- Acceptance checklist completed with automated or documented manual test evidence.
- All existing required tests pass locally; no unrelated changes.
- Code uses maintainable interfaces, typed models, explicit errors and appropriate resource limits.
- Source repository remains untouched by default analysis; security-sensitive behavior requires explicit authorization.
- README or user-facing help updated when workflow changes.
- Logical Git commit with task ID and a concise summary; no credentials or generated machine-specific files committed.
- Task marked DONE only after actual verification; mark BLOCKED with reason if any required acceptance item fails.

## 10. Suggested local execution and verification cadence

1. Implement one task or a small cohesive task group.
2. Run the platform test script and the relevant manual acceptance checks.
3. Save test output in a gitignored local evidence directory.
4. Review the change and commit with the corresponding task ID.
5. At each milestone, test from a clean clone on both Windows and Linux.
6. Share a concise milestone result: tasks completed, test counts, test commands, evidence locations, blockers and next task.

Do not introduce a pipeline, hosted runner or deployment automation. A Windows machine and a Linux machine (local VM acceptable for validation) are needed to verify the two platform flows.

## 11. Planning estimate and decisions

The task sequence is a planning baseline, not a delivery commitment. Start with M0 and M1 as the minimum usable explorer before undertaking further architecture and runtime analysis. The graph/UI and cross-platform/enterprise setup cases are substantial; reassess scope after the first real project scan.

Decisions to confirm during T01:

- Supported Windows/Linux versions and JDK distributions.
- Exact Python version and tested Maven release(s) compatible with both Java profiles.
- Approved external repositories, proxy/custom CA requirements and offline artifact/wheelhouse provisioning.
- Reference machine and performance thresholds; the initial graph target in T15 is provisional.
- Optional P1 items to include in first release. If deferred, update dependent milestone acceptance gates explicitly rather than silently marking them passed.

No implementation or tests have been executed by producing this plan. Every task remains TODO.
