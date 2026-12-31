"""Safe XML parsing using Python's standard library with DTD, XXE, and entity expansion disabled."""

from __future__ import annotations

from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET
from xml.parsers import expat

DEFAULT_MAX_XML_BYTES = 25 * 1024 * 1024  # 25 MiB safety cap


class UnsafeXMLError(RuntimeError):
    """Raised when an XML document contains unsafe DTD/XXE/entity constructs, exceeds limits, or is malformed."""


def _validate_xml_bytes_safe(raw: bytes, source_label: str) -> None:
    """Run an Expat safety pass forbidding DTD, entity declarations, notations, and external entities."""
    parser = expat.ParserCreate()
    try:
        parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    except AttributeError:  # pragma: no cover
        pass

    def _forbid_dtd(
        doctype_name: str, system_id: str | None, public_id: str | None, has_internal_subset: bool
    ) -> None:
        raise UnsafeXMLError(
            f"Blocked unsafe XML DTD declaration ('{doctype_name}') in '{source_label}'."
        )

    def _forbid_entity(*_args: Any) -> None:
        raise UnsafeXMLError(f"Blocked unsafe XML entity declaration in '{source_label}'.")

    def _forbid_unparsed(*_args: Any) -> None:
        raise UnsafeXMLError(f"Blocked unsafe unparsed XML entity in '{source_label}'.")

    def _forbid_external(*_args: Any) -> int:
        raise UnsafeXMLError(f"Blocked external XML entity reference in '{source_label}'.")

    def _forbid_notation(*_args: Any) -> None:
        raise UnsafeXMLError(f"Blocked unsafe XML notation declaration in '{source_label}'.")

    parser.StartDoctypeDeclHandler = _forbid_dtd
    parser.EntityDeclHandler = _forbid_entity
    parser.UnparsedEntityDeclHandler = _forbid_unparsed
    parser.ExternalEntityRefHandler = _forbid_external
    parser.NotationDeclHandler = _forbid_notation

    try:
        parser.Parse(raw, True)
    except UnsafeXMLError:
        raise
    except expat.ExpatError as exc:
        raise UnsafeXMLError(f"Malformed XML in '{source_label}': {exc}") from exc


def safe_parse_xml_string(
    xml_text: str,
    source_label: str = "<memory>",
    *,
    max_bytes: int = DEFAULT_MAX_XML_BYTES,
) -> ET.Element:
    """Parse XML text safely with DTD, entity expansion, and external entities strictly forbidden."""
    raw = xml_text.encode("utf-8")
    if len(raw) > max_bytes:
        raise UnsafeXMLError(
            f"XML document '{source_label}' exceeds size safety limit ({len(raw)} > {max_bytes} bytes)."
        )
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    _validate_xml_bytes_safe(raw, source_label)
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise UnsafeXMLError(f"Malformed XML in '{source_label}': {exc}") from exc


def safe_parse_xml_file(
    file_path: Path,
    max_bytes: int = DEFAULT_MAX_XML_BYTES,
) -> ET.Element:
    """Read and safely parse an XML file with size bounds and XXE/DTD protection."""
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise UnsafeXMLError(f"Cannot access XML file '{file_path}': {exc}") from exc
    if size > max_bytes:
        raise UnsafeXMLError(
            f"XML file '{file_path}' exceeds size safety limit ({size} > {max_bytes} bytes)."
        )
    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        raise UnsafeXMLError(f"Failed to read XML file '{file_path}': {exc}") from exc

    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    _validate_xml_bytes_safe(raw, str(file_path))
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise UnsafeXMLError(f"Malformed XML in '{file_path}': {exc}") from exc


def strip_xml_namespace(tag: str) -> str:
    """Remove `{namespace}` prefix from an ElementTree tag name."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def child_text(element: Any, local_name: str) -> str | None:
    """Return stripped text of the first direct child matching local_name (ignoring namespace)."""
    for child in element:
        if strip_xml_namespace(child.tag) == local_name:
            if child.text is not None:
                val = child.text.strip()
                return val if val else None
            return None
    return None


def find_children(element: Any, local_name: str) -> list[Any]:
    """Return all direct children matching local_name (ignoring XML namespace)."""
    return [child for child in element if strip_xml_namespace(child.tag) == local_name]
