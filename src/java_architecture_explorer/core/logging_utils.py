"""Per-user redacted local analysis run logger outside analyzed repositories (T07)."""

from __future__ import annotations

import datetime
import json
import uuid
from pathlib import Path
from typing import Any

from java_architecture_explorer.core.evidence import RunState
from java_architecture_explorer.core.redaction import SecretRedactor
from java_architecture_explorer.setup.paths import AppStoragePaths, resolve_app_storage_paths


class AnalysisRunLogger:
    """Writes redacted JSONL run events into the tool-owned per-user logs directory."""

    def __init__(
        self,
        storage_paths: AppStoragePaths | None = None,
        redactor: SecretRedactor | None = None,
        run_id: str | None = None,
    ) -> None:
        self.paths = storage_paths or resolve_app_storage_paths()
        self.paths.ensure_directories()
        self.redactor = redactor or SecretRedactor()
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.run_id = run_id or f"run-{stamp}-{uuid.uuid4().hex[:8]}"
        self.log_file: Path = self.paths.logs_dir / f"{self.run_id}.jsonl"
        self.state: RunState = RunState.PARTIAL
        self._events: list[dict[str, Any]] = []

    def log_event(self, level: str, message: str, details: dict[str, Any] | None = None) -> None:
        """Append a redacted event entry to the local run log."""
        entry = {
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "run_id": self.run_id,
            "level": level.upper(),
            "message": self.redactor.redact_text(message),
            "details": self.redactor.redact_data(details or {}),
        }
        self._events.append(entry)
        with self.log_file.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def finish(self, state: RunState, summary: str = "") -> Path:
        """Record terminal run state (complete, partial, cancelled, failed)."""
        self.state = state
        self.log_event(
            "INFO" if state in {RunState.COMPLETE, RunState.PARTIAL} else "WARNING",
            summary or f"Run finished with state '{state.value}'.",
            {"run_state": state.value},
        )
        return self.log_file
