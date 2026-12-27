"""Secret redaction utilities for logs, diagnostics, snapshots, and exports (T07)."""

from __future__ import annotations

import re
from typing import Any, Iterable

REDACTED_TOKEN = "***REDACTED***"

_URL_CREDS_RE = re.compile(
    r"((?:https?|ftp|jdbc:[a-z0-9+.-]+)://)([^:@/\s]+):([^@/\s]+)@", re.IGNORECASE
)
_BEARER_RE = re.compile(r"(Authorization\s*:\s*(?:Bearer|Basic)\s+)([^\s\"']+)", re.IGNORECASE)
_XML_SECRET_TAG_RE = re.compile(
    r"(<(?:password|passphrase|privateKey|secret|token|apiKey|accessKey|clientSecret)\b[^>]*>)"
    r"([^<]*)"
    r"(</(?:password|passphrase|privateKey|secret|token|apiKey|accessKey|clientSecret)>)",
    re.IGNORECASE,
)
_KV_SECRET_RE = re.compile(
    r"(\b(?:password|passwd|pwd|passphrase|secret|client_secret|api[_-]?key|access[_-]?token|auth[_-]?token|bearer[_-]?token|private[_-]?key)\b\s*[:=]\s*)"
    r"(\"[^\"]*\"|'[^']*'|[^\s,;&]+)",
    re.IGNORECASE,
)


class SecretRedactor:
    """Redacts credentials, tokens, secret XML elements, and configured literal secrets."""

    def __init__(self, extra_secrets: Iterable[str] = ()) -> None:
        self._extra_secrets: tuple[str, ...] = tuple(
            sorted({s for s in extra_secrets if s and len(s) >= 4}, key=len, reverse=True)
        )

    def redact_text(self, text: str) -> str:
        """Redact known credential patterns and configured secret literals from text."""
        if not text:
            return text
        result = _URL_CREDS_RE.sub(rf"\1{REDACTED_TOKEN}@", text)
        result = _BEARER_RE.sub(rf"\1{REDACTED_TOKEN}", result)
        result = _XML_SECRET_TAG_RE.sub(rf"\1{REDACTED_TOKEN}\3", result)
        result = _KV_SECRET_RE.sub(rf"\1{REDACTED_TOKEN}", result)
        for literal in self._extra_secrets:
            if literal in result:
                result = result.replace(literal, REDACTED_TOKEN)
        return result

    def redact_data(self, value: Any) -> Any:
        """Recursively redact strings inside dicts, lists, and tuples."""
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            redacted_dict: dict[Any, Any] = {}
            for k, v in value.items():
                key_lower = str(k).lower()
                if any(
                    marker in key_lower
                    for marker in ("password", "secret", "token", "passphrase", "apikey", "api_key")
                ) and isinstance(v, str) and v:
                    redacted_dict[k] = REDACTED_TOKEN
                else:
                    redacted_dict[k] = self.redact_data(v)
            return redacted_dict
        if isinstance(value, list):
            return [self.redact_data(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact_data(item) for item in value)
        return value
