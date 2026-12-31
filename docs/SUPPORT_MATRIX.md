# Support Matrix (`v2.0.0`)

## Supported Platforms

| Platform | Support Status | Notes |
|---|---|---|
| Windows (`x86_64`) | Supported & verified live | PowerShell `.\scripts\run.ps1` and `.\scripts\test.ps1` verified live |
| Linux (`x86_64`) | Supported (Bash scripts provided) | `scripts/run.sh` and `scripts/test.sh` use LF line endings; live OS test requires a Linux host |

## Runtime Requirements

| Component | Requirement |
|---|---|
| Python | **Python 3.10 or newer** (must be pre-installed; not bundled) |
| Third-party Python packages | **None** (100% Python standard library) |
| Network / Internet | **Not required** (100% offline) |
| Java / Maven | **Optional** — static analysis runs without Java or Maven; local JDK 8/11/17/21 and Maven 3.6+ can be used for approved optional checks |

## Safety Limits

- **XML parsing:** 25 MiB default max file size; DTD, XXE, and entity declarations strictly forbidden via Expat handlers.
- **Archive inspection:** Read-only `zipfile` inspection without extraction to disk; protects against path traversal, compression-ratio zip bombs, excessive nesting depth, and excessive entry counts.
- **Optional external commands:** Argument arrays only (`shell=False`), bounded timeout (default `120s`), bounded stdout/stderr capture, and process-tree termination.
