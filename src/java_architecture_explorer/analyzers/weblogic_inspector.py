"""Optional read-only WebLogic deployment descriptor and provided-API inspector (T24 - P1)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from java_architecture_explorer.analyzers.pom_parser import ParsedPom
from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)
from java_architecture_explorer.core.redaction import SecretRedactor
from java_architecture_explorer.core.xml_safe import (
    UnsafeXMLError,
    child_text,
    find_children,
    safe_parse_xml_file,
    strip_xml_namespace,
)

# Known Java EE / WebLogic server-supplied API prefixes (candidate catalog only!)
WEBLOGIC_SERVER_API_PREFIXES: tuple[str, ...] = (
    "javax.servlet:",
    "jakarta.servlet:",
    "javax.ejb:",
    "javax.jms:",
    "javax.transaction:",
    "javax.persistence:",
    "javax.xml.ws:",
    "javax.ws.rs:",
    "com.oracle.weblogic:",
    "weblogic:",
)


@dataclasses.dataclass(frozen=True)
class WebLogicInspectionResult:
    """Optional WebLogic descriptor evidence and candidate server-supplied APIs."""

    is_weblogic_project: bool
    descriptors_parsed: tuple[str, ...]
    prefer_application_packages: tuple[str, ...]
    prefer_application_resources: tuple[str, ...]
    prefer_web_inf_classes: bool | None
    library_refs: tuple[dict[str, str], ...]
    context_roots: tuple[str, ...]
    configured_resources: tuple[str, ...]
    provided_dependencies: tuple[dict[str, Any], ...]
    server_supplied_candidates: tuple[str, ...]
    warnings: tuple[str, ...]
    evidence: tuple[EvidenceRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_weblogic_project": self.is_weblogic_project,
            "descriptors_parsed": list(self.descriptors_parsed),
            "prefer_application_packages": list(self.prefer_application_packages),
            "prefer_application_resources": list(self.prefer_application_resources),
            "prefer_web_inf_classes": self.prefer_web_inf_classes,
            "library_refs": list(self.library_refs),
            "context_roots": list(self.context_roots),
            "configured_resources": list(self.configured_resources),
            "provided_dependencies": list(self.provided_dependencies),
            "server_supplied_candidates": list(self.server_supplied_candidates),
            "warnings": list(self.warnings),
            "evidence": [e.to_dict() for e in self.evidence],
        }


def _iter_descendants(root: Any, local_name: str) -> list[Any]:
    return [el for el in root.iter() if strip_xml_namespace(el.tag) == local_name]


def inspect_weblogic_descriptors(
    project_root: str | Path,
    *,
    parsed_poms: dict[str, ParsedPom] | None = None,
    redactor: SecretRedactor | None = None,
) -> WebLogicInspectionResult:
    """Safely parse web.xml, weblogic.xml, and weblogic-application.xml without execution."""
    root = Path(project_root).expanduser().resolve()
    effective_redactor = redactor or SecretRedactor()
    ignored = {".git", ".venv", "target", "node_modules"}

    descriptor_names = {"web.xml", "weblogic.xml", "weblogic-application.xml", "weblogic-ejb-jar.xml"}
    descriptors_parsed: list[str] = []
    prefer_pkgs: list[str] = []
    prefer_res: list[str] = []
    prefer_web_inf: bool | None = None
    lib_refs: list[dict[str, str]] = []
    context_roots: list[str] = []
    resources: list[str] = []
    warnings: list[str] = []
    evidence: list[EvidenceRecord] = []
    weblogic_specific_found = False

    for path in sorted(root.rglob("*.xml")):
        if path.name not in descriptor_names:
            continue
        rel_parts = path.relative_to(root).parts
        if any(p in ignored for p in rel_parts):
            continue
        rel = path.relative_to(root).as_posix()
        try:
            xml_root = safe_parse_xml_file(path)
        except UnsafeXMLError as exc:
            warnings.append(f"Failed to safely parse descriptor '{rel}': {exc}")
            evidence.append(
                EvidenceRecord(
                    source=EvidenceSource.STATICALLY_INFERRED,
                    provenance=rel,
                    status=ObservationStatus.FAILED,
                    limitation=str(exc),
                )
            )
            continue

        descriptors_parsed.append(rel)
        if path.name.startswith("weblogic"):
            weblogic_specific_found = True

        for container in _iter_descendants(xml_root, "prefer-application-packages"):
            for pkg_el in find_children(container, "package-name"):
                if pkg_el.text and pkg_el.text.strip():
                    prefer_pkgs.append(pkg_el.text.strip())

        for container in _iter_descendants(xml_root, "prefer-application-resources"):
            for res_el in find_children(container, "resource-name"):
                if res_el.text and res_el.text.strip():
                    prefer_res.append(res_el.text.strip())

        for pref_el in _iter_descendants(xml_root, "prefer-web-inf-classes"):
            if pref_el.text and pref_el.text.strip():
                prefer_web_inf = pref_el.text.strip().lower() == "true"

        for ref_el in _iter_descendants(xml_root, "library-ref"):
            lib_name = child_text(ref_el, "library-name")
            spec_ver = child_text(ref_el, "specification-version") or ""
            impl_ver = child_text(ref_el, "implementation-version") or ""
            if lib_name:
                lib_refs.append(
                    {
                        "library_name": lib_name,
                        "specification_version": spec_ver,
                        "implementation_version": impl_ver,
                        "provenance": rel,
                    }
                )

        for ctx_el in _iter_descendants(xml_root, "context-root"):
            if ctx_el.text and ctx_el.text.strip():
                context_roots.append(ctx_el.text.strip())

        for rref in _iter_descendants(xml_root, "resource-ref"):
            rname = child_text(rref, "res-ref-name")
            rtype = child_text(rref, "res-type")
            if rname:
                resources.append(
                    effective_redactor.redact_text(
                        f"{rname} ({rtype})" if rtype else rname
                    )
                )

        for rdesc in _iter_descendants(xml_root, "resource-description"):
            rname = child_text(rdesc, "res-ref-name")
            jndi = child_text(rdesc, "jndi-name")
            if rname or jndi:
                resources.append(
                    effective_redactor.redact_text(f"{rname or '?'} -> JNDI:{jndi or '?'}")
                )

        evidence.append(
            EvidenceRecord(
                source=EvidenceSource.STATICALLY_INFERRED,
                provenance=rel,
                status=ObservationStatus.VERIFIED,
                limitation="Static descriptor declaration only; actual WebLogic runtime classloader order requires runtime logs.",
            )
        )

    provided_deps: list[dict[str, Any]] = []
    server_candidates: list[str] = []
    if parsed_poms:
        for mod_id, pom in sorted(parsed_poms.items()):
            for dep in pom.dependencies:
                if dep.scope == "provided":
                    provided_deps.append(
                        {
                            "module": mod_id,
                            "coordinate": dep.ga,
                            "version": dep.effective_known_version,
                            "provenance": dep.provenance,
                        }
                    )
                    if weblogic_specific_found and any(
                        dep.ga.lower().startswith(pref) for pref in WEBLOGIC_SERVER_API_PREFIXES
                    ):
                        server_candidates.append(dep.ga)

    return WebLogicInspectionResult(
        is_weblogic_project=weblogic_specific_found,
        descriptors_parsed=tuple(descriptors_parsed),
        prefer_application_packages=tuple(dict.fromkeys(prefer_pkgs)),
        prefer_application_resources=tuple(dict.fromkeys(prefer_res)),
        prefer_web_inf_classes=prefer_web_inf,
        library_refs=tuple(lib_refs),
        context_roots=tuple(dict.fromkeys(context_roots)),
        configured_resources=tuple(dict.fromkeys(resources)),
        provided_dependencies=tuple(provided_deps),
        server_supplied_candidates=tuple(dict.fromkeys(server_candidates)),
        warnings=tuple(warnings),
        evidence=tuple(evidence),
    )
