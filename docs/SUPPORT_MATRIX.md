# Support Matrix and Baseline Requirements

This document records the authoritative T01 platform, Python, JDK, Maven, and performance baselines for **Java Architecture Explorer**.

## 1. Target Operating Systems and Architectures

| Platform | Supported Releases | CPU Architecture | Notes |
|---|---|---|---|
| Windows | Windows 10 (22H2+) and Windows 11 (22H2, 23H2, 24H2+) | `x86_64` (`AMD64`) | PowerShell 5.1+ / PowerShell 7+ (`pwsh`); no administrator privileges required |
| Linux | Ubuntu 22.04 LTS, Ubuntu 24.04 LTS, Debian 12, RHEL 9 / Rocky Linux 9, Fedora 40+ | `x86_64` (`amd64`) | Bash 4.4+; requires standard desktop GUI/Qt WebEngine system libraries and `python3-venv` |

### Explicitly Deferred Targets (Post-v1.0)
- `arm64` / `aarch64` on Windows and Linux
- macOS (`x86_64` and Apple Silicon)
- Native executable installers (PyInstaller, MSI, AppImage, Flatpak, Snap)

### Linux System GUI / Runtime Prerequisites
Linux desktop environments must provide system libraries required by PySide6 / Qt6 WebEngine and Python virtual environments (exact package names depend on distribution):
- Debian/Ubuntu: `python3-venv`, `libgl1`, `libegl1`, `libxkbcommon-x11-0`, `libdbus-1-3`, `libnss3`, `libxcb-cursor0`, `libxcb-icccm4`, `libxcb-keysyms1`, `libxcb-shape0`, `libxcb-xinerama0`, `libfontconfig1`, `libasound2` (or `libasound2t64` on Ubuntu 24.04)
- RHEL 9 / Rocky 9 / Fedora: `python3`, `mesa-libGL`, `mesa-libEGL`, `libxkbcommon-x11`, `dbus-libs`, `nss`, `xcb-util-cursor`, `xcb-util-wm`, `xcb-util-keysyms`, `fontconfig`, `alsa-lib`

Bootstrap and launch scripts check for missing venv/GUI prerequisites and print distro-appropriate guidance rather than invoking `sudo` automatically.

## 2. Python Runtime Baseline

| Attribute | Specification |
|---|---|
| Supported Python versions | **Python 3.10, 3.11, 3.12** (`>=3.10,<3.13`) |
| Recommended baseline | **Python 3.12.x** (tested compatibility across 3.10–3.12) |
| Environment isolation | Mandatory project-local `.venv` (never installs into or depends on global third-party Python packages) |
| Windows interpreter path | `.venv\Scripts\python.exe` |
| Linux interpreter path | `.venv/bin/python` |
| Core Python libraries | `PySide6` (Qt 6 + Qt WebEngine), `networkx`, `defusedxml`, `pytest` (pinned in `requirements.lock` starting in T02) |
| Graph rendering library | Locally bundled `Cytoscape.js` (MIT license) loaded inside Qt WebEngine with zero external CDN access |

## 3. Supported JDK and Maven Pairings

The application manages **Java 8** and **Java 21** as independent, switchable analysis profiles. Switching profiles modifies only application-launched subprocesses (`JAVA_HOME`, `PATH`, and executable selection) and never alters global OS environment variables or project files.

| Analysis Profile | Chosen Default JDK Distribution & Release | Compatible Maven Releases | Default Catalog Maven Release | Available JDK Compatibility Tools |
|---|---|---|---|---|
| **Java 8** | Eclipse Temurin OpenJDK **8u432-b06** (LTS, HotSpot) | Apache Maven **3.8.x** (requires JDK 7+) and **3.9.x** (requires JDK 8+) | Apache Maven **3.9.9** | `java`, `javac`, `jar`, `jdeps` (`jdeprscan` is unavailable on JDK 8 and explicitly marked `not_supported`) |
| **Java 21** | Eclipse Temurin OpenJDK **21.0.5+11** (LTS, HotSpot) | Apache Maven **3.8.x**, **3.9.x** (requires JDK 8+), and **4.0.x** (requires JDK 17+) | Apache Maven **3.9.9** | `java`, `javac`, `jar`, `jdeps`, `jdeprscan` |

### Compatibility & Validation Rules
1. **JDK vs JRE:** Full JDKs (`javac` present) are required for full compiler/compatibility tool inspection. JRE-only installations are detected and clearly reported as `JRE` with capability limitations.
2. **Maven-to-JDK Enforcement:** Every profile validates Maven's effective runtime JVM via `mvn -version` output rather than trusting directory names.
   - Maven `3.8.x` requires JDK 7+.
   - Maven `3.9.x` requires JDK 8+.
   - Maven `4.0.x+` requires JDK 17+ and **must be rejected** for a Java 8 profile with an actionable diagnostic.
3. **Static-Only Fallback:** If Java, Maven, or both are absent or unconfigured, the application still launches and supports complete static analysis (POM discovery/parsing, declared dependency graphs, source/descriptor scanning, artifact/bytecode inspection, snapshot comparison, and reporting).
4. **Paths with Spaces and Unicode:** All scripts, profile paths, workspace paths, and scanned Java project paths must support spaces and non-ASCII Unicode characters on both Windows and Linux.

## 4. Reference Machine and Provisional Performance Thresholds

| Metric | Provisional Target | Notes |
|---|---|---|
| Reference machine | 4-core `x86_64` CPU, 16 GB RAM, local SSD, 1920x1080 display | Baseline workstation profile |
| Interactive graph responsiveness (T15) | 500 nodes / 2,000 edges navigable without UI freeze; initial layout render <= 3 seconds | Larger graphs enable filtering and lazy expansion controls; provisional pending T15/T21 measurement |
| Default subprocess timeout | 120 seconds (configurable per analysis operation) | Enforced with child-process tree termination on timeout or user cancellation |
| Bounded subprocess output | 10 MiB max captured output per command (truncated with explicit marker) | Prevents memory exhaustion from verbose Maven/JDK output |
| Archive inspection limits (T17) | Max nested depth: 5; max uncompressed bytes per archive: 512 MiB; max compression ratio threshold: 100:1 | Protects against zip bombs and malformed archives |
