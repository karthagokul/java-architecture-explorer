"""Static Maven POM parser with local parent/property/BOM inheritance resolution (T09)."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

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

_EXPR_RE = re.compile(r"\$\{([^}]+)\}")


@dataclasses.dataclass(frozen=True)
class MavenCoordinate:
    group_id: str | None
    artifact_id: str | None
    version: str | None
    relative_path: str | None = None

    @property
    def ga(self) -> str:
        return f"{self.group_id or '?'}:{self.artifact_id or '?'}"

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class DeclaredDependency:
    group_id: str
    artifact_id: str
    declared_version: str | None
    effective_known_version: str | None
    scope: str
    optional: bool
    dep_type: str
    classifier: str | None
    exclusions: tuple[str, ...]
    managed: bool  # True if from dependencyManagement, False if actual dependency
    version_source: str  # "declared" | "managed_local" | "unresolved" | "inherited"
    unresolved_expressions: tuple[str, ...]
    provenance: str

    @property
    def ga(self) -> str:
        return f"{self.group_id}:{self.artifact_id}"

    def to_dict(self) -> dict[str, Any]:
        data = dataclasses.asdict(self)
        data["exclusions"] = list(self.exclusions)
        data["unresolved_expressions"] = list(self.unresolved_expressions)
        return data


@dataclasses.dataclass(frozen=True)
class PluginExecution:
    execution_id: str
    phase: str | None
    goals: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_id": self.execution_id,
            "phase": self.phase,
            "goals": list(self.goals),
        }


@dataclasses.dataclass(frozen=True)
class DeclaredPlugin:
    group_id: str
    artifact_id: str
    version: str | None
    managed: bool  # True if from pluginManagement, False if in build/plugins
    executions: tuple[PluginExecution, ...]
    plugin_dependencies: tuple[DeclaredDependency, ...]
    configuration: dict[str, str]
    provenance: str

    @property
    def ga(self) -> str:
        return f"{self.group_id}:{self.artifact_id}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "artifact_id": self.artifact_id,
            "version": self.version,
            "managed": self.managed,
            "executions": [e.to_dict() for e in self.executions],
            "plugin_dependencies": [d.to_dict() for d in self.plugin_dependencies],
            "configuration": dict(self.configuration),
            "provenance": self.provenance,
        }


@dataclasses.dataclass(frozen=True)
class DeclaredProfile:
    profile_id: str
    active_by_default: bool
    activation_conditions: dict[str, str]
    properties: dict[str, str]
    modules: tuple[str, ...]
    dependencies: tuple[DeclaredDependency, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "active_by_default": self.active_by_default,
            "activation_conditions": dict(self.activation_conditions),
            "properties": dict(self.properties),
            "modules": list(self.modules),
            "dependencies": [d.to_dict() for d in self.dependencies],
        }


@dataclasses.dataclass(frozen=True)
class ParsedPom:
    """Normalized POM representation with explicit inheritance and unresolved markers."""

    pom_path: str
    relative_path: str
    group_id: str | None
    artifact_id: str | None
    version: str | None
    packaging: str
    parent: MavenCoordinate | None
    parent_resolved_locally: bool
    external_parent: bool
    properties: dict[str, str]
    effective_properties: dict[str, str]
    dependencies: tuple[DeclaredDependency, ...]
    dependency_management: tuple[DeclaredDependency, ...]
    bom_imports: tuple[DeclaredDependency, ...]
    plugins: tuple[DeclaredPlugin, ...]
    plugin_management: tuple[DeclaredPlugin, ...]
    repositories: tuple[dict[str, str], ...]
    profiles: tuple[DeclaredProfile, ...]
    unresolved_items: tuple[str, ...]
    errors: tuple[str, ...]
    evidence: tuple[EvidenceRecord, ...]

    @property
    def module_id(self) -> str:
        if self.group_id and self.artifact_id:
            return f"{self.group_id}:{self.artifact_id}"
        return self.artifact_id or self.relative_path

    def to_dict(self) -> dict[str, Any]:
        return {
            "pom_path": self.pom_path,
            "relative_path": self.relative_path,
            "module_id": self.module_id,
            "group_id": self.group_id,
            "artifact_id": self.artifact_id,
            "version": self.version,
            "packaging": self.packaging,
            "parent": self.parent.to_dict() if self.parent else None,
            "parent_resolved_locally": self.parent_resolved_locally,
            "external_parent": self.external_parent,
            "properties": dict(self.properties),
            "effective_properties": dict(self.effective_properties),
            "dependencies": [d.to_dict() for d in self.dependencies],
            "dependency_management": [d.to_dict() for d in self.dependency_management],
            "bom_imports": [d.to_dict() for d in self.bom_imports],
            "plugins": [p.to_dict() for p in self.plugins],
            "plugin_management": [p.to_dict() for p in self.plugin_management],
            "repositories": list(self.repositories),
            "profiles": [p.to_dict() for p in self.profiles],
            "unresolved_items": list(self.unresolved_items),
            "errors": list(self.errors),
            "evidence": [e.to_dict() for e in self.evidence],
        }


def _resolve_placeholders(
    value: str | None,
    props: dict[str, str],
    max_depth: int = 8,
) -> tuple[str | None, tuple[str, ...]]:
    """Interpolate `${...}` placeholders using known properties with cycle protection."""
    if value is None:
        return None, ()
    current = value
    for _ in range(max_depth):
        matches = list(_EXPR_RE.finditer(current))
        if not matches:
            return current, ()
        changed = False
        for match in matches:
            key = match.group(1).strip()
            if key in props and props[key] != match.group(0):
                current = current.replace(match.group(0), props[key])
                changed = True
        if not changed:
            break
    unresolved = tuple(dict.fromkeys(m.group(0) for m in _EXPR_RE.finditer(current)))
    return current, unresolved


def _parse_dependencies_block(
    deps_el: Any,
    provenance_prefix: str,
    managed: bool,
    props: dict[str, str],
    managed_versions: dict[str, str],
) -> tuple[list[DeclaredDependency], list[DeclaredDependency]]:
    normal: list[DeclaredDependency] = []
    boms: list[DeclaredDependency] = []
    if deps_el is None:
        return normal, boms

    for idx, dep_el in enumerate(find_children(deps_el, "dependency"), start=1):
        raw_g = child_text(dep_el, "groupId") or ""
        raw_a = child_text(dep_el, "artifactId") or ""
        raw_v = child_text(dep_el, "version")
        raw_scope = child_text(dep_el, "scope") or "compile"
        raw_type = child_text(dep_el, "type") or "jar"
        raw_cls = child_text(dep_el, "classifier")
        optional = (child_text(dep_el, "optional") or "false").lower() == "true"

        g, g_unres = _resolve_placeholders(raw_g, props)
        a, a_unres = _resolve_placeholders(raw_a, props)
        v_resolved, v_unres = _resolve_placeholders(raw_v, props)
        scope_resolved, s_unres = _resolve_placeholders(raw_scope, props)

        exclusions: list[str] = []
        for exs_el in find_children(dep_el, "exclusions"):
            for ex_el in find_children(exs_el, "exclusion"):
                eg = child_text(ex_el, "groupId") or "*"
                ea = child_text(ex_el, "artifactId") or "*"
                exclusions.append(f"{eg}:{ea}")

        ga = f"{g or raw_g}:{a or raw_a}"
        effective_v = v_resolved
        version_source = "declared"
        if raw_v is None:
            if not managed and ga in managed_versions:
                effective_v = managed_versions[ga]
                version_source = "managed_local"
            else:
                effective_v = None
                version_source = "unresolved"
        elif v_unres:
            version_source = "unresolved"

        unresolved = tuple(dict.fromkeys([*g_unres, *a_unres, *v_unres, *s_unres]))
        item = DeclaredDependency(
            group_id=g or raw_g,
            artifact_id=a or raw_a,
            declared_version=raw_v,
            effective_known_version=effective_v,
            scope=scope_resolved or raw_scope,
            optional=optional,
            dep_type=raw_type,
            classifier=raw_cls,
            exclusions=tuple(exclusions),
            managed=managed,
            version_source=version_source,
            unresolved_expressions=unresolved,
            provenance=f"{provenance_prefix}#dependency[{idx}]",
        )
        if managed and raw_type == "pom" and (scope_resolved or raw_scope) == "import":
            boms.append(item)
        else:
            normal.append(item)
    return normal, boms


def _parse_plugins_block(
    plugins_el: Any,
    provenance_prefix: str,
    managed: bool,
    props: dict[str, str],
    managed_versions: dict[str, str],
) -> list[DeclaredPlugin]:
    plugins: list[DeclaredPlugin] = []
    if plugins_el is None:
        return plugins

    for idx, p_el in enumerate(find_children(plugins_el, "plugin"), start=1):
        raw_g = child_text(p_el, "groupId") or "org.apache.maven.plugins"
        raw_a = child_text(p_el, "artifactId") or ""
        raw_v = child_text(p_el, "version")
        g, _ = _resolve_placeholders(raw_g, props)
        a, _ = _resolve_placeholders(raw_a, props)
        v, _ = _resolve_placeholders(raw_v, props)

        executions: list[PluginExecution] = []
        for exs_el in find_children(p_el, "executions"):
            for ex_el in find_children(exs_el, "execution"):
                ex_id = child_text(ex_el, "id") or "default"
                phase = child_text(ex_el, "phase")
                goals: list[str] = []
                for goals_el in find_children(ex_el, "goals"):
                    for g_el in find_children(goals_el, "goal"):
                        if g_el.text and g_el.text.strip():
                            goals.append(g_el.text.strip())
                executions.append(
                    PluginExecution(execution_id=ex_id, phase=phase, goals=tuple(goals))
                )

        config_map: dict[str, str] = {}
        for cfg_el in find_children(p_el, "configuration"):
            for child in cfg_el:
                name = strip_xml_namespace(child.tag)
                if child.text and child.text.strip():
                    val, _ = _resolve_placeholders(child.text.strip(), props)
                    config_map[name] = val or child.text.strip()

        p_deps_el = next(iter(find_children(p_el, "dependencies")), None)
        p_deps, _ = _parse_dependencies_block(
            p_deps_el,
            f"{provenance_prefix}#plugin[{idx}]/dependencies",
            managed=False,
            props=props,
            managed_versions=managed_versions,
        )

        plugins.append(
            DeclaredPlugin(
                group_id=g or raw_g,
                artifact_id=a or raw_a,
                version=v,
                managed=managed,
                executions=tuple(executions),
                plugin_dependencies=tuple(p_deps),
                configuration=config_map,
                provenance=f"{provenance_prefix}#plugin[{idx}]",
            )
        )
    return plugins


def parse_pom_files(
    pom_paths: list[Path] | tuple[Path, ...],
    project_root: Path,
    active_profiles: tuple[str, ...] = (),
    redactor: SecretRedactor | None = None,
) -> dict[str, ParsedPom]:
    """Parse POM files and resolve local parent/property/dependencyManagement inheritance safely."""
    resolved_root = project_root.resolve()
    effective_redactor = redactor or SecretRedactor()
    active_set = {p.strip() for p in active_profiles if p.strip()}

    raw_xml_cache: dict[Path, Any] = {}
    parse_errors: dict[Path, str] = {}
    coord_to_path: dict[tuple[str, str, str | None], Path] = {}

    for pom in pom_paths:
        resolved = pom.resolve()
        if resolved in raw_xml_cache or resolved in parse_errors:
            continue
        try:
            root = safe_parse_xml_file(resolved)
            raw_xml_cache[resolved] = root
            parent_el = next(iter(find_children(root, "parent")), None)
            g = child_text(root, "groupId") or (
                child_text(parent_el, "groupId") if parent_el is not None else None
            )
            a = child_text(root, "artifactId")
            v = child_text(root, "version") or (
                child_text(parent_el, "version") if parent_el is not None else None
            )
            if g and a:
                coord_to_path[(g, a, v)] = resolved
                coord_to_path.setdefault((g, a, None), resolved)
        except UnsafeXMLError as exc:
            parse_errors[resolved] = str(exc)

    parsed_cache: dict[Path, ParsedPom] = {}
    resolving_stack: set[Path] = set()

    def _rel(p: Path) -> str:
        try:
            return p.resolve().relative_to(resolved_root).as_posix()
        except ValueError:
            return p.as_posix()

    def _find_local_parent(pom_path: Path, parent_coord: MavenCoordinate) -> Path | None:
        rel = parent_coord.relative_path
        if rel is None:
            rel = "../pom.xml"
        if rel != "":
            candidate = pom_path.parent / rel
            if candidate.is_dir():
                candidate = candidate / "pom.xml"
            if candidate.is_file():
                resolved_cand = candidate.resolve()
                cand_xml = raw_xml_cache.get(resolved_cand)
                if cand_xml is None:
                    try:
                        cand_xml = safe_parse_xml_file(resolved_cand)
                        raw_xml_cache[resolved_cand] = cand_xml
                    except UnsafeXMLError:
                        cand_xml = None
                if cand_xml is not None:
                    cand_a = child_text(cand_xml, "artifactId")
                    if parent_coord.artifact_id is None or cand_a == parent_coord.artifact_id:
                        return resolved_cand
        if parent_coord.group_id and parent_coord.artifact_id:
            return coord_to_path.get(
                (parent_coord.group_id, parent_coord.artifact_id, parent_coord.version)
            ) or coord_to_path.get((parent_coord.group_id, parent_coord.artifact_id, None))
        return None

    def _parse_single(pom_path: Path) -> ParsedPom:
        resolved = pom_path.resolve()
        if resolved in parsed_cache:
            return parsed_cache[resolved]

        rel_str = _rel(resolved)
        if resolved in parse_errors:
            err = parse_errors[resolved]
            res = ParsedPom(
                pom_path=str(resolved),
                relative_path=rel_str,
                group_id=None,
                artifact_id=None,
                version=None,
                packaging="unknown",
                parent=None,
                parent_resolved_locally=False,
                external_parent=False,
                properties={},
                effective_properties={},
                dependencies=(),
                dependency_management=(),
                bom_imports=(),
                plugins=(),
                plugin_management=(),
                repositories=(),
                profiles=(),
                unresolved_items=(),
                errors=(err,),
                evidence=(
                    EvidenceRecord(
                        source=EvidenceSource.DECLARED,
                        provenance=rel_str,
                        status=ObservationStatus.FAILED,
                        limitation=err,
                    ),
                ),
            )
            parsed_cache[resolved] = res
            return res

        root = raw_xml_cache[resolved]
        unresolved_items: list[str] = []
        errors: list[str] = []

        # Parent extraction & local parent inheritance with cycle detection
        parent_el = next(iter(find_children(root, "parent")), None)
        parent_coord: MavenCoordinate | None = None
        parent_parsed: ParsedPom | None = None
        parent_resolved_locally = False
        external_parent = False

        if parent_el is not None:
            rel_el = next(iter(find_children(parent_el, "relativePath")), None)
            if rel_el is None:
                parent_rel_path: str | None = None
            else:
                parent_rel_path = (rel_el.text or "").strip()
            parent_coord = MavenCoordinate(
                group_id=child_text(parent_el, "groupId"),
                artifact_id=child_text(parent_el, "artifactId"),
                version=child_text(parent_el, "version"),
                relative_path=parent_rel_path,
            )
            local_parent_path = _find_local_parent(resolved, parent_coord)
            if local_parent_path is not None:
                if local_parent_path == resolved or local_parent_path in resolving_stack:
                    errors.append(
                        f"Parent POM inheritance cycle detected involving '{rel_str}' and '{_rel(local_parent_path)}'."
                    )
                else:
                    resolving_stack.add(resolved)
                    try:
                        parent_parsed = _parse_single(local_parent_path)
                        parent_resolved_locally = True
                    finally:
                        resolving_stack.discard(resolved)
            else:
                external_parent = True
                unresolved_items.append(
                    f"External parent POM not available locally: {parent_coord.ga}:{parent_coord.version or '?'}"
                )

        # Raw properties
        own_props: dict[str, str] = {}
        for props_el in find_children(root, "properties"):
            for child in props_el:
                k = strip_xml_namespace(child.tag)
                own_props[k] = (child.text or "").strip()

        # Coordinates & inherited properties
        effective_props: dict[str, str] = {}
        if parent_parsed is not None:
            effective_props.update(parent_parsed.effective_properties)
            if parent_parsed.version:
                effective_props["project.parent.version"] = parent_parsed.version
            if parent_parsed.group_id:
                effective_props["project.parent.groupId"] = parent_parsed.group_id
        elif parent_coord is not None:
            if parent_coord.version:
                effective_props["project.parent.version"] = parent_coord.version
            if parent_coord.group_id:
                effective_props["project.parent.groupId"] = parent_coord.group_id

        effective_props.update(own_props)

        raw_group = child_text(root, "groupId") or (
            parent_parsed.group_id if parent_parsed else (parent_coord.group_id if parent_coord else None)
        )
        raw_artifact = child_text(root, "artifactId")
        raw_version = child_text(root, "version") or (
            parent_parsed.version if parent_parsed else (parent_coord.version if parent_coord else None)
        )
        packaging = child_text(root, "packaging") or "jar"

        if raw_group:
            effective_props["project.groupId"] = raw_group
        if raw_artifact:
            effective_props["project.artifactId"] = raw_artifact
        if raw_version:
            effective_props["project.version"] = raw_version
            effective_props["pom.version"] = raw_version

        # Apply active profile properties before resolving dependencies/plugins
        parsed_profiles: list[DeclaredProfile] = []
        active_profile_deps_els: list[tuple[str, Any]] = []
        for profiles_el in find_children(root, "profiles"):
            for prof_el in find_children(profiles_el, "profile"):
                prof_id = child_text(prof_el, "id") or "<unnamed>"
                act_el = next(iter(find_children(prof_el, "activation")), None)
                active_by_default = False
                act_conds: dict[str, str] = {}
                if act_el is not None:
                    for c in act_el:
                        cname = strip_xml_namespace(c.tag)
                        if cname == "activeByDefault":
                            active_by_default = (c.text or "").strip().lower() == "true"
                        elif c.text and c.text.strip():
                            act_conds[cname] = c.text.strip()
                        else:
                            act_conds[cname] = ",".join(
                                f"{strip_xml_namespace(gc.tag)}={(gc.text or '').strip()}"
                                for gc in c
                            )

                p_props: dict[str, str] = {}
                for p_el in find_children(prof_el, "properties"):
                    for c in p_el:
                        p_props[strip_xml_namespace(c.tag)] = (c.text or "").strip()

                p_mods: list[str] = []
                for m_el in find_children(prof_el, "modules"):
                    for mc in find_children(m_el, "module"):
                        if mc.text and mc.text.strip():
                            p_mods.append(mc.text.strip())

                is_active = (prof_id in active_set) or (active_by_default and not active_set)
                if is_active:
                    effective_props.update(p_props)

                p_deps_el = next(iter(find_children(prof_el, "dependencies")), None)
                if is_active and p_deps_el is not None:
                    active_profile_deps_els.append((prof_id, p_deps_el))

                # Parse profile dependencies with merged profile props for inspection
                prof_eval_props = {**effective_props, **p_props}
                prof_deps, _ = _parse_dependencies_block(
                    p_deps_el,
                    f"{rel_str}#profile[{prof_id}]/dependencies",
                    managed=False,
                    props=prof_eval_props,
                    managed_versions={},
                )
                parsed_profiles.append(
                    DeclaredProfile(
                        profile_id=prof_id,
                        active_by_default=active_by_default,
                        activation_conditions=act_conds,
                        properties=p_props,
                        modules=tuple(p_mods),
                        dependencies=tuple(prof_deps),
                    )
                )

        # Resolve property self-references cleanly
        resolved_props: dict[str, str] = {}
        for k, v in effective_props.items():
            rv, _ = _resolve_placeholders(v, effective_props)
            resolved_props[k] = rv if rv is not None else v

        group_id, _ = _resolve_placeholders(raw_group, resolved_props)
        artifact_id, _ = _resolve_placeholders(raw_artifact, resolved_props)
        version, v_unres = _resolve_placeholders(raw_version, resolved_props)
        if v_unres:
            unresolved_items.append(f"Unresolved project version expression: {', '.join(v_unres)}")

        # Collect locally managed versions from parent chain + own dependencyManagement
        managed_versions: dict[str, str] = {}
        if parent_parsed is not None:
            for mdep in parent_parsed.dependency_management:
                if mdep.effective_known_version and not mdep.unresolved_expressions:
                    managed_versions[mdep.ga] = mdep.effective_known_version

        dm_el = next(iter(find_children(root, "dependencyManagement")), None)
        dm_deps_el = next(iter(find_children(dm_el, "dependencies")), None) if dm_el is not None else None
        dm_deps, bom_imports = _parse_dependencies_block(
            dm_deps_el, f"{rel_str}#dependencyManagement", managed=True, props=resolved_props, managed_versions={}
        )
        for mdep in dm_deps:
            if mdep.effective_known_version and not mdep.unresolved_expressions:
                managed_versions[mdep.ga] = mdep.effective_known_version
        for bom in bom_imports:
            unresolved_items.append(
                f"BOM import requires Maven resolution for managed versions: {bom.ga}:{bom.effective_known_version or '?'}"
            )

        # Actual dependencies (root + active profiles)
        deps_el = next(iter(find_children(root, "dependencies")), None)
        actual_deps, _ = _parse_dependencies_block(
            deps_el, f"{rel_str}#dependencies", managed=False, props=resolved_props, managed_versions=managed_versions
        )
        for prof_id, p_deps_el in active_profile_deps_els:
            p_actual, _ = _parse_dependencies_block(
                p_deps_el,
                f"{rel_str}#profile[{prof_id}]/dependencies",
                managed=False,
                props=resolved_props,
                managed_versions=managed_versions,
            )
            actual_deps.extend(p_actual)

        for dep in actual_deps:
            if dep.unresolved_expressions:
                unresolved_items.append(
                    f"Unresolved expression in dependency {dep.ga}: {', '.join(dep.unresolved_expressions)}"
                )
            elif dep.effective_known_version is None:
                unresolved_items.append(
                    f"Omitted/unmanaged version for dependency {dep.ga} (may be supplied by external parent or BOM)"
                )

        # Plugins vs pluginManagement
        build_el = next(iter(find_children(root, "build")), None)
        pm_el = next(iter(find_children(build_el, "pluginManagement")), None) if build_el is not None else None
        pm_plugins_el = next(iter(find_children(pm_el, "plugins")), None) if pm_el is not None else None
        build_plugins_el = next(iter(find_children(build_el, "plugins")), None) if build_el is not None else None

        plugin_mgmt = _parse_plugins_block(
            pm_plugins_el, f"{rel_str}#pluginManagement", managed=True, props=resolved_props, managed_versions=managed_versions
        )
        # Inherit parent pluginManagement entries not overridden locally (preserving original provenance)
        if parent_parsed is not None and parent_parsed.plugin_management:
            local_pm_gas = {p.ga for p in plugin_mgmt}
            inherited_pm = [p for p in parent_parsed.plugin_management if p.ga not in local_pm_gas]
            plugin_mgmt = [*inherited_pm, *plugin_mgmt]

        build_plugins = _parse_plugins_block(
            build_plugins_el, f"{rel_str}#build/plugins", managed=False, props=resolved_props, managed_versions=managed_versions
        )

        # Repositories (redacting embedded URL secrets)
        repos: list[dict[str, str]] = []
        for repos_tag in ("repositories", "pluginRepositories"):
            for repos_el in find_children(root, repos_tag):
                for repo_el in find_children(repos_el, "repository") + find_children(repos_el, "pluginRepository"):
                    repos.append(
                        {
                            "kind": repos_tag,
                            "id": child_text(repo_el, "id") or "",
                            "url": effective_redactor.redact_text(child_text(repo_el, "url") or ""),
                        }
                    )

        res = ParsedPom(
            pom_path=str(resolved),
            relative_path=rel_str,
            group_id=group_id,
            artifact_id=artifact_id,
            version=version,
            packaging=packaging,
            parent=parent_coord,
            parent_resolved_locally=parent_resolved_locally,
            external_parent=external_parent,
            properties=own_props,
            effective_properties=resolved_props,
            dependencies=tuple(actual_deps),
            dependency_management=tuple(dm_deps),
            bom_imports=tuple(bom_imports),
            plugins=tuple(build_plugins),
            plugin_management=tuple(plugin_mgmt),
            repositories=tuple(repos),
            profiles=tuple(parsed_profiles),
            unresolved_items=tuple(dict.fromkeys(unresolved_items)),
            errors=tuple(errors),
            evidence=(
                EvidenceRecord(
                    source=EvidenceSource.DECLARED,
                    provenance=rel_str,
                    status=ObservationStatus.VERIFIED if not errors else ObservationStatus.FAILED,
                ),
            ),
        )
        parsed_cache[resolved] = res
        return res

    result: dict[str, ParsedPom] = {}
    for pom in pom_paths:
        parsed = _parse_single(pom)
        result[parsed.module_id] = parsed
    return result
