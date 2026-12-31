"""Lightweight directed graph implemented purely with Python's standard library."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterator


class SimpleDiGraph:
    """Deterministic directed graph supporting node/edge attributes and bounded simple-path search."""

    def __init__(self) -> None:
        self._nodes: dict[str, dict[str, Any]] = {}
        self._adj: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        self._rev: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)

    def __contains__(self, node_id: object) -> bool:
        return node_id in self._nodes

    def __len__(self) -> int:
        return len(self._nodes)

    def add_node(self, node_id: str, **attrs: Any) -> None:
        if node_id not in self._nodes:
            self._nodes[node_id] = dict(attrs)
        else:
            self._nodes[node_id].update(attrs)

    def add_edge(self, source: str, target: str, **attrs: Any) -> None:
        if source not in self._nodes:
            self._nodes[source] = {}
        if target not in self._nodes:
            self._nodes[target] = {}
        edge_data = dict(attrs)
        self._adj[source][target] = edge_data
        self._rev[target][source] = edge_data

    def has_edge(self, source: str, target: str) -> bool:
        return target in self._adj.get(source, {})

    def nodes(self, data: bool = False) -> list[Any]:
        if data:
            return [(nid, dict(attrs)) for nid, attrs in self._nodes.items()]
        return list(self._nodes.keys())

    def edges(self, data: bool = False) -> list[Any]:
        out: list[Any] = []
        for src, targets in self._adj.items():
            for dst, attrs in targets.items():
                if data:
                    out.append((src, dst, dict(attrs)))
                else:
                    out.append((src, dst))
        return out

    def out_edges(self, node_id: str, data: bool = False) -> list[Any]:
        targets = self._adj.get(node_id, {})
        if data:
            return [(node_id, dst, dict(attrs)) for dst, attrs in targets.items()]
        return [(node_id, dst) for dst in targets]

    def in_edges(self, node_id: str, data: bool = False) -> list[Any]:
        sources = self._rev.get(node_id, {})
        if data:
            return [(src, node_id, dict(attrs)) for src, attrs in sources.items()]
        return [(src, node_id) for src in sources]

    def all_simple_paths(
        self,
        source: str,
        target: str,
        *,
        cutoff: int = 12,
        max_paths: int = 500,
    ) -> Iterator[tuple[str, ...]]:
        """Yield cycle-free directed paths from source to target up to edge length cutoff."""
        if source not in self._nodes or target not in self._nodes:
            return
        if source == target or cutoff < 1:
            return

        emitted = 0
        stack: list[tuple[str, list[str]]] = [(source, [source])]
        while stack and emitted < max_paths:
            current, path = stack.pop()
            if len(path) - 1 >= cutoff:
                continue
            neighbors = list(self._adj.get(current, {}).keys())
            for nxt in reversed(neighbors):
                if nxt == target:
                    yield tuple([*path, nxt])
                    emitted += 1
                    if emitted >= max_paths:
                        return
                elif nxt not in path:
                    stack.append((nxt, [*path, nxt]))
