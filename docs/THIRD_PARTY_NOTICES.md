# Third-Party Notices and Licenses

Java Architecture Explorer bundles or installs only open-source third-party software under permissive or copyleft-with-exception licenses:

| Component | Version | License | Acquisition / Bundling |
|---|---|---|---|
| **Cytoscape.js** | `3.30.4` | MIT License | Bundled locally in `src/java_architecture_explorer/assets/cytoscape.min.js` (see `assets/CYTOSCAPE_LICENSE.txt` and `assets/MANIFEST.json`; zero CDN requests) |
| **PySide6 / shiboken6** | `6.8.1.1` | LGPLv3 / GPLv3 | Pinned in `requirements.lock`; installed strictly into project-local `.venv` |
| **NetworkX** | `3.4.2` | BSD-3-Clause | Pinned in `requirements.lock`; installed strictly into project-local `.venv` |
| **defusedxml** | `0.7.1` | PSF-2.0 | Pinned in `requirements.lock`; installed strictly into project-local `.venv` |
| **pytest** | `8.3.4` | MIT License | Pinned in `requirements.lock`; installed strictly into project-local `.venv` |
| **Eclipse Temurin (Adoptium) JDK 8 / 21** | `8u432-b06` / `21.0.5+11` | GPLv2 with Classpath Exception (GPLv2+CE) | Optional consent-gated download into per-user tools dir; not bundled in repo |
| **Apache Maven** | `3.9.9` | Apache License 2.0 | Optional consent-gated download into per-user tools dir; not bundled in repo |
