"""NetworkX dependency/module graph model, paths, and conflict mediation (T10, T12)."""

from java_architecture_explorer.graph.conflict_analyzer import (
    LibraryConflictReport,
    ResolvedDependencyAnalyzer,
    ResolvedDependencyEdge,
    ResolvedDependencyNode,
)
from java_architecture_explorer.graph.dependency_graph import (
    DeclaredDependencyGraph,
    DependencyPathResult,
)

__all__ = [
    "DeclaredDependencyGraph",
    "DependencyPathResult",
    "LibraryConflictReport",
    "ResolvedDependencyAnalyzer",
    "ResolvedDependencyEdge",
    "ResolvedDependencyNode",
]
