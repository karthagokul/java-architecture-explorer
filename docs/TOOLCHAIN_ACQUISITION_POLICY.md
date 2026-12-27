# Toolchain Acquisition, Licensing, and Integrity Policy

This document defines the approved third-party tool distributions, licensing, download endpoints, checksum verification rules, offline provisioning options, and per-user storage layout established in **T01**.

## 1. Approved Tool Distributions and Licensing

| Tool | Distribution | Version (Catalog Default) | License | Commercial / Offline Use |
|---|---|---|---|---|
| **JDK 8** | Eclipse Temurin (Eclipse Adoptium) | `8u432-b06` (`jdk8u432-b06`) | **GPLv2 with Classpath Exception (GPLv2+CE)** | Free, OSI-approved, no click-through registration |
| **JDK 21** | Eclipse Temurin (Eclipse Adoptium) | `21.0.5+11` (`jdk-21.0.5+11`) | **GPLv2 with Classpath Exception (GPLv2+CE)** | Free, OSI-approved, no click-through registration |
| **Apache Maven** | Apache Maven Binary Distribution | `3.9.9` | **Apache License 2.0** | Free, OSI-approved, compatible with JDK 8 and JDK 21 |
| **Cytoscape.js** | Bundled local static asset (`src/java_architecture_explorer/assets/`) | Pinned in T15 | **MIT License** | Bundled locally in repository; zero CDN calls |
| **Python Dependencies** | PySide6 (LGPLv3 / GPLv3), NetworkX (BSD-3-Clause), defusedxml (PSF-2.0), pytest (MIT) | Pinned in `requirements.lock` (T02) | Permissive / LGPLv3 | Installed strictly into project-local `.venv` |

Third-party license texts and notices will be consolidated in release documentation during T30.

## 2. Approved Download Endpoints

Network downloads occur **only after explicit user consent** showing distribution, version, source URL, target installation path, and estimated size (when available).

### Eclipse Temurin (Adoptium)
- Official Adoptium Release API (metadata & redirect):
  - `https://api.adoptium.net/v3/assets/release_name/eclipse/jdk8u432-b06`
  - `https://api.adoptium.net/v3/assets/release_name/eclipse/jdk-21.0.5%2B11`
- Official GitHub Release Binaries & Checksums:
  - JDK 8: `https://github.com/adoptium/temurin8-binaries/releases/download/jdk8u432-b06/`
    - Windows x64: `OpenJDK8U-jdk_x64_windows_hotspot_8u432b06.zip` (+ `.sha256.txt`)
    - Linux x64: `OpenJDK8U-jdk_x64_linux_hotspot_8u432b06.tar.gz` (+ `.sha256.txt`)
  - JDK 21: `https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.5%2B11/`
    - Windows x64: `OpenJDK21U-jdk_x64_windows_hotspot_21.0.5_11.zip` (+ `.sha256.txt`)
    - Linux x64: `OpenJDK21U-jdk_x64_linux_hotspot_21.0.5_11.tar.gz` (+ `.sha256.txt`)

### Apache Maven
- Primary Apache CDN:
  - `https://dlcdn.apache.org/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.zip` (Windows)
  - `https://dlcdn.apache.org/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz` (Linux)
- Official Apache Archive Fallback:
  - `https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.zip`
  - `https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz`
- Official Apache Checksums:
  - `https://downloads.apache.org/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.zip.sha512`
  - `https://downloads.apache.org/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz.sha512`

### Python Packages
- Default index: `https://pypi.org/simple/` (strictly pinned versions via `requirements.lock` in T02)
- Optional offline wheelhouse: user-supplied local directory (`--find-links` + `--no-index`), configured via CLI flag or environment variable (`JAE_WHEELHOUSE`).

## 3. Integrity Verification and Safe Extraction

Every downloaded or locally supplied portable archive MUST pass all checks before extraction or activation:

1. **HTTPS Only (for remote downloads):** Reject plaintext HTTP download endpoints; honor standard corporate proxy (`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`) and custom CA bundles (`SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`).
2. **Cryptographic Checksum Verification:**
   - Compute SHA-256 (Temurin) or SHA-512 / SHA-256 (Maven) over the downloaded archive before extraction.
   - Compare in constant time against pinned catalog checksums (and verified published checksum files).
   - On mismatch: delete the partial/corrupted download immediately, refuse extraction, leave existing installations intact, and emit an actionable error.
3. **Archive Safety Validation (Zip-Slip & Zip-Bomb Protection):**
   - Inspect every archive member before extracting.
   - Reject absolute paths, drive-letter paths, `..` traversal segments, and symlinks or hardlinks whose resolved targets escape the extraction root.
   - Enforce maximum entry count and maximum total uncompressed size before writing bytes to disk.
4. **Atomic Staging & Post-Install Verification:**
   - Extract into a temporary sibling staging directory under the per-user tools directory.
   - Execute version checks (`java -version`, `javac -version`, `mvn -version`) directly on the staged binaries.
   - Promote atomically to the final versioned tool directory only after verification succeeds.
   - Failed, cancelled, or out-of-disk-space installs clean up staging directories without damaging already-installed tools.

## 4. Per-User Storage Layout (No Admin Rights, No Global Modifications)

Managed tools, settings, SQLite snapshots, logs, and temporary analysis workspaces are always stored in per-user directories **outside both the explorer repository and any analyzed Java project**:

- **Windows:**
  - Root: `%LOCALAPPDATA%\JavaArchitectureExplorer\`
  - Config / Profiles: `%LOCALAPPDATA%\JavaArchitectureExplorer\config\`
  - Managed Toolchains: `%LOCALAPPDATA%\JavaArchitectureExplorer\tools\` (e.g., `jdk-8u432-b06\`, `jdk-21.0.5+11\`, `maven-3.9.9\`)
  - Snapshots: `%LOCALAPPDATA%\JavaArchitectureExplorer\snapshots\`
  - Logs: `%LOCALAPPDATA%\JavaArchitectureExplorer\logs\`
  - Temp Workspaces: `%LOCALAPPDATA%\JavaArchitectureExplorer\workspaces\`
- **Linux:**
  - Config / Profiles: `${XDG_CONFIG_HOME:-$HOME/.config}/java-architecture-explorer/`
  - Data Root: `${XDG_DATA_HOME:-$HOME/.local/share}/java-architecture-explorer/`
    - `tools/`, `snapshots/`, `logs/`, `workspaces/`

The application and its scripts **never** modify global `PATH`, `JAVA_HOME`, `MAVEN_HOME`, Windows Registry keys, or shell startup files (`.bashrc`, `.zshrc`, `.profile`).

## 5. Offline and Manual Provisioning

When network access is unavailable, restricted by proxies, or declined by the user:
1. **Python `.venv`:** Bootstrap supports `--wheelhouse <dir>` (or `JAE_WHEELHOUSE`) to install pinned dependencies completely offline using `--no-index --find-links`.
2. **Existing JDK / Maven:** Users may select already-installed local JDK/Maven folders or supply locally downloaded verified archives.
3. **Manual Installation Guidance:** Bootstrap prints exact, copyable manual download/package-manager steps (e.g., `winget` / Adoptium archive on Windows; distro packages or Adoptium tarballs on Linux) without escalating privileges.
4. **Static-Only Operation:** Users may skip JDK and Maven installation entirely and run the application in static-only mode.
