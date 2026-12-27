"""Read-only importer for server library inventories, classloading logs, and test outputs (T25 - P1)."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

from java_architecture_explorer.analyzers.archive_inspector import ArchiveInventory
from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)
from java_architecture_explorer.core.redaction import SecretRedactor

_VERBOSE_CLASS_JDK8_RE = re.compile(r"\[Loaded\s+([A-Za-z0-9_.$]+)\s+from\s+([^\]]+)\]")
_VERBOSE_CLASS_JDK11_RE = re.compile(r"\[class,load\]\s+([A-Za-z0-9_.$]+)\s+source:\s+(.+)")

_RUNTIME_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "reflective_access_failure",
        re.compile(r"(InaccessibleObjectException|IllegalAccessException.*module\s+\S+\s+does not open)", re.IGNORECASE),
        "Inferred cause: Java 9+/21 strong JPMS module encapsulation blocked reflective access; check --add-opens or library upgrade.",
    ),
    (
        "class_or_provider_conflict",
        re.compile(
            r"(LinkageError|NoSuchMethodError|IncompatibleClassChangeError|ServiceConfigurationError|Provider.*could not be instantiated|JAXBException)",
            re.IGNORECASE,
        ),
        "Inferred cause: Potential classloader version conflict, missing EE/JAXB implementation, or duplicate provider between application and server libraries.",
    ),
    (
        "missing_class_at_runtime",
        re.compile(r"(ClassNotFoundException|NoClassDefFoundError):\s*([^\s\r\n]+)", re.IGNORECASE),
        "Inferred cause: Required class was not visible to the runtime classloader (check provided/server libraries or removed JDK modules).",
    ),
)


@dataclasses.dataclass(frozen=True)
class ObservedClassOrigin:
    """Runtime classloader origin backed strictly by imported classloading logs."""

    fqcn: str
    origin_source: str
    provenance: str

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class RuntimeErrorObservation:
    """Strictly separates observed runtime error line from inferred root-cause hypothesis."""

    category: str
    observed_error: str
    inferred_cause: str
    provenance: str
    observed_status: ObservationStatus = ObservationStatus.VERIFIED
    inferred_status: ObservationStatus = ObservationStatus.INFERRED

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "observed_error": self.observed_error,
            "inferred_cause": self.inferred_cause,
            "provenance": self.provenance,
            "observed_status": self.observed_status.value,
            "inferred_status": self.inferred_status.value,
        }


@dataclasses.dataclass(frozen=True)
class RuntimeEvidenceReport:
    """Normalized read-only runtime evidence attributed to run, Java, WebLogic, and app identity."""

    run_label: str
    java_version: str | None
    weblogic_version: str | None
    application_identity: str | None
    server_libraries: tuple[str, ...]
    server_vs_app_overlaps: tuple[dict[str, str], ...]
    observed_class_origins: tuple[ObservedClassOrigin, ...]
    runtime_errors: tuple[RuntimeErrorObservation, ...]
    class_origin_status: ObservationStatus
    limitations: tuple[str, ...]
    evidence: tuple[EvidenceRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_label": self.run_label,
            "java_version": self.java_version,
            "weblogic_version": self.weblogic_version,
            "application_identity": self.application_identity,
            "server_libraries": list(self.server_libraries),
            "server_vs_app_overlaps": list(self.server_vs_app_overlaps),
            "observed_class_origins": [c.to_dict() for c in self.observed_class_origins],
            "runtime_errors": [e.to_dict() for e in self.runtime_errors],
            "class_origin_status": self.class_origin_status.value,
            "limitations": list(self.limitations),
            "evidence": [e.to_dict() for e in self.evidence],
        }


def import_runtime_evidence(
    *,
    run_label: str = "imported-runtime",
    java_version: str | None = None,
    weblogic_version: str | None = None,
    application_identity: str | None = None,
    server_inventory_paths: list[Path] | tuple[Path, ...] = (),
    log_paths: list[Path] | tuple[Path, ...] = (),
    app_archives: list[ArchiveInventory] | tuple[ArchiveInventory, ...] = (),
    redactor: SecretRedactor | None = None,
) -> RuntimeEvidenceReport:
    """Import user-selected server library inventories and runtime/test logs read-only.

    Never starts WebLogic, edits domains, deploys applications, or requires Docker.
    """
    effective_redactor = redactor or SecretRedactor()
    server_libs: list[str] = []
    origins: list[ObservedClassOrigin] = []
    errors: list[RuntimeErrorObservation] = []
    evidence: list[EvidenceRecord] = []
    limitations: list[str] = []

    # 1. Server library inventories (plain text list of JAR filenames/paths)
    for inv_path in server_inventory_paths:
        if not inv_path.is_file():
            limitations.append(f"Server inventory file not found: '{inv_path}'")
            continue
        text = inv_path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            item = line.strip()
            if item and not item.startswith("#"):
                server_libs.append(Path(item).name)
        evidence.append(
            EvidenceRecord(
                source=EvidenceSource.RUNTIME_OBSERVED,
                provenance=str(inv_path.name),
                status=ObservationStatus.VERIFIED,
            )
        )

    # Correlate server JAR base stems against app-packaged JARs (candidate overlap only!)
    def _jar_stem_base(name: str) -> str:
        stem = name[:-4] if name.lower().endswith(".jar") else name
        return re.sub(r"-[0-9]+(?:\.[0-9A-Za-z_-]+)*$", "", stem).lower()

    server_by_base: dict[str, list[str]] = {}
    for slib in server_libs:
        server_by_base.setdefault(_jar_stem_base(slib), []).append(slib)

    overlaps: list[dict[str, str]] = []
    for top in app_archives:
        for arch in top.all_nested_archives():
            jar_name = arch.display_location.split("/")[-1]
            base = _jar_stem_base(jar_name)
            if base in server_by_base:
                for match_srv in server_by_base[base]:
                    overlaps.append(
                        {
                            "app_archive": arch.display_location,
                            "server_library": match_srv,
                            "note": "Candidate app-vs-server library overlap; actual classloader winner requires classloading logs.",
                        }
                    )

    # 2. Classloading logs and runtime/test logs
    for log_path in log_paths:
        if not log_path.is_file():
            limitations.append(f"Runtime log file not found: '{log_path}'")
            continue
        text = log_path.read_text(encoding="utf-8", errors="replace")
        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            line = effective_redactor.redact_text(raw_line.strip())
            if not line:
                continue
            prov = f"{log_path.name}:{lineno}"

            m8 = _VERBOSE_CLASS_JDK8_RE.search(line)
            if m8:
                origins.append(
                    ObservedClassOrigin(
                        fqcn=m8.group(1),
                        origin_source=m8.group(2).strip(),
                        provenance=prov,
                    )
                )
                continue
            m11 = _VERBOSE_CLASS_JDK11_RE.search(line)
            if m11:
                origins.append(
                    ObservedClassOrigin(
                        fqcn=m11.group(1),
                        origin_source=m11.group(2).strip(),
                        provenance=prov,
                    )
                )
                continue

            for cat, pattern, cause_hint in _RUNTIME_ERROR_PATTERNS:
                if pattern.search(line):
                    errors.append(
                        RuntimeErrorObservation(
                            category=cat,
                            observed_error=line,
                            inferred_cause=cause_hint,
                            provenance=prov,
                        )
                    )
                    break

        evidence.append(
            EvidenceRecord(
                source=EvidenceSource.RUNTIME_OBSERVED,
                provenance=log_path.name,
                status=ObservationStatus.VERIFIED,
            )
        )

    if origins:
        origin_status = ObservationStatus.VERIFIED
    else:
        origin_status = ObservationStatus.UNKNOWN
        limitations.append(
            "No verbose classloading origin lines found in imported logs; runtime classloader origin remains UNKNOWN."
        )

    if not log_paths:
        limitations.append("No runtime or test logs imported; absence of errors is NOT proof of runtime compatibility.")

    return RuntimeEvidenceReport(
        run_label=run_label,
        java_version=java_version,
        weblogic_version=weblogic_version,
        application_identity=application_identity,
        server_libraries=tuple(dict.fromkeys(server_libs)),
        server_vs_app_overlaps=tuple(overlaps),
        observed_class_origins=tuple(origins),
        runtime_errors=tuple(errors),
        class_origin_status=origin_status,
        limitations=tuple(dict.fromkeys(limitations)),
        evidence=tuple(evidence),
    )
