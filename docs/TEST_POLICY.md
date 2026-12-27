# Test Policy and Verification Standards

This document defines the testing strategy, required coverage matrix, execution rules, and evidence rules established in **T01**.

## 1. Execution Rules

1. **Project-Local `.venv` Only:** Starting in **T02**, all automated tests execute through the project-local virtual environment using:
   - Windows: `.\scripts\test.ps1` (invokes `.venv\Scripts\python.exe -m pytest`)
   - Linux: `bash scripts/test.sh` (invokes `.venv/bin/python -m pytest`)
   Both scripts run the exact same test suite and exit with a non-zero exit code on any failure.
   *(During T01, before `.venv` bootstrap exists, baseline repository tests run with Python standard-library `unittest` without installing or importing any global third-party packages.)*
2. **No Silent Skips or Fake Passes:** A task is marked `DONE` only after every acceptance criterion is verified with concrete automated or documented manual evidence. Any skipped test must document an explicit reason and impact.
3. **Read-Only Invariant Verification:** Automated tests hash fixture directories (SHA-256 of every file path and content) before and after analysis runs to verify zero mutations to analyzed repositories.
4. **Local Evidence Storage:** Raw test logs and validation outputs are written to `.local_evidence/` (gitignored). Summary task progress and exact commands/results are recorded in `PROGRESS.md`.

## 2. Test Suite Structure

```text
tests/
  unit/          # Fast, isolated tests for core models, parsers, validators, graph, redaction, exporters
  integration/   # End-to-end tests against deterministic Maven fixture projects and CLI/script flows
  fixtures/      # Deterministic synthetic Maven projects, archives, bytecode samples, WebLogic XML, malicious inputs
  golden/        # Deterministic expected outputs for dependency trees, graphs, comparisons, and reports
```

## 3. Mandatory Acceptance Coverage Matrix

Every scenario below must be covered by automated unit/integration tests as its corresponding task is implemented:

| Scenario | Target Task(s) | Verification Focus |
|---|---|---|
| Missing / unsupported Python | T02, T30, T31 | Bootstrap detects absence before invoking Python and prints clear install guidance |
| Linux missing `python3-venv` | T02, T30, T31 | Bootstrap explains missing prerequisite and distro remedy |
| Missing Java only | T03, T04, T31 | Offers approved Java install or manual selection; existing Maven detected |
| Missing Maven only | T03, T04, T31 | Offers compatible Maven install or manual selection; existing Java detected |
| Both Java and Maven missing | T04, T06, T31 | Consent-gated acquisition or clean static-only mode |
| Offline setup (no cache / with local wheelhouse & archives) | T02, T04, T30 | Fails clearly without local artifacts; succeeds cleanly with local wheelhouse/archives |
| Invalid tool installations / JRE-only / incompatible Maven-JDK | T03, T05 | Rejected with actionable diagnostics; version verified from actual tool output |
| Checksum mismatch / corrupted download / cancelled download | T04 | Refuses extraction; preserves existing working installations |
| Paths with spaces and Unicode characters | T02–T31 | Setup, discovery, scanning, snapshots, and exports succeed |
| Java 8 → Java 21 → Java 8 profile switching | T05, T23, T31 | Correct effective Maven JVM per run; global environment untouched |
| Maven dependency resolution failure / offline cache miss | T11, T12 | Preserves static results; never silently retries online |
| Untrusted POM plugins / extensions / Maven wrappers | T03, T07, T11 | Zero execution without explicit user consent |
| Duplicate classes & multi-release JARs | T17, T18 | Accurate duplicate detection; multi-release entries not falsely flagged |
| Java bytecode versions 52 (Java 8) and 65 (Java 21) | T18, T22, T23 | Accurate class header major version parsing and target compatibility flags |
| WebLogic descriptor parsing & missing runtime logs | T24, T25 | Safe XML parsing; static vs runtime origin strictly separated |
| Snapshot persistence, schema upgrade & two-snapshot comparison | T27, T28 | Complete vs partial coverage differences explicit; no false removals |
| Malicious archives (zip slip / zip bomb), XXE XML, HTML/CSV injection & seeded secrets | T04, T07, T17, T29, T31 | Blocked/escaped/redacted; zero secret leakage in logs or default exports |

## 4. Definition of Done Per Task

1. Implementation meets all task deliverables in `Java_Architecture_Explorer_Project_Plan.md`.
2. Unit and/or integration tests added or updated and executed.
3. Every acceptance criterion checked and verified.
4. `PROGRESS.md` updated with Task ID, implemented items, exact test commands, exact test results, and remaining issues.
5. Repository remains free of `.venv`, caches, `.local_evidence/`, credentials, and unrelated changes.
