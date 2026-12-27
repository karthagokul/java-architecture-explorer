"""Safe XML parsing wrapper disabling DTD, XXE, and entity expansion attacks (T07)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
import xml.etree.ElementTree as StdET

from defusedxml import DefusedXmlException
import defusedxml.ElementTree as DefusedET


class UnsafeXMLError(RuntimeError):
    """Raised when an XML document contains unsafe DTD/XXE/entity constructs or invalid syntax."""


def safe_parse_xml_string(xml_text: str, source_label: str = "<memory>") -> StdET.Element:
    """Parse XML text safely with DTD, entity expansion, and external entities forbidden."""
    try:
        return DefusedET.fromstring(
            xml_text,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except DefusedXmlException as exc:
        raise UnsafeXMLError(
            f"Blocked unsafe XML construct in '{source_label}': {type(exc).__name__}: {exc}"
        ) from exc
    except StdET.ParseError as exc:
        raise UnsafeXMLError(f"Malformed XML in '{source_label}': {exc}") from exc


def safe_parse_xml_file(file_path: Path, max_bytes: int = 25 * 1024 * 1024) -> StdET.Element:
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

    # Strip UTF-8 BOM if present
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return DefusedET.fromstring(
            raw,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except DefusedXmlException as exc:
        raise UnsafeXMLError(
            f"Blocked unsafe XML construct in '{file_path}': {type(exc).__name__}: {exc}"
        ) from exc
    except StdET.ParseError as exc:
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
