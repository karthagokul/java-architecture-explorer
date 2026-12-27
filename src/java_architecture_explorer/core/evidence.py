"""Typed evidence, provenance, observation, and read-only hashing primitives (T07)."""

from __future__ import annotations

import dataclasses
import enum
import hashlib
from pathlib import Path
from typing import Any


class EvidenceSource(str, enum.Enum):
    """Explicit classification of where an observation originated."""

    DECLARED = "declared"
    MAVEN_RESOLVED = "maven_resolved"
    ARCHIVE_OBSERVED = "archive_observed"
    STATICALLY_INFERRED = "statically_inferred"
    RUNTIME_OBSERVED = "runtime_observed"
    UNKNOWN = "unknown"


class ObservationStatus(str, enum.Enum):
    """Verification status of an analytical observation."""

    VERIFIED = "verified"
    INFERRED = "inferred"
    UNKNOWN = "unknown"
    FAILED = "failed"
    NOT_RUN = "not_run"
    NOT_SUPPORTED = "not_supported"


class RunState(str, enum.Enum):
    """Terminal state of an analysis run."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    FAILED = "failed"


@dataclasses.dataclass(frozen=True)
class EvidenceRecord:
    """Provenance record backing every finding, dependency, or capability claim."""

    source: EvidenceSource
    provenance: str  # file path, line ref, Maven coordinate, archive entry, or log reference
    status: ObservationStatus
    tool_version: str | None = None
    command: str | None = None
    limitation: str | None = None
    details: dict[str, Any] = dataclasses.field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source.value,
            "provenance": self.provenance,
            "status": self.status.value,
            "tool_version": self.tool_version,
            "command": self.command,
            "limitation": self.limitation,
            "details": dict(self.details),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvidenceRecord:
        return cls(
            source=EvidenceSource(data["source"]),
            provenance=str(data["provenance"]),
            status=ObservationStatus(data["status"]),
            tool_version=data.get("tool_version"),
            command=data.get("command"),
            limitation=data.get("limitation"),
            details=dict(data.get("details") or {}),
        )


@dataclasses.dataclass(frozen=True)
class Observation:
    """Normalized finding or observation backed by one or more EvidenceRecord items."""

    observation_id: str
    category: str
    title: str
    summary: str
    severity: str  # "info" | "warning" | "error"
    source: EvidenceSource
    status: ObservationStatus
    evidence: tuple[EvidenceRecord, ...] = ()
    attributes: dict[str, Any] = dataclasses.field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "category": self.category,
            "title": self.title,
            "summary": self.summary,
            "severity": self.severity,
            "source": self.source.value,
            "status": self.status.value,
            "evidence": [e.to_dict() for e in self.evidence],
            "attributes": dict(self.attributes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Observation:
        return cls(
            observation_id=str(data["observation_id"]),
            category=str(data["category"]),
            title=str(data["title"]),
            summary=str(data["summary"]),
            severity=str(data.get("severity", "info")),
            source=EvidenceSource(data["source"]),
            status=ObservationStatus(data["status"]),
            evidence=tuple(EvidenceRecord.from_dict(e) for e in (data.get("evidence") or [])),
            attributes=dict(data.get("attributes") or {}),
        )


def compute_directory_sha256_manifest(root: Path) -> dict[str, str]:
    """Compute a deterministic relative-path -> SHA-256 map for read-only invariant checks."""
    resolved_root = root.resolve()
    manifest: dict[str, str] = {}
    for file_path in sorted(resolved_root.rglob("*")):
        if not file_path.is_file() or file_path.is_symlink():
            continue
        rel = file_path.relative_to(resolved_root).as_posix()
        digest = hashlib.sha256()
        with file_path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        manifest[rel] = digest.hexdigest()
    return manifest


def compute_source_fingerprint(
    root: Path,
    *,
    ignore_dirs: tuple[str, ...] = (".git", ".venv", "target", "node_modules", ".idea"),
) -> str:
    """Compute a deterministic SHA-256 fingerprint over project source files (skipping build/VCS dirs)."""
    resolved_root = root.resolve()
    ignored = set(ignore_dirs)
    hasher = hashlib.sha256()
    for file_path in sorted(resolved_root.rglob("*")):
        if not file_path.is_file() or file_path.is_symlink():
            continue
        rel_parts = file_path.relative_to(resolved_root).parts
        if any(part in ignored for part in rel_parts):
            continue
        rel = file_path.relative_to(resolved_root).as_posix()
        digest = hashlib.sha256()
        with file_path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        hasher.update(rel.encode("utf-8"))
        hasher.update(b":")
        hasher.update(digest.hexdigest().encode("ascii"))
        hasher.update(b"\n")
    return hasher.hexdigest()
