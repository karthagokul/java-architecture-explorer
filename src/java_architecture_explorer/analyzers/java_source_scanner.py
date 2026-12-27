"""Syntax-aware Java source and package relationship scanner (T19 - P1)."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)

_PACKAGE_RE = re.compile(r"^\s*package\s+([A-Za-z_][A-Za-z0-9_.]*)\s*;")
_IMPORT_RE = re.compile(r"^\s*import\s+(?:static\s+)?([A-Za-z_][A-Za-z0-9_.]*(?:\.\*)?)\s*;")
_TYPE_DECL_RE = re.compile(
    r"\b(?:class|interface|enum|record|@interface)\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)


@dataclasses.dataclass(frozen=True)
class JavaSourceUnit:
    """Extracted metadata from a single Java source file (ignoring comments & strings)."""

    relative_path: str
    source_root_kind: str  # "production" | "test" | "generated" | "unknown"
    package_name: str | None
    types: tuple[str, ...]
    imports: tuple[tuple[str, int], ...]  # (imported_symbol, line_number)
    wildcard_imports: tuple[tuple[str, int], ...]
    annotations: tuple[tuple[str, int], ...]  # (@Annotation, line_number)


@dataclasses.dataclass(frozen=True)
class PackageReferenceEdge:
    """Statically inferred package-to-package import edge with file:line provenance."""

    source_package: str
    target_package: str
    source_root_kind: str
    is_wildcard: bool
    is_internal: bool
    provenance: str  # relative_path:line
    status: ObservationStatus


@dataclasses.dataclass(frozen=True)
class JavaSourceAnalysis:
    """Normalized static Java source structure and package relationships."""

    files_scanned: int
    units: tuple[JavaSourceUnit, ...]
    internal_packages: tuple[str, ...]
    package_edges: tuple[PackageReferenceEdge, ...]
    has_incomplete_wildcards: bool
    limitation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "files_scanned": self.files_scanned,
            "internal_packages": list(self.internal_packages),
            "package_edges": [dataclasses.asdict(e) for e in self.package_edges],
            "has_incomplete_wildcards": self.has_incomplete_wildcards,
            "limitation": self.limitation,
        }


def strip_java_comments_and_strings(source_text: str) -> str:
    """Strip Java comments and string/char/text-block literals while preserving line numbers."""
    out: list[str] = []
    i = 0
    n = len(source_text)
    while i < n:
        ch = source_text[i]
        nxt = source_text[i + 1] if i + 1 < n else ""
        # Line comment //
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and source_text[i] != "\n":
                i += 1
            continue
        # Block comment /* ... */
        if ch == "/" and nxt == "*":
            i += 2
            while i < n:
                if source_text[i] == "\n":
                    out.append("\n")
                if source_text[i] == "*" and i + 1 < n and source_text[i + 1] == "/":
                    i += 2
                    break
                i += 1
            continue
        # Text block """ ... """
        if source_text[i : i + 3] == '"""':
            i += 3
            while i < n:
                if source_text[i] == "\n":
                    out.append("\n")
                if source_text[i : i + 3] == '"""':
                    i += 3
                    break
                i += 1
            out.append(" ")
            continue
        # String literal "..."
        if ch == '"':
            i += 1
            while i < n:
                if source_text[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if source_text[i] == "\n":
                    out.append("\n")
                if source_text[i] == '"':
                    i += 1
                    break
                i += 1
            out.append(" ")
            continue
        # Char literal '...'
        if ch == "'":
            i += 1
            while i < n:
                if source_text[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if source_text[i] == "'":
                    i += 1
                    break
                i += 1
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def classify_source_root(rel_posix: str) -> str:
    lowered = rel_posix.lower()
    if "target/generated-sources" in lowered or "/generated/" in lowered or lowered.startswith("generated/"):
        return "generated"
    if "src/test/java" in lowered or "/test/" in lowered:
        return "test"
    if "src/main/java" in lowered:
        return "production"
    return "unknown"


def scan_java_sources(project_root: str | Path, max_files: int = 20000) -> JavaSourceAnalysis:
    """Scan Java source files read-only and construct package reference edges."""
    root = Path(project_root).expanduser().resolve()
    units: list[JavaSourceUnit] = []
    ignored_dirs = {".git", ".venv", "node_modules", ".idea"}

    java_files: list[Path] = []
    for path in sorted(root.rglob("*.java")):
        rel_parts = path.relative_to(root).parts
        if any(part in ignored_dirs for part in rel_parts):
            continue
        if path.is_symlink():
            continue
        java_files.append(path)
        if len(java_files) >= max_files:
            break

    for file_path in java_files:
        rel_posix = file_path.relative_to(root).as_posix()
        kind = classify_source_root(rel_posix)
        try:
            raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        cleaned = strip_java_comments_and_strings(raw_text)
        pkg_name: str | None = None
        imports: list[tuple[str, int]] = []
        wildcards: list[tuple[str, int]] = []
        types: list[str] = []
        annotations: list[tuple[str, int]] = []

        for lineno, line in enumerate(cleaned.splitlines(), start=1):
            if pkg_name is None:
                m_pkg = _PACKAGE_RE.match(line)
                if m_pkg:
                    pkg_name = m_pkg.group(1)
            m_imp = _IMPORT_RE.match(line)
            if m_imp:
                sym = m_imp.group(1)
                if sym.endswith(".*"):
                    wildcards.append((sym, lineno))
                else:
                    imports.append((sym, lineno))
            for m_type in _TYPE_DECL_RE.finditer(line):
                types.append(m_type.group(1))
            for m_ann in re.finditer(r"@([A-Za-z_][A-Za-z0-9_.]*)", line):
                ann_name = m_ann.group(1)
                if ann_name != "interface":
                    annotations.append((ann_name, lineno))

        units.append(
            JavaSourceUnit(
                relative_path=rel_posix,
                source_root_kind=kind,
                package_name=pkg_name,
                types=tuple(dict.fromkeys(types)),
                imports=tuple(imports),
                wildcard_imports=tuple(wildcards),
                annotations=tuple(annotations),
            )
        )

    internal_packages = tuple(sorted({u.package_name for u in units if u.package_name}))
    internal_set = set(internal_packages)
    edges: list[PackageReferenceEdge] = []
    has_wildcards = False

    for unit in units:
        src_pkg = unit.package_name or "<default>"
        for sym, lineno in unit.imports:
            target_pkg = sym.rsplit(".", 1)[0] if "." in sym else "<default>"
            if target_pkg == src_pkg:
                continue
            edges.append(
                PackageReferenceEdge(
                    source_package=src_pkg,
                    target_package=target_pkg,
                    source_root_kind=unit.source_root_kind,
                    is_wildcard=False,
                    is_internal=(target_pkg in internal_set),
                    provenance=f"{unit.relative_path}:{lineno}",
                    status=ObservationStatus.INFERRED,
                )
            )
        for sym, lineno in unit.wildcard_imports:
            has_wildcards = True
            target_pkg = sym[:-2]
            if target_pkg == src_pkg:
                continue
            edges.append(
                PackageReferenceEdge(
                    source_package=src_pkg,
                    target_package=target_pkg,
                    source_root_kind=unit.source_root_kind,
                    is_wildcard=True,
                    is_internal=(target_pkg in internal_set),
                    provenance=f"{unit.relative_path}:{lineno}",
                    status=ObservationStatus.UNKNOWN,  # Wildcard imports explicitly incomplete
                )
            )

    return JavaSourceAnalysis(
        files_scanned=len(units),
        units=tuple(units),
        internal_packages=internal_packages,
        package_edges=tuple(edges),
        has_incomplete_wildcards=has_wildcards,
        limitation=(
            "Static syntax-aware import/package references only; NOT a definitive call graph "
            "or actual runtime traffic. Wildcard imports and same-package references are labeled incomplete."
        ),
    )
