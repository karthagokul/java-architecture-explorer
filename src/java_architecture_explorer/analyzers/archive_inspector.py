"""Read-only JAR/WAR/EAR archive inspector with zip-bomb and traversal safety (T17)."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import re
import zipfile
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
    safe_parse_xml_string,
)

DEFAULT_MAX_NESTING_DEPTH = 5
DEFAULT_MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024  # 512 MiB
DEFAULT_MAX_COMPRESSION_RATIO = 100.0
DEFAULT_MAX_ENTRIES = 100000

ARCHIVE_EXTENSIONS = {".jar", ".war", ".ear"}
_MVN_POM_PROPS_RE = re.compile(r"^META-INF/maven/([^/]+)/([^/]+)/pom\.properties$")
_MRJAR_ENTRY_RE = re.compile(r"^META-INF/versions/(\d+)/(.+\.class)$")


@dataclasses.dataclass(frozen=True)
class ClassEntryRecord:
    """Metadata for a single .class file observed inside an archive (without execution)."""

    archive_location: str
    entry_path: str
    fqcn: str
    multi_release_version: int | None  # None for base class, integer N for META-INF/versions/N/
    class_sha256: str
    major_version: int | None
    minor_version: int | None
    java_release_label: str | None


@dataclasses.dataclass(frozen=True)
class ArchiveInventory:
    """Normalized read-only inventory of a single JAR, WAR, or EAR archive."""

    archive_path: str
    display_location: str
    archive_type: str  # "jar" | "war" | "ear"
    sha256: str
    size_bytes: int
    manifest: dict[str, str]
    maven_coordinates: tuple[str, ...]  # strictly from META-INF/maven/.../pom.properties
    coordinate_source: str  # "pom_properties" | "manifest" | "unknown"
    class_entries: tuple[ClassEntryRecord, ...]
    embedded_archives: tuple[ArchiveInventory, ...]
    ear_modules: tuple[str, ...]
    web_inf_classes_count: int
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
    evidence: tuple[EvidenceRecord, ...]

    def all_nested_archives(self) -> tuple[ArchiveInventory, ...]:
        items: list[ArchiveInventory] = [self]
        for child in self.embedded_archives:
            items.extend(child.all_nested_archives())
        return tuple(items)

    def to_dict(self) -> dict[str, Any]:
        return {
            "archive_path": self.archive_path,
            "display_location": self.display_location,
            "archive_type": self.archive_type,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "manifest": dict(self.manifest),
            "maven_coordinates": list(self.maven_coordinates),
            "coordinate_source": self.coordinate_source,
            "class_count": len(self.class_entries),
            "embedded_archives": [e.to_dict() for e in self.embedded_archives],
            "ear_modules": list(self.ear_modules),
            "web_inf_classes_count": self.web_inf_classes_count,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "evidence": [e.to_dict() for e in self.evidence],
        }


JAVA_MAJOR_VERSION_MAP: dict[int, str] = {
    45: "Java 1.1",
    46: "Java 1.2",
    47: "Java 1.3",
    48: "Java 1.4",
    49: "Java 5",
    50: "Java 6",
    51: "Java 7",
    52: "Java 8",
    53: "Java 9",
    54: "Java 10",
    55: "Java 11",
    56: "Java 12",
    57: "Java 13",
    58: "Java 14",
    59: "Java 15",
    60: "Java 16",
    61: "Java 17",
    62: "Java 18",
    63: "Java 19",
    64: "Java 20",
    65: "Java 21",
    66: "Java 22",
    67: "Java 23",
    68: "Java 24",
    69: "Java 25",
}


def parse_class_header(class_bytes: bytes) -> tuple[int | None, int | None, str | None]:
    """Read JVM class file magic (0xCAFEBABE), minor, and major version without executing code."""
    if len(class_bytes) < 8 or class_bytes[:4] != b"\xca\xfe\xba\xbe":
        return None, None, None
    minor = int.from_bytes(class_bytes[4:6], "big")
    major = int.from_bytes(class_bytes[6:8], "big")
    label = JAVA_MAJOR_VERSION_MAP.get(major, f"Java (major {major})")
    return major, minor, label


def _parse_manifest_text(text: str) -> dict[str, str]:
    """Parse JAR MANIFEST.MF handling RFC-style continuation lines."""
    result: dict[str, str] = {}
    unfolded: list[str] = []
    for raw in text.splitlines():
        if raw.startswith(" ") and unfolded:
            unfolded[-1] += raw[1:]
        else:
            unfolded.append(raw)
    for line in unfolded:
        if ":" in line:
            k, v = line.split(":", 1)
            k = k.strip()
            if k:
                result[k] = v.strip()
    return result


def _parse_pom_properties(text: str) -> str | None:
    props: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        props[k.strip()] = v.strip()
    g = props.get("groupId")
    a = props.get("artifactId")
    v = props.get("version")
    if g and a:
        return f"{g}:{a}:{v}" if v else f"{g}:{a}"
    return None


def _parse_ear_application_xml(xml_text: str) -> list[str]:
    modules: list[str] = []
    try:
        root = safe_parse_xml_string(xml_text, "META-INF/application.xml")
    except UnsafeXMLError:
        return modules
    for mod_el in find_children(root, "module"):
        for kind in ("ejb", "java", "connector"):
            val = child_text(mod_el, kind)
            if val:
                modules.append(f"{kind}:{val}")
        for web_el in find_children(mod_el, "web"):
            uri = child_text(web_el, "web-uri")
            ctx = child_text(web_el, "context-root")
            if uri:
                modules.append(f"web:{uri}" + (f" (context={ctx})" if ctx else ""))
    return modules


def _entry_to_fqcn(entry_path: str) -> tuple[str | None, int | None]:
    """Convert an archive .class entry path to (fqcn, multi_release_version)."""
    mr_match = _MRJAR_ENTRY_RE.match(entry_path)
    if mr_match:
        mr_ver = int(mr_match.group(1))
        rel_class = mr_match.group(2)
    else:
        mr_ver = None
        rel_class = entry_path
        if rel_class.startswith("WEB-INF/classes/"):
            rel_class = rel_class[len("WEB-INF/classes/") :]
        elif rel_class.startswith("BOOT-INF/classes/"):
            rel_class = rel_class[len("BOOT-INF/classes/") :]
    if not rel_class.endswith(".class"):
        return None, None
    fqcn = rel_class[:-6].replace("/", ".")
    return fqcn, mr_ver


def _is_unsafe_zip_entry_name(name: str) -> bool:
    norm = name.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return True
    parts = [p for p in norm.split("/") if p]
    return ".." in parts


def _inspect_zip_bytes(
    raw_bytes: bytes,
    *,
    archive_path: str,
    display_location: str,
    archive_type: str,
    depth: int,
    max_depth: int,
    max_uncompressed_bytes: int,
    max_compression_ratio: float,
    max_entries: int,
) -> ArchiveInventory:
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    warnings: list[str] = []
    errors: list[str] = []

    if depth > max_depth:
        warnings.append(f"Skipped nested archive exceeding max depth ({max_depth}): {display_location}")
        return ArchiveInventory(
            archive_path=archive_path,
            display_location=display_location,
            archive_type=archive_type,
            sha256=sha256,
            size_bytes=len(raw_bytes),
            manifest={},
            maven_coordinates=(),
            coordinate_source="unknown",
            class_entries=(),
            embedded_archives=(),
            ear_modules=(),
            web_inf_classes_count=0,
            warnings=tuple(warnings),
            errors=(),
            evidence=(
                EvidenceRecord(
                    source=EvidenceSource.ARCHIVE_OBSERVED,
                    provenance=display_location,
                    status=ObservationStatus.UNKNOWN,
                    limitation=f"Max nesting depth {max_depth} reached.",
                ),
            ),
        )

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes), "r")
    except zipfile.BadZipFile as exc:
        errors.append(f"Corrupted archive '{display_location}': {exc}")
        return ArchiveInventory(
            archive_path=archive_path,
            display_location=display_location,
            archive_type=archive_type,
            sha256=sha256,
            size_bytes=len(raw_bytes),
            manifest={},
            maven_coordinates=(),
            coordinate_source="unknown",
            class_entries=(),
            embedded_archives=(),
            ear_modules=(),
            web_inf_classes_count=0,
            warnings=(),
            errors=tuple(errors),
            evidence=(
                EvidenceRecord(
                    source=EvidenceSource.ARCHIVE_OBSERVED,
                    provenance=display_location,
                    status=ObservationStatus.FAILED,
                    limitation=errors[0],
                ),
            ),
        )

    manifest: dict[str, str] = {}
    maven_coords: list[str] = []
    class_entries: list[ClassEntryRecord] = []
    embedded_archives: list[ArchiveInventory] = []
    ear_modules: list[str] = []
    web_inf_classes_count = 0

    with zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            errors.append(
                f"Archive '{display_location}' rejected: entry count {len(infos)} exceeds limit {max_entries}."
            )
            return ArchiveInventory(
                archive_path=archive_path,
                display_location=display_location,
                archive_type=archive_type,
                sha256=sha256,
                size_bytes=len(raw_bytes),
                manifest={},
                maven_coordinates=(),
                coordinate_source="unknown",
                class_entries=(),
                embedded_archives=(),
                ear_modules=(),
                web_inf_classes_count=0,
                warnings=(),
                errors=tuple(errors),
                evidence=(
                    EvidenceRecord(
                        source=EvidenceSource.ARCHIVE_OBSERVED,
                        provenance=display_location,
                        status=ObservationStatus.FAILED,
                        limitation=errors[0],
                    ),
                ),
            )

        total_uncompressed = 0
        for info in infos:
            if _is_unsafe_zip_entry_name(info.filename):
                errors.append(
                    f"Unsafe archive entry path blocked in '{display_location}': '{info.filename}'"
                )
                continue
            total_uncompressed += max(0, info.file_size)
            if total_uncompressed > max_uncompressed_bytes:
                errors.append(
                    f"Archive '{display_location}' aborted: uncompressed bytes exceed safety cap "
                    f"({max_uncompressed_bytes} bytes)."
                )
                break
            if info.compress_size > 0 and info.file_size > 1024 * 1024:
                ratio = info.file_size / info.compress_size
                if ratio > max_compression_ratio:
                    errors.append(
                        f"Zip-bomb protection triggered on '{display_location}!/{info.filename}': "
                        f"compression ratio {ratio:.1f}:1 exceeds {max_compression_ratio:.0f}:1."
                    )
                    break

            if info.is_dir():
                continue

            entry_name = info.filename
            if entry_name == "META-INF/MANIFEST.MF":
                manifest = _parse_manifest_text(zf.read(info).decode("utf-8", errors="replace"))
            elif _MVN_POM_PROPS_RE.match(entry_name):
                coord = _parse_pom_properties(zf.read(info).decode("utf-8", errors="replace"))
                if coord:
                    maven_coords.append(coord)
            elif entry_name == "META-INF/application.xml":
                ear_modules.extend(
                    _parse_ear_application_xml(zf.read(info).decode("utf-8", errors="replace"))
                )
            elif entry_name.endswith(".class"):
                if entry_name.startswith("WEB-INF/classes/"):
                    web_inf_classes_count += 1
                fqcn, mr_ver = _entry_to_fqcn(entry_name)
                if fqcn:
                    c_bytes = zf.read(info)
                    major, minor, label = parse_class_header(c_bytes)
                    class_entries.append(
                        ClassEntryRecord(
                            archive_location=display_location,
                            entry_path=entry_name,
                            fqcn=fqcn,
                            multi_release_version=mr_ver,
                            class_sha256=hashlib.sha256(c_bytes).hexdigest(),
                            major_version=major,
                            minor_version=minor,
                            java_release_label=label,
                        )
                    )
            elif Path(entry_name).suffix.lower() in ARCHIVE_EXTENSIONS:
                nested_bytes = zf.read(info)
                nested_type = Path(entry_name).suffix.lower().lstrip(".")
                embedded_archives.append(
                    _inspect_zip_bytes(
                        nested_bytes,
                        archive_path=archive_path,
                        display_location=f"{display_location}!/{entry_name}",
                        archive_type=nested_type,
                        depth=depth + 1,
                        max_depth=max_depth,
                        max_uncompressed_bytes=max_uncompressed_bytes,
                        max_compression_ratio=max_compression_ratio,
                        max_entries=max_entries,
                    )
                )

    # Coordinate provenance: NEVER guess from filename alone
    coord_source = "unknown"
    final_coords = list(dict.fromkeys(maven_coords))
    if final_coords:
        coord_source = "pom_properties"
    else:
        bsn = manifest.get("Bundle-SymbolicName") or manifest.get("Automatic-Module-Name")
        bver = manifest.get("Bundle-Version") or manifest.get("Implementation-Version")
        if bsn:
            coord_source = "manifest"
            final_coords.append(f"{bsn.split(';')[0].strip()}:{bver}" if bver else bsn.split(";")[0].strip())

    status = ObservationStatus.FAILED if errors else ObservationStatus.VERIFIED
    return ArchiveInventory(
        archive_path=archive_path,
        display_location=display_location,
        archive_type=archive_type,
        sha256=sha256,
        size_bytes=len(raw_bytes),
        manifest=manifest,
        maven_coordinates=tuple(final_coords),
        coordinate_source=coord_source,
        class_entries=tuple(class_entries),
        embedded_archives=tuple(embedded_archives),
        ear_modules=tuple(ear_modules),
        web_inf_classes_count=web_inf_classes_count,
        warnings=tuple(warnings),
        errors=tuple(errors),
        evidence=(
            EvidenceRecord(
                source=EvidenceSource.ARCHIVE_OBSERVED,
                provenance=display_location,
                status=status,
                limitation=(
                    "Artifact coordinates could not be verified from pom.properties or manifest; filename not guessed."
                    if coord_source == "unknown" and not errors
                    else ("; ".join(errors) if errors else None)
                ),
            ),
        ),
    )


def inspect_archive_file(
    archive_path: str | Path,
    *,
    max_depth: int = DEFAULT_MAX_NESTING_DEPTH,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    max_compression_ratio: float = DEFAULT_MAX_COMPRESSION_RATIO,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> ArchiveInventory:
    """Inspect a JAR, WAR, or EAR file read-only without extracting into the project."""
    path = Path(archive_path).expanduser().resolve()
    if not path.is_file():
        return ArchiveInventory(
            archive_path=str(path),
            display_location=str(path),
            archive_type=path.suffix.lower().lstrip(".") or "unknown",
            sha256="",
            size_bytes=0,
            manifest={},
            maven_coordinates=(),
            coordinate_source="unknown",
            class_entries=(),
            embedded_archives=(),
            ear_modules=(),
            web_inf_classes_count=0,
            warnings=(),
            errors=(f"Artifact file does not exist: '{path}'",),
            evidence=(
                EvidenceRecord(
                    source=EvidenceSource.ARCHIVE_OBSERVED,
                    provenance=str(path),
                    status=ObservationStatus.NOT_RUN,
                    limitation="Archive file not present.",
                ),
            ),
        )
    raw = path.read_bytes()
    return _inspect_zip_bytes(
        raw,
        archive_path=str(path),
        display_location=path.name,
        archive_type=path.suffix.lower().lstrip(".") or "jar",
        depth=0,
        max_depth=max_depth,
        max_uncompressed_bytes=max_uncompressed_bytes,
        max_compression_ratio=max_compression_ratio,
        max_entries=max_entries,
    )


def discover_project_artifacts(project_root: str | Path) -> tuple[Path, ...]:
    """Find existing built JAR/WAR/EAR archives in project target directories (read-only)."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        return ()
    found: list[Path] = []
    for target_dir in sorted(root.rglob("target")):
        if not target_dir.is_dir():
            continue
        for item in sorted(target_dir.iterdir()):
            if item.is_file() and item.suffix.lower() in ARCHIVE_EXTENSIONS:
                found.append(item.resolve())
    return tuple(found)


def compare_packaged_vs_declared(
    inventories: tuple[ArchiveInventory, ...] | list[ArchiveInventory],
    declared_deps_by_ga: dict[str, str],  # ga -> scope
) -> dict[str, Any]:
    """Distinguish actually packaged archive libraries from Maven-declared scopes (e.g. provided/test)."""
    packaged_gas: set[str] = set()
    unknown_coord_archives: list[str] = []
    for top in inventories:
        for arch in top.all_nested_archives():
            if arch.maven_coordinates:
                for coord in arch.maven_coordinates:
                    parts = coord.split(":")
                    if len(parts) >= 2:
                        packaged_gas.add(f"{parts[0]}:{parts[1]}")
            elif arch.display_location != top.display_location:
                unknown_coord_archives.append(arch.display_location)

    packaged_verified = sorted(packaged_gas)
    declared_not_packaged = sorted(
        (
            {"ga": ga, "scope": scope}
            for ga, scope in declared_deps_by_ga.items()
            if ga not in packaged_gas
        ),
        key=lambda item: item["ga"],
    )
    return {
        "packaged_verified_coordinates": packaged_verified,
        "declared_not_packaged": declared_not_packaged,
        "packaged_without_verified_coordinates": sorted(unknown_coord_archives),
    }
