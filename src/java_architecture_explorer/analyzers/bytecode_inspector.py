"""Class index, duplicate class detector, multi-release JAR handling, and bytecode summary (T18)."""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from typing import Any

from java_architecture_explorer.analyzers.archive_inspector import (
    ArchiveInventory,
    ClassEntryRecord,
    JAVA_MAJOR_VERSION_MAP,
)
from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)


@dataclasses.dataclass(frozen=True)
class DuplicateClassFinding:
    """Evidence-backed duplicate class observation across distinct archives."""

    fqcn: str
    multi_release_version: int | None
    occurrences: tuple[dict[str, Any], ...]
    identical_hashes: bool
    note: str
    evidence: tuple[EvidenceRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "fqcn": self.fqcn,
            "multi_release_version": self.multi_release_version,
            "occurrences": list(self.occurrences),
            "identical_hashes": self.identical_hashes,
            "note": self.note,
            "evidence": [e.to_dict() for e in self.evidence],
        }


@dataclasses.dataclass(frozen=True)
class BytecodeSummary:
    """Aggregated bytecode major version distribution and duplicate class findings."""

    total_classes_scanned: int
    major_version_counts: dict[int, int]
    major_version_labels: dict[int, str]
    min_major_version: int | None
    max_major_version: int | None
    multi_release_entries_count: int
    duplicate_classes: tuple[DuplicateClassFinding, ...]
    status: ObservationStatus
    limitation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_classes_scanned": self.total_classes_scanned,
            "major_version_counts": {str(k): v for k, v in sorted(self.major_version_counts.items())},
            "major_version_labels": {str(k): v for k, v in sorted(self.major_version_labels.items())},
            "min_major_version": self.min_major_version,
            "max_major_version": self.max_major_version,
            "multi_release_entries_count": self.multi_release_entries_count,
            "duplicate_classes": [d.to_dict() for d in self.duplicate_classes],
            "status": self.status.value,
            "limitation": self.limitation,
        }


def analyze_bytecode_and_duplicates(
    inventories: list[ArchiveInventory] | tuple[ArchiveInventory, ...],
) -> BytecodeSummary:
    """Build a class index across archives, handle multi-release JARs separately, and summarize bytecode."""
    if not inventories:
        return BytecodeSummary(
            total_classes_scanned=0,
            major_version_counts={},
            major_version_labels={},
            min_major_version=None,
            max_major_version=None,
            multi_release_entries_count=0,
            duplicate_classes=(),
            status=ObservationStatus.NOT_RUN,
            limitation="No build artifacts were available or supplied for bytecode inspection.",
        )

    # Index by (fqcn, multi_release_version) so META-INF/versions/<N>/ entries in a multi-release JAR
    # are NEVER falsely reported as duplicates of the base class or of another MR version!
    class_index: dict[tuple[str, int | None], list[ClassEntryRecord]] = defaultdict(list)
    major_counts: dict[int, int] = defaultdict(int)
    mr_count = 0
    total_classes = 0

    for top in inventories:
        for arch in top.all_nested_archives():
            for entry in arch.class_entries:
                total_classes += 1
                if entry.multi_release_version is not None:
                    mr_count += 1
                if entry.major_version is not None:
                    major_counts[entry.major_version] += 1
                # Skip module-info.class and package-info.class from duplicate class alerts
                if entry.fqcn.endswith(("module-info", "package-info")) or entry.fqcn in {
                    "module-info",
                    "package-info",
                }:
                    continue
                class_index[(entry.fqcn, entry.multi_release_version)].append(entry)

    duplicates: list[DuplicateClassFinding] = []
    for (fqcn, mr_ver), records in sorted(
        class_index.items(), key=lambda kv: (kv[0][0], kv[0][1] if kv[0][1] is not None else -1)
    ):
        distinct_archives = {r.archive_location for r in records}
        if len(distinct_archives) <= 1:
            continue
        distinct_hashes = {r.class_sha256 for r in records}
        identical = len(distinct_hashes) == 1
        occ = tuple(
            {
                "archive_location": r.archive_location,
                "entry_path": r.entry_path,
                "class_sha256": r.class_sha256,
                "major_version": r.major_version,
            }
            for r in records
        )
        ev = tuple(
            EvidenceRecord(
                source=EvidenceSource.ARCHIVE_OBSERVED,
                provenance=f"{r.archive_location}!/{r.entry_path}",
                status=ObservationStatus.VERIFIED,
                details={"sha256": r.class_sha256, "major_version": r.major_version},
            )
            for r in records
        )
        note = (
            "Duplicate class observed in multiple archives with identical SHA-256 bytecode hashes. "
            "Presence of duplicates does not by itself prove runtime classloader failure."
            if identical
            else "Duplicate class observed in multiple archives with DIFFERENT SHA-256 bytecode hashes. "
            "Actual runtime class selection depends on server/JVM classloader order and cannot be claimed from static archives alone."
        )
        duplicates.append(
            DuplicateClassFinding(
                fqcn=fqcn,
                multi_release_version=mr_ver,
                occurrences=occ,
                identical_hashes=identical,
                note=note,
                evidence=ev,
            )
        )

    majors = sorted(major_counts.keys())
    labels = {m: JAVA_MAJOR_VERSION_MAP.get(m, f"Java (major {m})") for m in majors}

    return BytecodeSummary(
        total_classes_scanned=total_classes,
        major_version_counts=dict(major_counts),
        major_version_labels=labels,
        min_major_version=majors[0] if majors else None,
        max_major_version=majors[-1] if majors else None,
        multi_release_entries_count=mr_count,
        duplicate_classes=tuple(duplicates),
        status=ObservationStatus.VERIFIED if total_classes > 0 else ObservationStatus.UNKNOWN,
        limitation=(
            "Archives contained zero readable .class entries." if total_classes == 0 else None
        ),
    )
