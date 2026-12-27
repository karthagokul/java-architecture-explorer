"""Evidence-backed application integration technology discovery (T20 - P1)."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

from java_architecture_explorer.analyzers.java_source_scanner import JavaSourceAnalysis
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
)


@dataclasses.dataclass(frozen=True)
class IntegrationFinding:
    """Detected integration technology with explicit evidence correlation and strength."""

    technology: str  # "REST" | "SOAP" | "OData" | "JMS" | "JDBC" | "JPA/ORM"
    confidence: str  # "source_and_config" | "source_observed" | "config_observed" | "dependency_only"
    summary: str
    endpoints_or_resources: tuple[str, ...]
    evidence: tuple[EvidenceRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "technology": self.technology,
            "confidence": self.confidence,
            "summary": self.summary,
            "endpoints_or_resources": list(self.endpoints_or_resources),
            "evidence": [e.to_dict() for e in self.evidence],
        }


_TECH_RULES: dict[str, dict[str, tuple[str, ...]]] = {
    "REST": {
        "imports": ("javax.ws.rs.", "jakarta.ws.rs.", "org.springframework.web.bind.annotation."),
        "annotations": ("Path", "GET", "POST", "PUT", "DELETE", "RestController", "RequestMapping"),
        "deps": ("jersey", "resteasy", "jaxrs", "jsr311", "jakarta.ws.rs", "spring-web"),
    },
    "SOAP": {
        "imports": ("javax.xml.ws.", "jakarta.xml.ws.", "javax.jws.", "jakarta.jws.", "org.apache.cxf."),
        "annotations": ("WebService", "WebMethod", "SOAPBinding"),
        "deps": ("cxf-rt-frontend-jaxws", "jaxws", "jakarta.xml.ws", "axis2"),
    },
    "OData": {
        "imports": ("org.apache.olingo.",),
        "annotations": (),
        "deps": ("olingo-odata", "org.apache.olingo"),
    },
    "JMS": {
        "imports": ("javax.jms.", "jakarta.jms.", "org.apache.activemq."),
        "annotations": ("MessageDriven", "JmsListener"),
        "deps": ("activemq", "artemis", "javax.jms", "jakarta.jms", "spring-jms"),
    },
    "JDBC": {
        "imports": ("java.sql.", "javax.sql.DataSource"),
        "annotations": (),
        "deps": ("ojdbc", "postgresql", "mysql-connector", "mssql-jdbc", "h2", "hikaricp"),
    },
    "JPA/ORM": {
        "imports": ("javax.persistence.", "jakarta.persistence.", "org.hibernate."),
        "annotations": ("Entity", "PersistenceContext", "Table"),
        "deps": ("hibernate-core", "eclipselink", "jakarta.persistence", "javax.persistence", "spring-data-jpa"),
    },
}

_PATH_ANNOTATION_RE = re.compile(r'@Path\s*\(\s*"([^"]+)"\s*\)')
_RESOURCE_LOOKUP_RE = re.compile(r'@Resource\s*\([^)]*(?:lookup|mappedName|name)\s*=\s*"([^"]+)"')
_JDBC_URL_RE = re.compile(r"jdbc:[a-zA-Z0-9+._-]+://[^\s\"'<>]+")


def discover_integration_technologies(
    project_root: str | Path,
    *,
    source_analysis: JavaSourceAnalysis | None = None,
    parsed_poms: dict[str, ParsedPom] | None = None,
    redactor: SecretRedactor | None = None,
) -> tuple[IntegrationFinding, ...]:
    """Correlate Java source, config descriptors, and Maven dependencies into integration findings.

    A Maven dependency alone is explicitly classified as `dependency_only` (presence, not usage).
    Credentials and sensitive URLs are redacted; external reachability is never claimed.
    """
    root = Path(project_root).expanduser().resolve()
    effective_redactor = redactor or SecretRedactor()
    findings: list[IntegrationFinding] = []

    source_ev: dict[str, list[EvidenceRecord]] = {t: [] for t in _TECH_RULES}
    config_ev: dict[str, list[EvidenceRecord]] = {t: [] for t in _TECH_RULES}
    dep_ev: dict[str, list[EvidenceRecord]] = {t: [] for t in _TECH_RULES}
    resources: dict[str, list[str]] = {t: [] for t in _TECH_RULES}

    # 1. Source annotations & imports
    if source_analysis is not None:
        for unit in source_analysis.units:
            if unit.source_root_kind == "test":
                continue
            file_path = root / unit.relative_path
            raw_text = ""
            if file_path.is_file():
                try:
                    raw_text = file_path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    raw_text = ""

            all_imps = [sym for sym, _ in (*unit.imports, *unit.wildcard_imports)]
            all_anns = {ann for ann, _ in unit.annotations}

            for tech, rule in _TECH_RULES.items():
                matched_imp = next(
                    (s for s in all_imps if any(s.startswith(pref) for pref in rule["imports"])),
                    None,
                )
                matched_ann = next((a for a in all_anns if a in rule["annotations"]), None)
                if matched_imp or matched_ann:
                    source_ev[tech].append(
                        EvidenceRecord(
                            source=EvidenceSource.STATICALLY_INFERRED,
                            provenance=unit.relative_path,
                            status=ObservationStatus.INFERRED,
                            details={
                                "import": matched_imp,
                                "annotation": matched_ann,
                            },
                        )
                    )
                    if tech == "REST":
                        for m in _PATH_ANNOTATION_RE.finditer(raw_text):
                            resources["REST"].append(f"@Path({m.group(1)})")
                    if tech in ("JDBC", "JMS"):
                        for m in _RESOURCE_LOOKUP_RE.finditer(raw_text):
                            resources[tech].append(f"JNDI:{effective_redactor.redact_text(m.group(1))}")
                    if tech == "JDBC":
                        for m in _JDBC_URL_RE.finditer(raw_text):
                            resources["JDBC"].append(effective_redactor.redact_text(m.group(0)))

    # 2. Config descriptors (persistence.xml, *.wsdl, application.properties)
    ignored = {".git", ".venv", "target", "node_modules"}
    for cfg_file in sorted(root.rglob("persistence.xml")):
        if any(p in ignored for p in cfg_file.relative_to(root).parts):
            continue
        rel = cfg_file.relative_to(root).as_posix()
        try:
            xml_root = safe_parse_xml_file(cfg_file)
            for pu in find_children(xml_root, "persistence-unit"):
                pu_name = pu.attrib.get("name", "<unnamed>")
                resources["JPA/ORM"].append(f"persistence-unit:{pu_name}")
                jta = child_text(pu, "jta-data-source") or child_text(pu, "non-jta-data-source")
                if jta:
                    resources["JDBC"].append(f"DataSource:{effective_redactor.redact_text(jta)}")
                    config_ev["JDBC"].append(
                        EvidenceRecord(
                            source=EvidenceSource.STATICALLY_INFERRED,
                            provenance=rel,
                            status=ObservationStatus.VERIFIED,
                        )
                    )
            config_ev["JPA/ORM"].append(
                EvidenceRecord(
                    source=EvidenceSource.STATICALLY_INFERRED,
                    provenance=rel,
                    status=ObservationStatus.VERIFIED,
                )
            )
        except UnsafeXMLError:
            pass

    for wsdl_file in sorted(root.rglob("*.wsdl")):
        if any(p in ignored for p in wsdl_file.relative_to(root).parts):
            continue
        rel = wsdl_file.relative_to(root).as_posix()
        config_ev["SOAP"].append(
            EvidenceRecord(
                source=EvidenceSource.STATICALLY_INFERRED,
                provenance=rel,
                status=ObservationStatus.VERIFIED,
            )
        )
        resources["SOAP"].append(f"WSDL:{rel}")

    # 3. Maven declared dependencies (presence only!)
    if parsed_poms:
        for mod_id, pom in parsed_poms.items():
            for dep in pom.dependencies:
                if dep.scope == "test":
                    continue
                coord_low = dep.ga.lower()
                for tech, rule in _TECH_RULES.items():
                    if any(marker in coord_low for marker in rule["deps"]):
                        dep_ev[tech].append(
                            EvidenceRecord(
                                source=EvidenceSource.DECLARED,
                                provenance=f"{mod_id}:{dep.ga}",
                                status=ObservationStatus.VERIFIED,
                                limitation="Dependency presence alone does not prove active source usage.",
                            )
                        )

    # 4. Synthesize correlated findings per technology
    for tech in _TECH_RULES:
        s_ev = source_ev[tech]
        c_ev = config_ev[tech]
        d_ev = dep_ev[tech]
        if not (s_ev or c_ev or d_ev):
            continue

        if s_ev and c_ev:
            confidence = "source_and_config"
            summary = f"{tech} usage inferred from Java source and configuration descriptors (static only; external reachability not verified)."
        elif s_ev:
            confidence = "source_observed"
            summary = f"{tech} indicators observed in Java source (static only; runtime invocation not verified)."
        elif c_ev:
            confidence = "config_observed"
            summary = f"{tech} configuration descriptors observed (static only)."
        else:
            confidence = "dependency_only"
            summary = f"{tech} dependency declared in POM, but no source or descriptor usage was observed (presence only)."

        findings.append(
            IntegrationFinding(
                technology=tech,
                confidence=confidence,
                summary=summary,
                endpoints_or_resources=tuple(dict.fromkeys(resources[tech])),
                evidence=tuple([*s_ev, *c_ev, *d_ev]),
            )
        )

    return tuple(findings)
