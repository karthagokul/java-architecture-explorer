"""Core domain models, evidence contract, execution safety, XML safety, and redaction (T07)."""

from java_architecture_explorer.core.evidence import (
    EvidenceRecord,
    EvidenceSource,
    Observation,
    ObservationStatus,
    RunState,
    compute_directory_sha256_manifest,
    compute_source_fingerprint,
)
from java_architecture_explorer.core.logging_utils import AnalysisRunLogger
from java_architecture_explorer.core.redaction import REDACTED_TOKEN, SecretRedactor
from java_architecture_explorer.core.subprocess_runner import (
    CancellationToken,
    ConsentGate,
    ConsentRequiredError,
    SubprocessResult,
    run_safe_subprocess,
)
from java_architecture_explorer.core.xml_safe import (
    UnsafeXMLError,
    child_text,
    find_children,
    safe_parse_xml_file,
    safe_parse_xml_string,
    strip_xml_namespace,
)

__all__ = [
    "AnalysisRunLogger",
    "CancellationToken",
    "ConsentGate",
    "ConsentRequiredError",
    "EvidenceRecord",
    "EvidenceSource",
    "Observation",
    "ObservationStatus",
    "REDACTED_TOKEN",
    "RunState",
    "SecretRedactor",
    "SubprocessResult",
    "UnsafeXMLError",
    "child_text",
    "compute_directory_sha256_manifest",
    "compute_source_fingerprint",
    "find_children",
    "run_safe_subprocess",
    "safe_parse_xml_file",
    "safe_parse_xml_string",
    "strip_xml_namespace",
]
