"""Read-only recursive Maven project and module structure discovery (T08)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    ObservationStatus,
)
from java_architecture_explorer.core.xml_safe import (
    UnsafeXMLError,
    child_text,
    find_children,
    safe_parse_xml_file,
)


@dataclasses.dataclass(frozen=True)
class DiscoveredModule:
    """Normalized inventory record for a discovered Maven POM/module."""

    module_id: str
    relative_path: str
    pom_path: str
    group_id: str | None
    artifact_id: str | None
    version: str | None
    packaging: str
    parent_module_id: str | None
    is_reactor_module: bool
    conditional_profiles: tuple[str, ...] = ()
    child_modules: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    evidence: tuple[EvidenceRecord, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "module_id": self.module_id,
            "relative_path": self.relative_path,
            "pom_path": self.pom_path,
            "group_id": self.group_id,
            "artifact_id": self.artifact_id,
            "version": self.version,
            "packaging": self.packaging,
            "parent_module_id": self.parent_module_id,
            "is_reactor_module": self.is_reactor_module,
            "conditional_profiles": list(self.conditional_profiles),
            "child_modules": list(self.child_modules),
            "errors": list(self.errors),
            "evidence": [e.to_dict() for e in self.evidence],
        }


@dataclasses.dataclass(frozen=True)
class ModuleEdge:
    """Declared parent-to-child module relationship."""

    parent_module_id: str
    child_module_id: str
    declared_path: str
    profile_id: str | None = None  # None means unconditional reactor module

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class ProjectStructure:
    """Complete read-only discovery result for a Maven project root."""

    project_root: str
    root_pom_path: str | None
    reactor_modules: tuple[DiscoveredModule, ...]
    conditional_modules: tuple[DiscoveredModule, ...]
    unrelated_poms: tuple[DiscoveredModule, ...]
    module_edges: tuple[ModuleEdge, ...]
    diagnostics: tuple[str, ...]

    def all_modules(self) -> tuple[DiscoveredModule, ...]:
        return self.reactor_modules + self.conditional_modules + self.unrelated_poms

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_root": self.project_root,
            "root_pom_path": self.root_pom_path,
            "reactor_modules": [m.to_dict() for m in self.reactor_modules],
            "conditional_modules": [m.to_dict() for m in self.conditional_modules],
            "unrelated_poms": [m.to_dict() for m in self.unrelated_poms],
            "module_edges": [e.to_dict() for e in self.module_edges],
            "diagnostics": list(self.diagnostics),
        }


def _relative_posix(root: Path, target: Path) -> str:
    try:
        rel = target.resolve().relative_to(root.resolve()).as_posix()
        return rel if rel else "."
    except ValueError:
        return target.as_posix()


def _extract_basic_pom_info(
    pom_path: Path,
) -> tuple[
    str | None,
    str | None,
    str | None,
    str,
    list[str],
    dict[str, list[str]],
    str | None,
]:
    """Safely extract coordinates, default modules, and profile-scoped modules from a POM."""
    try:
        root = safe_parse_xml_file(pom_path)
    except UnsafeXMLError as exc:
        return None, None, None, "unknown", [], {}, str(exc)

    parent_el = next(iter(find_children(root, "parent")), None)
    parent_group = child_text(parent_el, "groupId") if parent_el is not None else None
    parent_version = child_text(parent_el, "version") if parent_el is not None else None

    group_id = child_text(root, "groupId") or parent_group
    artifact_id = child_text(root, "artifactId")
    version = child_text(root, "version") or parent_version
    packaging = child_text(root, "packaging") or "jar"

    default_modules: list[str] = []
    for modules_el in find_children(root, "modules"):
        for mod_el in find_children(modules_el, "module"):
            if mod_el.text and mod_el.text.strip():
                default_modules.append(mod_el.text.strip())

    profile_modules: dict[str, list[str]] = {}
    for profiles_el in find_children(root, "profiles"):
        for prof_el in find_children(profiles_el, "profile"):
            prof_id = child_text(prof_el, "id") or "<unnamed-profile>"
            p_mods: list[str] = []
            for modules_el in find_children(prof_el, "modules"):
                for mod_el in find_children(modules_el, "module"):
                    if mod_el.text and mod_el.text.strip():
                        p_mods.append(mod_el.text.strip())
            if p_mods:
                profile_modules[prof_id] = p_mods

    return group_id, artifact_id, version, packaging, default_modules, profile_modules, None


def _make_module_id(rel_dir: str, group_id: str | None, artifact_id: str | None) -> str:
    if group_id and artifact_id:
        return f"{group_id}:{artifact_id}"
    if artifact_id:
        return artifact_id
    return rel_dir or "."


def discover_maven_project(
    project_root: str | Path,
    active_profiles: tuple[str, ...] = (),
) -> ProjectStructure:
    """Recursively discover reactor modules, conditional profile modules, and unrelated POMs."""
    root_dir = Path(project_root).expanduser().resolve()
    diagnostics: list[str] = []
    active_set = {p.strip() for p in active_profiles if p.strip()}

    if not root_dir.is_dir():
        return ProjectStructure(
            project_root=str(root_dir),
            root_pom_path=None,
            reactor_modules=(),
            conditional_modules=(),
            unrelated_poms=(),
            module_edges=(),
            diagnostics=(f"Project root directory does not exist: '{root_dir}'",),
        )

    root_pom = root_dir / "pom.xml"
    reactor_modules: list[DiscoveredModule] = []
    conditional_modules: list[DiscoveredModule] = []
    unrelated_poms: list[DiscoveredModule] = []
    edges: list[ModuleEdge] = []

    visited_poms: dict[Path, str] = {}  # resolved pom -> module_id
    active_stack: set[Path] = set()

    def _visit(
        pom_file: Path,
        parent_id: str | None,
        is_reactor: bool,
        via_profile: str | None,
    ) -> str | None:
        try:
            resolved_pom = pom_file.resolve()
        except OSError as exc:
            diagnostics.append(f"Cannot resolve POM path '{pom_file}': {exc}")
            return None

        if not resolved_pom.is_file():
            diagnostics.append(f"Declared module POM not found: '{pom_file}'")
            return None

        if resolved_pom in active_stack:
            diagnostics.append(
                f"Cyclic module reference detected at '{_relative_posix(root_dir, resolved_pom)}'; cycle broken."
            )
            return visited_poms.get(resolved_pom)

        if resolved_pom in visited_poms:
            diagnostics.append(
                f"Duplicate module path reference to '{_relative_posix(root_dir, resolved_pom)}' ignored."
            )
            return visited_poms[resolved_pom]

        active_stack.add(resolved_pom)
        try:
            group_id, artifact_id, version, packaging, default_mods, prof_mods, err = (
                _extract_basic_pom_info(resolved_pom)
            )
            rel_dir = _relative_posix(root_dir, resolved_pom.parent)
            mod_id = _make_module_id(rel_dir, group_id, artifact_id)
            visited_poms[resolved_pom] = mod_id

            mod_errors: list[str] = []
            if err:
                mod_errors.append(err)
                diagnostics.append(f"Invalid POM at '{_relative_posix(root_dir, resolved_pom)}': {err}")

            child_ids: list[str] = []

            # Default reactor child modules
            for raw_child in default_mods:
                child_target = (resolved_pom.parent / raw_child)
                child_pom = child_target if child_target.name == "pom.xml" else (child_target / "pom.xml")
                if child_target.is_symlink() or child_pom.is_symlink():
                    diagnostics.append(
                        f"Symlink encountered at module '{raw_child}' from '{rel_dir}'; checking cycle safety."
                    )
                child_id = _visit(child_pom, mod_id, is_reactor=is_reactor, via_profile=via_profile)
                if child_id:
                    child_ids.append(child_id)
                    edges.append(
                        ModuleEdge(
                            parent_module_id=mod_id,
                            child_module_id=child_id,
                            declared_path=raw_child,
                            profile_id=via_profile,
                        )
                    )

            # Profile-specific modules (active -> reactor; inactive -> conditional)
            for prof_id, p_mods in prof_mods.items():
                is_prof_active = prof_id in active_set
                for raw_child in p_mods:
                    child_target = resolved_pom.parent / raw_child
                    child_pom = child_target if child_target.name == "pom.xml" else (child_target / "pom.xml")
                    child_id = _visit(
                        child_pom,
                        mod_id,
                        is_reactor=(is_reactor and is_prof_active),
                        via_profile=(None if is_prof_active else prof_id),
                    )
                    if child_id:
                        child_ids.append(child_id)
                        edges.append(
                            ModuleEdge(
                                parent_module_id=mod_id,
                                child_module_id=child_id,
                                declared_path=raw_child,
                                profile_id=prof_id,
                            )
                        )

            rec = DiscoveredModule(
                module_id=mod_id,
                relative_path=rel_dir,
                pom_path=str(resolved_pom),
                group_id=group_id,
                artifact_id=artifact_id,
                version=version,
                packaging=packaging,
                parent_module_id=parent_id,
                is_reactor_module=is_reactor,
                conditional_profiles=((via_profile,) if via_profile else ()),
                child_modules=tuple(dict.fromkeys(child_ids)),
                errors=tuple(mod_errors),
                evidence=(
                    EvidenceRecord(
                        source=EvidenceSource.DECLARED,
                        provenance=_relative_posix(root_dir, resolved_pom),
                        status=ObservationStatus.FAILED if mod_errors else ObservationStatus.VERIFIED,
                    ),
                ),
            )
            if is_reactor:
                reactor_modules.append(rec)
            elif via_profile is not None:
                conditional_modules.append(rec)
            else:
                unrelated_poms.append(rec)
            return mod_id
        finally:
            active_stack.discard(resolved_pom)

    if root_pom.is_file():
        _visit(root_pom, parent_id=None, is_reactor=True, via_profile=None)
    else:
        diagnostics.append(f"No root pom.xml found at '{root_dir}'. Scanning for nested POM files.")

    # Scan for unrelated POMs not part of the root reactor or profiles (skipping target/.git/.venv)
    ignored_dirs = {".git", ".venv", "target", "node_modules", ".idea"}
    for candidate in sorted(root_dir.rglob("pom.xml")):
        if any(part in ignored_dirs for part in candidate.relative_to(root_dir).parts):
            continue
        if candidate.is_symlink():
            diagnostics.append(f"Skipped symlinked POM outside reactor: '{candidate}'")
            continue
        resolved = candidate.resolve()
        if resolved not in visited_poms:
            _visit(resolved, parent_id=None, is_reactor=False, via_profile=None)

    return ProjectStructure(
        project_root=str(root_dir),
        root_pom_path=str(root_pom.resolve()) if root_pom.is_file() else None,
        reactor_modules=tuple(reactor_modules),
        conditional_modules=tuple(conditional_modules),
        unrelated_poms=tuple(unrelated_poms),
        module_edges=tuple(edges),
        diagnostics=tuple(diagnostics),
    )
