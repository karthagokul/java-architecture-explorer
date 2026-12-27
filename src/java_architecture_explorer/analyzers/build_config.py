"""Maven build configuration, compiler settings, plugin, and scope inventory (T13)."""

from __future__ import annotations

import dataclasses
from typing import Any

from java_architecture_explorer.analyzers.pom_parser import DeclaredPlugin, ParsedPom
from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)
from java_architecture_explorer.core.xml_safe import (
    UnsafeXMLError,
    child_text,
    find_children,
    safe_parse_xml_string,
    strip_xml_namespace,
)


@dataclasses.dataclass(frozen=True)
class CompilerSettings:
    """Java compiler settings extracted from POM properties and maven-compiler-plugin."""

    source: str | None
    target: str | None
    release: str | None
    evidence_source: EvidenceSource
    provenance: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "release": self.release,
            "evidence_source": self.evidence_source.value,
            "provenance": self.provenance,
        }


@dataclasses.dataclass(frozen=True)
class ModuleBuildInventory:
    """Declared vs effective Maven build configuration inventory for a single module."""

    module_id: str
    packaging: str
    declared_compiler: CompilerSettings
    effective_compiler: CompilerSettings | None
    build_plugins: tuple[DeclaredPlugin, ...]
    managed_plugins: tuple[DeclaredPlugin, ...]
    plugin_dependencies: tuple[dict[str, Any], ...]
    dependency_scope_counts: dict[str, int]
    active_profiles: tuple[str, ...]
    evidence: tuple[EvidenceRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "module_id": self.module_id,
            "packaging": self.packaging,
            "declared_compiler": self.declared_compiler.to_dict(),
            "effective_compiler": (
                self.effective_compiler.to_dict() if self.effective_compiler else None
            ),
            "build_plugins": [p.to_dict() for p in self.build_plugins],
            "managed_plugins": [p.to_dict() for p in self.managed_plugins],
            "plugin_dependencies": list(self.plugin_dependencies),
            "dependency_scope_counts": dict(self.dependency_scope_counts),
            "active_profiles": list(self.active_profiles),
            "evidence": [e.to_dict() for e in self.evidence],
        }


def _extract_compiler_from_pom(pom: ParsedPom) -> CompilerSettings:
    props = pom.effective_properties
    source = props.get("maven.compiler.source") or props.get("java.version")
    target = props.get("maven.compiler.target") or props.get("java.version")
    release = props.get("maven.compiler.release")
    prov = f"{pom.relative_path}#properties"

    for plugin in (*pom.plugin_management, *pom.plugins):
        if plugin.artifact_id == "maven-compiler-plugin":
            cfg = plugin.configuration
            if cfg.get("source"):
                source = cfg["source"]
                prov = plugin.provenance
            if cfg.get("target"):
                target = cfg["target"]
                prov = plugin.provenance
            if cfg.get("release"):
                release = cfg["release"]
                prov = plugin.provenance

    return CompilerSettings(
        source=source,
        target=target,
        release=release,
        evidence_source=EvidenceSource.DECLARED,
        provenance=prov,
    )


def _extract_effective_compiler_by_module(effective_pom_xml: str) -> dict[str, CompilerSettings]:
    """Parse Maven effective-pom XML (single <project> or reactor <projects>) safely."""
    if not effective_pom_xml.strip():
        return {}
    # Effective POM output sometimes includes leading XML comments/text before <?xml or <project
    idx = effective_pom_xml.find("<")
    if idx < 0:
        return {}
    try:
        root = safe_parse_xml_string(effective_pom_xml[idx:], "effective-pom.xml")
    except UnsafeXMLError:
        return {}

    root_tag = strip_xml_namespace(root.tag)
    projects = find_children(root, "project") if root_tag == "projects" else [root]
    out: dict[str, CompilerSettings] = {}

    for proj in projects:
        g = child_text(proj, "groupId")
        a = child_text(proj, "artifactId")
        if not (g and a):
            continue
        mod_id = f"{g}:{a}"
        props: dict[str, str] = {}
        for props_el in find_children(proj, "properties"):
            for child in props_el:
                props[strip_xml_namespace(child.tag)] = (child.text or "").strip()
        source = props.get("maven.compiler.source")
        target = props.get("maven.compiler.target")
        release = props.get("maven.compiler.release")

        build_el = next(iter(find_children(proj, "build")), None)
        plugins_el = next(iter(find_children(build_el, "plugins")), None) if build_el is not None else None
        if plugins_el is not None:
            for p_el in find_children(plugins_el, "plugin"):
                if child_text(p_el, "artifactId") == "maven-compiler-plugin":
                    for cfg_el in find_children(p_el, "configuration"):
                        source = child_text(cfg_el, "source") or source
                        target = child_text(cfg_el, "target") or target
                        release = child_text(cfg_el, "release") or release

        out[mod_id] = CompilerSettings(
            source=source,
            target=target,
            release=release,
            evidence_source=EvidenceSource.MAVEN_RESOLVED,
            provenance=f"maven:effective-pom:{mod_id}",
        )
    return out


def build_configuration_inventory(
    parsed_poms: dict[str, ParsedPom],
    *,
    effective_pom_xml: str = "",
    active_profiles: tuple[str, ...] = (),
) -> dict[str, ModuleBuildInventory]:
    """Produce per-module build plugin, compiler, and scope inventories (declared vs effective)."""
    effective_compilers = _extract_effective_compiler_by_module(effective_pom_xml)
    inventory: dict[str, ModuleBuildInventory] = {}

    for mod_id, pom in sorted(parsed_poms.items()):
        declared_comp = _extract_compiler_from_pom(pom)
        eff_comp = effective_compilers.get(mod_id)

        scope_counts: dict[str, int] = {
            "compile": 0,
            "runtime": 0,
            "test": 0,
            "provided": 0,
            "system": 0,
            "import": len(pom.bom_imports),
        }
        for dep in pom.dependencies:
            scope_counts[dep.scope] = scope_counts.get(dep.scope, 0) + 1

        # Keep plugin dependencies strictly separate from application dependencies
        plugin_deps: list[dict[str, Any]] = []
        for plugin in pom.plugins:
            for pdep in plugin.plugin_dependencies:
                plugin_deps.append(
                    {
                        "plugin": plugin.ga,
                        "dependency": pdep.ga,
                        "version": pdep.effective_known_version,
                        "scope": pdep.scope,
                        "provenance": pdep.provenance,
                    }
                )

        ev = [
            EvidenceRecord(
                source=EvidenceSource.DECLARED,
                provenance=pom.relative_path,
                status=ObservationStatus.VERIFIED,
            )
        ]
        if eff_comp is not None:
            ev.append(
                EvidenceRecord(
                    source=EvidenceSource.MAVEN_RESOLVED,
                    provenance=eff_comp.provenance,
                    status=ObservationStatus.VERIFIED,
                )
            )

        inventory[mod_id] = ModuleBuildInventory(
            module_id=mod_id,
            packaging=pom.packaging,
            declared_compiler=declared_comp,
            effective_compiler=eff_comp,
            build_plugins=pom.plugins,
            managed_plugins=pom.plugin_management,
            plugin_dependencies=tuple(plugin_deps),
            dependency_scope_counts=scope_counts,
            active_profiles=active_profiles,
            evidence=tuple(ev),
        )

    return inventory
