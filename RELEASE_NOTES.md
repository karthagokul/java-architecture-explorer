# Release Notes — Java Architecture Explorer `v2.0.0`

## Highlights

- **CLI-only, zero-dependency architecture:** Removed the `v1.0` PySide6 desktop GUI, bundled Cytoscape.js assets, `networkx`, `defusedxml`, `pytest`, `requirements.lock`, and download/installer scripts. Runs anywhere Python 3.10+ is available using only Python's standard library.
- **One command, one self-contained HTML report:** `python -m java_architecture_explorer analyze <project> --profile java21 --output report.html` produces an offline HTML file with an executive summary, inline SVG Maven module diagram, all 11 architecture/dependency/artifact/bytecode/duplicate/integration/server/compatibility/evidence sections, native `<details>` expandables usable without JavaScript, lightweight search/filter controls, strict CSP, HTML escaping, and secret redaction.
- **Pure-stdlib safety & testing:** Expat-guarded XML parser blocks XXE/DTD/billion-laughs without `defusedxml`; `SimpleDiGraph` replaces `networkx`; the entire test suite runs via Python's built-in `unittest`.

## Known Limitations

- Python 3.10+ must be installed on the host machine (not bundled).
- Linux `.sh` scripts were verified on Windows for LF line endings and contract checks; live Linux runtime execution requires a Linux host.
- Full external transitive dependency resolution requires local Maven and explicit `--approve-maven` consent.
