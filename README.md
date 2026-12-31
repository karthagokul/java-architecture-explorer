# Java Architecture Explorer (`v2.0.0`)

An offline, read-only **command-line tool** implemented strictly with **Python's standard library** that analyzes Java/Maven projects and generates one complete, self-contained HTML report.

No desktop GUI, no internet access, and no third-party Python packages (`pip install` is not required).

## Requirements

- **Python 3.10 or newer** must be available on the machine (this repository does not bundle a Python runtime).
- **Zero third-party Python packages** — uses only Python's standard library (`argparse`, `xml.etree.ElementTree`, `xml.parsers.expat`, `zipfile`, `sqlite3`, `html`, `json`, `pathlib`, `hashlib`, `subprocess`, `unittest`).
- **Java and Maven are optional:** Static analysis works without Java or Maven installed. Existing local JDK/Maven installations can be used when explicitly approved for optional Maven dependency resolution or JDK compatibility checks.

## Quick Start

### Windows (PowerShell)

```powershell
# Using the helper script (checks Python 3.10+ and sets PYTHONPATH automatically):
.\scripts\run.ps1 analyze "C:\path\to\java-project" --profile java21 --output report.html

# Or directly with Python:
$env:PYTHONPATH = "src"
python -m java_architecture_explorer analyze "C:\path\to\java-project" --profile java21 --output report.html
```

### Linux (Bash)

```bash
# Using the helper script:
bash scripts/run.sh analyze /path/to/java-project --profile java21 --output report.html

# Or directly with Python:
PYTHONPATH=src python3 -m java_architecture_explorer analyze /path/to/java-project --profile java21 --output report.html
```

### Common CLI Options

```text
python -m java_architecture_explorer analyze <project_root> [OPTIONS]

  -o, --output <file>           Output HTML report path (default: ./<project>-architecture-report.html)
  -p, --profile <label>         Profile label, e.g. java8, java21 (default: static-only)
  --maven-profiles <p1,p2>      Optional comma-separated active Maven POM profiles
  --approve-maven               Explicitly approve running local Maven (-o dependency:tree, effective-pom)
  --approve-jdk-checks          Explicitly approve running local jdeps / jdeprscan on archives
  --java-home <path>            Explicit local JDK folder or java executable for approved checks
  --maven-path <path>           Explicit local Maven folder or mvn executable for approved checks
  --artifacts <path>            Additional JAR/WAR/EAR file or directory to inspect (repeatable)
  --server-inventory <path>     Optional server library inventory file (read-only, repeatable)
  --runtime-log <path>          Optional JVM or app-server runtime/classloading log (read-only, repeatable)
  --json-output <file>          Optional redacted portable JSON report output
  --csv-output <file>           Optional formula-safe UTF-8-SIG dependency CSV output
  --save-snapshot               Persist normalized snapshot to local SQLite store
  --timeout <seconds>           Timeout for approved external tool invocations (default: 120)
  -v, --verbose                 Show step-by-step progress in the terminal
```

Inspect local Python, Java, and Maven availability without modifying anything:

```powershell
.\scripts\run.ps1 doctor
```

### Exit Codes

- `0` — Complete analysis; standalone HTML report generated.
- `2` — Partial analysis (for example, an approved optional Java/Maven check was unavailable or no POMs were found); static analysis completed and the HTML report was still generated.
- `1` — Failure (invalid arguments, missing project folder, or unrecoverable error).

## What the Standalone HTML Report Contains

The generated HTML report is a **single offline file** with embedded CSS, an inline SVG Maven module relationship diagram, native `<details>`/`<summary>` expandable sections (fully readable even with JavaScript disabled), and lightweight vanilla JS search/filtering. It uses strict CSP (`default-src 'none'`), zero external URLs/CDNs/fonts, full HTML escaping, and automatic secret/host-path redaction.

Sections included:

1. **Project Summary** — status (`Ready`, `Attention Required`, `Incomplete`), counts, profile label, compiler source/target, bytecode summary, generation timestamp, and analyzer version.
2. **Maven Modules & Module Relationships** — inline SVG module diagram + module inventory table.
3. **Dependencies Grouped by Scope** — `compile`, `runtime`, `provided`, `test` with search, filter, and POM provenance.
4. **Maven Parent, BOM & Compiler Configuration Findings** — compiler `source`/`target`/`release`, parent POMs, BOM imports, unresolved property expressions, and plugins.
5. **Existing JAR, WAR & EAR Inventory** — read-only inspection via `zipfile` with verified coordinates from `pom.properties`/manifest (never guessed from filenames).
6. **Java Class-File Versions** — bytecode major version distribution (`52` Java 8, `65` Java 21, etc.) and multi-release JAR entries.
7. **Duplicate Classes Grouped by Library & Severity** — `Critical` (differing bytecode), `Important` (distinct libraries), `Informational` (same library across archives), plus expandable searchable full class list.
8. **Detected Integration Technologies** — REST, SOAP, OData, JMS, JDBC, JPA/ORM with explicit evidence basis and credential redaction.
9. **Optional Application-Server Findings** — WebLogic findings shown only when descriptors, server inventory, or runtime logs are detected/supplied.
10. **Optional Java Compatibility & Maven Resolution Results** — approved `jdeps`/`jdeprscan` and Maven conflict/mediation findings with redacted command output.
11. **Evidence Sources, Unknowns, Skipped Checks & Limitations** — explicit coverage status separating declared, Maven-resolved, archive-observed, statically inferred, and runtime-observed evidence.

## Running Tests

Uses Python's built-in `unittest` framework (no `pytest` required):

```powershell
# Windows
.\scripts\test.ps1

# Linux
bash scripts/test.sh
```

## Safety Guarantees & Limitations

- **Read-only:** Never modifies analyzed source files, POMs, Git state, or global `PATH`/`JAVA_HOME`/`MAVEN_HOME`.
- **100% offline:** Never downloads Python packages, Java, Maven, or project dependencies.
- **No silent execution:** Never runs Maven wrappers, Maven plugins, or JDK tools without explicit CLI approval (`--approve-maven` / `--approve-jdk-checks`).
- **XML & archive hardening:** Expat safety validation disables DTD, XXE, and entity expansion before parsing; archive inspection blocks path traversal, zip bombs, excessive nesting, and excessive entry counts without extracting to disk.
- **Platform verification note:** Windows test execution is verified live; Linux `.sh` scripts are verified for LF line endings and non-downloading contract checks and require a Linux host for live OS execution.

## Documentation

- [Java_Architecture_Explorer_Project_Plan.md](Java_Architecture_Explorer_Project_Plan.md) — Current CLI-only plan (`C01 → C10`) and rationale for removing the v1.0 GUI
- [PROGRESS.md](PROGRESS.md) — Implementation and test verification log
- [docs/USER_GUIDE.md](docs/USER_GUIDE.md) — CLI usage, optional Java/Maven checks, and report walkthrough
- [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md) — Stdlib architecture, invariants, and testing
- [docs/SUPPORT_MATRIX.md](docs/SUPPORT_MATRIX.md) — Supported platforms, Python baseline, and safety limits
- [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) — Offline policy, evidence separation, and security model
- [docs/TEST_POLICY.md](docs/TEST_POLICY.md) — `unittest` suite structure and verification standards
