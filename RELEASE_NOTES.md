# Release Notes — v1.0.0

## Implemented and Verified Capabilities

- **M0 (T01–T07):** Windows/Linux `.venv` bootstrap/run/test scripts, pinned `requirements.lock`, cross-platform Java/Maven discovery (`C:\tools` + bounded configurable search dirs), safe non-executing Maven wrapper detection, verified portable JDK/Maven installation assistant (checksum + zip-slip/zip-bomb + cancellation + offline fallback), switchable isolated Java 8 / Java 21 profiles, PySide6 desktop shell & first-run wizard, and core execution safety / evidence / redaction / XXE-safe XML contract.
- **M1 (T08–T14):** Recursive Maven module discovery (reactor, conditional profile, unrelated POMs), POM/parent/BOM inheritance parser, NetworkX declared dependency graph, consent-gated offline-first Maven resolver, `-Dverbose` transitive path & conflict mediation engine, declared vs effective build config inventory, and deterministic multi-module fixture corpus.
- **M2 (T15–T21):** Locally bundled Cytoscape.js v3.30.4 (MIT, SHA-256 verified, zero CDN, CSP-locked, XSS-escaped, 500-node/2,000-edge benchmarked), synchronized project tree & dependency table UI, JAR/WAR/EAR inspector (zip-bomb/traversal protected, no filename guessing), multi-release-safe duplicate class & bytecode 52/65 inspector, syntax-aware Java source/package scanner (P1), and evidence-backed REST/SOAP/OData/JMS/JDBC/JPA integration scanner (P1).
- **M3 (T22–T26):** Consent-gated `jdeps`/`jdeprscan` adapters (marking `jdeprscan` `not_supported` on Java 8), explicit 5-axis Java 8 vs Java 21 workflow, safe WebLogic descriptor inspector (P1), and read-only server/runtime evidence importer distinguishing observed errors from inferred causes (P1).
- **M4 (T27–T32):** Atomic SQLite `SnapshotStore` with `v1 → v2` migration, coverage-aware two-snapshot comparator (never converting `not_run` into false removals/fixes), offline HTML / versioned JSON / formula-safe Unicode CSV exporters with secret & host-path redaction, and full local acceptance test suite.

## Known Limitations and Unverified Items

- **Linux Live Execution:** `scripts/bootstrap.sh`, `scripts/run.sh`, and `scripts/test.sh` have passed `bash -n` syntax validation, LF line-ending verification, and automated contract checks on Windows, but live runtime execution on a physical/VM Linux `x86_64` host remains to be run on a Linux machine (tracked in `PROGRESS.md`).
- **Synthetic Java Upgrade External Repo:** Automated integration tests run against deterministic multi-module fixtures inside `tests/fixtures/`; validation against an external Synthetic Java Upgrade repository should be run locally by pointing the app at that external path.
- **Out of Scope in v1.0:** Gradle/non-Maven builds, macOS/ARM64 targets, native binary installers (PyInstaller), automated source/POM mutation, Docker/WebLogic orchestration, and CI/CD pipelines.
