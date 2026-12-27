"""NetworkX static declared dependency graph model (T10)."""

from __future__ import annotations

import dataclasses
from typing import Any

import networkx as nx

from java_architecture_explorer.analyzers.pom_parser import DeclaredDependency, ParsedPom
from java_architecture_explorer.analyzers.project_discovery import ProjectStructure
from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)


@dataclasses.dataclass(frozen=True)
class DependencyPathResult:
    """Available paths between a module/root and a target library or module."""

    target: str
    paths: tuple[tuple[str, ...], ...]
    source: EvidenceSource
    is_exhaustive: bool
    limitation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "paths": [list(p) for p in self.paths],
            "source": self.source.value,
            "is_exhaustive": self.is_exhaustive,
            "limitation": self.limitation,
        }


class DeclaredDependencyGraph:
    """Static NetworkX DiGraph separating internal modules from external declared libraries."""

    def __init__(self, graph: nx.DiGraph, internal_module_ids: set[str]) -> None:
        self.graph = graph
        self.internal_module_ids = frozenset(internal_module_ids)

    @classmethod
    def from_parsed_poms(
        cls,
        parsed_poms: dict[str, ParsedPom],
        project_structure: ProjectStructure | None = None,
    ) -> DeclaredDependencyGraph:
        g = nx.DiGraph()
        internal_ids = set(parsed_poms.keys())

        for mod_id, pom in parsed_poms.items():
            short_name = pom.artifact_id or mod_id
            ver_suffix = f" ({pom.version})" if pom.version else ""
            g.add_node(
                mod_id,
                node_type="module",
                short_label=f"{short_name}{ver_suffix}",
                group_id=pom.group_id,
                artifact_id=pom.artifact_id,
                version=pom.version,
                packaging=pom.packaging,
                relative_path=pom.relative_path,
                evidence_source=EvidenceSource.DECLARED.value,
            )

        # Include parent -> child reactor module hierarchy edges when structure is supplied
        if project_structure is not None:
            for edge in project_structure.module_edges:
                if edge.parent_module_id in g and edge.child_module_id in g:
                    if not g.has_edge(edge.parent_module_id, edge.child_module_id):
                        g.add_edge(
                            edge.parent_module_id,
                            edge.child_module_id,
                            edge_type="reactor_child",
                            declaring_module=edge.parent_module_id,
                            scope="module",
                            optional=False,
                            exclusions=[],
                            unresolved_expressions=[],
                            provenance=edge.declared_path,
                        )

        for mod_id, pom in parsed_poms.items():
            for dep in pom.dependencies:
                target_id = dep.ga
                is_internal = target_id in internal_ids
                if target_id not in g:
                    ver_str = dep.effective_known_version or dep.declared_version or ""
                    short_lib = f"{dep.artifact_id}:{ver_str}" if ver_str else dep.artifact_id
                    g.add_node(
                        target_id,
                        node_type="module" if is_internal else "library",
                        short_label=short_lib,
                        group_id=dep.group_id,
                        artifact_id=dep.artifact_id,
                        version=dep.effective_known_version,
                        scope=dep.scope,
                        evidence_source=EvidenceSource.DECLARED.value,
                    )
                g.add_edge(
                    mod_id,
                    target_id,
                    edge_type="internal_module" if is_internal else "external_declared",
                    declaring_module=mod_id,
                    group_id=dep.group_id,
                    artifact_id=dep.artifact_id,
                    declared_version=dep.declared_version,
                    effective_known_version=dep.effective_known_version,
                    version_source=dep.version_source,
                    scope=dep.scope,
                    optional=dep.optional,
                    exclusions=list(dep.exclusions),
                    unresolved_expressions=list(dep.unresolved_expressions),
                    provenance=dep.provenance,
                    evidence=EvidenceRecord(
                        source=EvidenceSource.DECLARED,
                        provenance=dep.provenance,
                        status=(
                            ObservationStatus.UNKNOWN
                            if dep.version_source == "unresolved"
                            else ObservationStatus.VERIFIED
                        ),
                        limitation=(
                            "Static declared dependency only; transitive closure requires Maven resolution."
                        ),
                    ).to_dict(),
                )

        return cls(g, internal_ids)

    def direct_dependencies(self, module_id: str) -> list[dict[str, Any]]:
        if module_id not in self.graph:
            return []
        return [
            {"target": dst, **data}
            for _, dst, data in self.graph.out_edges(module_id, data=True)
        ]

    def reverse_references(self, node_id: str) -> list[dict[str, Any]]:
        if node_id not in self.graph:
            return []
        return [
            {"source": src, **data}
            for src, _, data in self.graph.in_edges(node_id, data=True)
        ]

    def all_available_paths(
        self,
        target_id: str,
        *,
        source_id: str | None = None,
        cutoff: int = 12,
    ) -> DependencyPathResult:
        """Compute all statically available paths to target_id without claiming full transitivity."""
        if target_id not in self.graph:
            return DependencyPathResult(
                target=target_id,
                paths=(),
                source=EvidenceSource.DECLARED,
                is_exhaustive=False,
                limitation="Target node not present in static declared graph.",
            )

        starts = [source_id] if source_id else sorted(self.internal_module_ids)
        found_paths: list[tuple[str, ...]] = []
        for start in starts:
            if start not in self.graph or start == target_id:
                continue
            for path in nx.all_simple_paths(self.graph, source=start, target=target_id, cutoff=cutoff):
                found_paths.append(tuple(path))

        unique_paths = tuple(dict.fromkeys(found_paths))
        return DependencyPathResult(
            target=target_id,
            paths=unique_paths,
            source=EvidenceSource.DECLARED,
            is_exhaustive=False,
            limitation=(
                "Static declared graph includes only project POM declarations and internal module "
                "edges; external transitive dependencies require consent-gated Maven resolution."
            ),
        )

    def to_cytoscape_elements(self) -> dict[str, list[dict[str, Any]]]:
        """Export nodes and edges in Cytoscape.js elements format."""
        nodes = [
            {"data": {"id": node_id, "label": node_id, **attrs}}
            for node_id, attrs in self.graph.nodes(data=True)
        ]
        edges = [
            {
                "data": {
                    "id": f"{src}->{dst}",
                    "source": src,
                    "target": dst,
                    **attrs,
                }
            }
            for src, dst, attrs in self.graph.edges(data=True)
        ]
        return {"nodes": nodes, "edges": edges}
