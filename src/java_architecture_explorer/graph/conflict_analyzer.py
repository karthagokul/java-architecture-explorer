"""Maven dependency:tree parser, transitive path explorer, and conflict/mediation engine (T12)."""

from __future__ import annotations

import dataclasses
import re
from typing import Any

from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)
from java_architecture_explorer.graph.simple_graph import SimpleDiGraph

_TREE_BRANCH_RE = re.compile(r"^((?:\|\s{2}|\s{3})*)(\+-|\\-)\s+(.+)$")
_ROOT_COORD_RE = re.compile(r"^([A-Za-z0-9_.-]+):([A-Za-z0-9_.-]+):([A-Za-z0-9_.-]+):([^\s:]+)$")


@dataclasses.dataclass(frozen=True)
class ResolvedDependencyNode:
    """Single node parsed from Maven dependency:tree (-Dverbose) output."""

    group_id: str
    artifact_id: str
    packaging: str
    version: str
    scope: str | None
    classifier: str | None
    optional: bool
    omitted_reason: str | None  # "conflict" | "duplicate" | None
    conflict_winner_version: str | None
    managed_from_version: str | None
    depth: int
    raw_line: str

    @property
    def ga(self) -> str:
        return f"{self.group_id}:{self.artifact_id}"

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class ResolvedDependencyEdge:
    """Directed edge in a Maven-resolved dependency tree."""

    module_root: str
    parent_ga: str
    child_ga: str
    requested_version: str
    scope: str | None
    optional: bool
    omitted_reason: str | None
    conflict_winner_version: str | None
    managed_from_version: str | None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class LibraryConflictReport:
    """Resolved version, conflicting versions, omitted edges, and paths for one library."""

    library_ga: str
    resolved_versions: tuple[str, ...]
    conflicting_versions: tuple[str, ...]
    managed_from_versions: tuple[str, ...]
    requesting_modules: tuple[str, ...]
    scopes: tuple[str, ...]
    optional_flags: tuple[bool, ...]
    direct_paths: tuple[tuple[str, ...], ...]
    transitive_paths: tuple[tuple[str, ...], ...]
    omitted_edges: tuple[ResolvedDependencyEdge, ...]
    has_conflict: bool
    verbose_evidence_present: bool
    limitations: tuple[str, ...]
    evidence: tuple[EvidenceRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "library_ga": self.library_ga,
            "resolved_versions": list(self.resolved_versions),
            "conflicting_versions": list(self.conflicting_versions),
            "managed_from_versions": list(self.managed_from_versions),
            "requesting_modules": list(self.requesting_modules),
            "scopes": list(self.scopes),
            "optional_flags": list(self.optional_flags),
            "direct_paths": [list(p) for p in self.direct_paths],
            "transitive_paths": [list(p) for p in self.transitive_paths],
            "omitted_edges": [e.to_dict() for e in self.omitted_edges],
            "has_conflict": self.has_conflict,
            "verbose_evidence_present": self.verbose_evidence_present,
            "limitations": list(self.limitations),
            "evidence": [e.to_dict() for e in self.evidence],
        }


def _parse_tree_token(payload: str, depth: int) -> ResolvedDependencyNode | None:
    """Parse one Maven dependency:tree node string including -Dverbose annotations."""
    raw = payload.strip()
    omitted_reason: str | None = None
    conflict_winner: str | None = None
    managed_from: str | None = None
    optional = False

    inner = raw
    if inner.startswith("(") and inner.endswith(")"):
        inner = inner[1:-1].strip()

    # Extract trailing annotations like " - omitted for conflict with 2.11.0"
    if " - " in inner:
        coord_part, note_part = inner.split(" - ", 1)
        note_lower = note_part.lower()
        conflict_match = re.search(r"omitted for conflict with\s+([^\s;)]+)", note_part, re.IGNORECASE)
        if conflict_match:
            omitted_reason = "conflict"
            conflict_winner = conflict_match.group(1).strip()
        elif "omitted for duplicate" in note_lower:
            omitted_reason = "duplicate"
        managed_match = re.search(r"version managed from\s+([^\s;)]+)", note_part, re.IGNORECASE)
        if managed_match:
            managed_from = managed_match.group(1).strip()
        if "optional" in note_lower:
            optional = True
    else:
        coord_part = inner

    # Strip inline parenthetical suffixes like "(optional)" or "(version managed from 1.0)"
    for paren in re.findall(r"\(([^)]+)\)", coord_part):
        p_low = paren.lower()
        if "optional" in p_low:
            optional = True
        m_match = re.search(r"version managed from\s+([^\s;)]+)", paren, re.IGNORECASE)
        if m_match:
            managed_from = m_match.group(1).strip()
        c_match = re.search(r"omitted for conflict with\s+([^\s;)]+)", paren, re.IGNORECASE)
        if c_match:
            omitted_reason = "conflict"
            conflict_winner = c_match.group(1).strip()
    coord_clean = re.sub(r"\s*\([^)]*\)", "", coord_part).strip()

    parts = coord_clean.split(":")
    if len(parts) == 4:
        g, a, pkg, ver = parts
        classifier = None
        scope = None
    elif len(parts) == 5:
        g, a, pkg, ver, scope = parts
        classifier = None
    elif len(parts) >= 6:
        g, a, pkg, classifier, ver, scope = parts[:6]
    else:
        return None

    return ResolvedDependencyNode(
        group_id=g.strip(),
        artifact_id=a.strip(),
        packaging=pkg.strip(),
        version=ver.strip(),
        scope=scope.strip() if scope else None,
        classifier=classifier.strip() if classifier else None,
        optional=optional,
        omitted_reason=omitted_reason,
        conflict_winner_version=conflict_winner,
        managed_from_version=managed_from,
        depth=depth,
        raw_line=raw,
    )


class ResolvedDependencyAnalyzer:
    """Stores Maven-resolved trees and computes transitive paths and version conflict reports."""

    def __init__(
        self,
        module_roots: tuple[str, ...],
        nodes: tuple[ResolvedDependencyNode, ...],
        edges: tuple[ResolvedDependencyEdge, ...],
        verbose_evidence_present: bool,
    ) -> None:
        self.module_roots = module_roots
        self.nodes = nodes
        self.edges = edges
        self.verbose_evidence_present = verbose_evidence_present

        self.resolved_graph = SimpleDiGraph()
        for root in module_roots:
            self.resolved_graph.add_node(root, node_type="module", evidence_source=EvidenceSource.MAVEN_RESOLVED.value)
        for edge in edges:
            if edge.omitted_reason is None:
                self.resolved_graph.add_node(
                    edge.child_ga,
                    node_type="module" if edge.child_ga in module_roots else "library",
                    version=edge.requested_version,
                    evidence_source=EvidenceSource.MAVEN_RESOLVED.value,
                )
                self.resolved_graph.add_edge(
                    edge.parent_ga,
                    edge.child_ga,
                    version=edge.requested_version,
                    scope=edge.scope,
                    optional=edge.optional,
                    managed_from=edge.managed_from_version,
                    module_root=edge.module_root,
                    evidence_source=EvidenceSource.MAVEN_RESOLVED.value,
                )

    @classmethod
    def from_maven_tree_output(cls, raw_output: str) -> ResolvedDependencyAnalyzer:
        """Parse Maven `dependency:tree` (standard or `-Dverbose`) text output."""
        module_roots: list[str] = []
        nodes: list[ResolvedDependencyNode] = []
        edges: list[ResolvedDependencyEdge] = []
        verbose_seen = False

        current_root: str | None = None
        # Stack mapping depth -> ga
        stack: dict[int, str] = {}

        for raw_line in raw_output.splitlines():
            line = raw_line
            if line.startswith("[INFO] "):
                line = line[7:]
            elif line.startswith("[INFO]"):
                line = line[6:]
            if not line.strip():
                continue

            branch_match = _TREE_BRANCH_RE.match(line)
            if branch_match and current_root is not None:
                prefix, _, payload = branch_match.groups()
                depth = (len(prefix) // 3) + 1
                node = _parse_tree_token(payload, depth=depth)
                if node is None:
                    continue
                if node.omitted_reason is not None or node.managed_from_version is not None:
                    verbose_seen = True
                nodes.append(node)
                parent_ga = stack.get(depth - 1, current_root)
                edges.append(
                    ResolvedDependencyEdge(
                        module_root=current_root,
                        parent_ga=parent_ga,
                        child_ga=node.ga,
                        requested_version=node.version,
                        scope=node.scope,
                        optional=node.optional,
                        omitted_reason=node.omitted_reason,
                        conflict_winner_version=node.conflict_winner_version,
                        managed_from_version=node.managed_from_version,
                    )
                )
                stack[depth] = node.ga
                for deeper in [d for d in list(stack.keys()) if d > depth]:
                    del stack[deeper]
                continue

            root_match = _ROOT_COORD_RE.match(line.strip())
            if root_match:
                g, a, pkg, ver = root_match.groups()
                current_root = f"{g}:{a}"
                if current_root not in module_roots:
                    module_roots.append(current_root)
                stack = {0: current_root}
                nodes.append(
                    ResolvedDependencyNode(
                        group_id=g,
                        artifact_id=a,
                        packaging=pkg,
                        version=ver,
                        scope=None,
                        classifier=None,
                        optional=False,
                        omitted_reason=None,
                        conflict_winner_version=None,
                        managed_from_version=None,
                        depth=0,
                        raw_line=line.strip(),
                    )
                )

        return cls(
            module_roots=tuple(module_roots),
            nodes=tuple(nodes),
            edges=tuple(edges),
            verbose_evidence_present=verbose_seen,
        )

    def analyze_library(self, library_ga: str) -> LibraryConflictReport:
        """Return resolved version, conflicts, omitted edges, and paths for a given library."""
        matching_edges = [e for e in self.edges if e.child_ga == library_ga]
        active_edges = [e for e in matching_edges if e.omitted_reason is None]
        omitted_edges = [e for e in matching_edges if e.omitted_reason is not None]

        resolved_versions = tuple(dict.fromkeys(e.requested_version for e in active_edges))
        conflicting_versions = tuple(
            dict.fromkeys(
                e.requested_version
                for e in omitted_edges
                if e.omitted_reason == "conflict" and e.requested_version not in resolved_versions
            )
        )
        managed_from = tuple(
            dict.fromkeys(e.managed_from_version for e in matching_edges if e.managed_from_version)
        )
        requesting_modules = tuple(dict.fromkeys(e.module_root for e in matching_edges))
        scopes = tuple(dict.fromkeys(e.scope for e in matching_edges if e.scope))
        optional_flags = tuple(dict.fromkeys(e.optional for e in matching_edges))

        direct_paths: list[tuple[str, ...]] = []
        transitive_paths: list[tuple[str, ...]] = []

        if library_ga in self.resolved_graph:
            for root in self.module_roots:
                if root == library_ga or root not in self.resolved_graph:
                    continue
                for path in self.resolved_graph.all_simple_paths(root, library_ga, cutoff=15):
                    tup = tuple(path)
                    if len(tup) == 2:
                        direct_paths.append(tup)
                    else:
                        transitive_paths.append(tup)

        has_conflict = bool(conflicting_versions) or len(resolved_versions) > 1
        limitations: list[str] = []
        if not self.verbose_evidence_present:
            limitations.append(
                "No Maven -Dverbose omission markers observed in tree output; omitted conflict paths may be unavailable."
            )
        if not matching_edges:
            limitations.append(f"Library '{library_ga}' not found in Maven-resolved tree evidence.")

        return LibraryConflictReport(
            library_ga=library_ga,
            resolved_versions=resolved_versions,
            conflicting_versions=conflicting_versions,
            managed_from_versions=managed_from,
            requesting_modules=requesting_modules,
            scopes=scopes,
            optional_flags=optional_flags,
            direct_paths=tuple(dict.fromkeys(direct_paths)),
            transitive_paths=tuple(dict.fromkeys(transitive_paths)),
            omitted_edges=tuple(omitted_edges),
            has_conflict=has_conflict,
            verbose_evidence_present=self.verbose_evidence_present,
            limitations=tuple(limitations),
            evidence=(
                EvidenceRecord(
                    source=EvidenceSource.MAVEN_RESOLVED,
                    provenance=f"maven:dependency:tree:{library_ga}",
                    status=(
                        ObservationStatus.VERIFIED if matching_edges else ObservationStatus.UNKNOWN
                    ),
                    limitation="; ".join(limitations) if limitations else None,
                ),
            ),
        )

    def list_all_conflicts(self) -> tuple[LibraryConflictReport, ...]:
        """Return conflict reports for every library exhibiting version conflicts or multi-version resolution."""
        all_libraries = sorted({e.child_ga for e in self.edges})
        return tuple(
            report
            for lib in all_libraries
            if (report := self.analyze_library(lib)).has_conflict
        )
