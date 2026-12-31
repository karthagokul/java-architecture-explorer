"""SQLite persistent analysis snapshot store with atomic commits and schema migrations (T27)."""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import hashlib
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Iterator

from java_architecture_explorer import __version__
from java_architecture_explorer.core.evidence import RunState
from java_architecture_explorer.core.redaction import SecretRedactor
from java_architecture_explorer.setup.paths import AppStoragePaths, resolve_app_storage_paths

CURRENT_SCHEMA_VERSION = 2


@dataclasses.dataclass(frozen=True)
class AnalysisSnapshot:
    """Self-contained analysis snapshot persisted in SQLite outside the analyzed project."""

    snapshot_id: str
    created_utc: str
    project_name: str
    source_fingerprint: str
    profile_name: str
    run_state: RunState
    tool_versions: dict[str, str]
    maven_settings_identity: str | None
    coverage: dict[str, str]  # analyzer_key -> ObservationStatus value
    normalized_results: dict[str, Any]
    result_fingerprint: str
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "created_utc": self.created_utc,
            "project_name": self.project_name,
            "source_fingerprint": self.source_fingerprint,
            "profile_name": self.profile_name,
            "run_state": self.run_state.value,
            "tool_versions": dict(self.tool_versions),
            "maven_settings_identity": self.maven_settings_identity,
            "coverage": dict(self.coverage),
            "normalized_results": dict(self.normalized_results),
            "result_fingerprint": self.result_fingerprint,
            "notes": self.notes,
        }


def compute_normalized_result_fingerprint(normalized_results: dict[str, Any]) -> str:
    """Deterministic SHA-256 over normalized analysis data, excluding timestamps/run IDs."""
    canonical = json.dumps(normalized_results, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_snapshot(
    *,
    project_name: str,
    source_fingerprint: str,
    profile_name: str,
    run_state: RunState,
    tool_versions: dict[str, str],
    coverage: dict[str, str],
    normalized_results: dict[str, Any],
    maven_settings_identity: str | None = None,
    notes: str = "",
    redactor: SecretRedactor | None = None,
    snapshot_id: str | None = None,
) -> AnalysisSnapshot:
    """Create a redacted, deterministically fingerprinted AnalysisSnapshot."""
    eff_redactor = redactor or SecretRedactor()
    clean_results = eff_redactor.redact_data(normalized_results)
    clean_tools = eff_redactor.redact_data({"app_version": __version__, **tool_versions})
    clean_settings = (
        eff_redactor.redact_text(maven_settings_identity)
        if maven_settings_identity
        else None
    )
    fingerprint = compute_normalized_result_fingerprint(clean_results)
    return AnalysisSnapshot(
        snapshot_id=snapshot_id or f"snap-{uuid.uuid4().hex[:12]}",
        created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        project_name=project_name,
        source_fingerprint=source_fingerprint,
        profile_name=profile_name,
        run_state=run_state,
        tool_versions=clean_tools,
        maven_settings_identity=clean_settings,
        coverage=dict(coverage),
        normalized_results=clean_results,
        result_fingerprint=fingerprint,
        notes=eff_redactor.redact_text(notes),
    )


class SnapshotStore:
    """Atomic SQLite store for analysis snapshots with versioned schema migrations."""

    def __init__(
        self,
        db_path: Path | None = None,
        storage_paths: AppStoragePaths | None = None,
    ) -> None:
        if db_path is not None:
            self.db_path = db_path.expanduser().resolve()
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            paths = storage_paths or resolve_app_storage_paths()
            paths.ensure_directories()
            self.db_path = paths.snapshots_dir / "snapshots.sqlite3"
        self._init_and_migrate()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn
        finally:
            conn.close()

    def get_schema_version(self) -> int:
        with self._connect() as conn:
            row = conn.execute("PRAGMA user_version;").fetchone()
            return int(row[0]) if row else 0

    def _init_and_migrate(self) -> None:
        with self._connect() as conn:
            version = int(conn.execute("PRAGMA user_version;").fetchone()[0])
            if version == 0:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS snapshots (
                        snapshot_id TEXT PRIMARY KEY,
                        created_utc TEXT NOT NULL,
                        project_name TEXT NOT NULL,
                        source_fingerprint TEXT NOT NULL,
                        profile_name TEXT NOT NULL,
                        run_state TEXT NOT NULL,
                        tool_versions_json TEXT NOT NULL,
                        maven_settings_identity TEXT,
                        coverage_json TEXT NOT NULL,
                        results_json TEXT NOT NULL,
                        result_fingerprint TEXT NOT NULL,
                        notes TEXT NOT NULL DEFAULT ''
                    );
                    CREATE INDEX IF NOT EXISTS idx_snapshots_created ON snapshots(created_utc DESC);
                    CREATE INDEX IF NOT EXISTS idx_snapshots_fingerprint ON snapshots(result_fingerprint);
                    PRAGMA user_version = 2;
                    """
                )
            elif version == 1:
                # Upgrade from v1 schema (lacking result_fingerprint and notes columns) -> v2
                cols = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(snapshots);").fetchall()
                }
                if "result_fingerprint" not in cols:
                    conn.execute(
                        "ALTER TABLE snapshots ADD COLUMN result_fingerprint TEXT NOT NULL DEFAULT '';"
                    )
                if "notes" not in cols:
                    conn.execute(
                        "ALTER TABLE snapshots ADD COLUMN notes TEXT NOT NULL DEFAULT '';"
                    )
                # Backfill deterministic fingerprints for upgraded v1 rows
                for row in conn.execute(
                    "SELECT snapshot_id, results_json FROM snapshots WHERE result_fingerprint = '';"
                ).fetchall():
                    parsed = json.loads(row["results_json"])
                    fp = compute_normalized_result_fingerprint(parsed)
                    conn.execute(
                        "UPDATE snapshots SET result_fingerprint = ? WHERE snapshot_id = ?;",
                        (fp, row["snapshot_id"]),
                    )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_snapshots_fingerprint ON snapshots(result_fingerprint);"
                )
                conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION};")
            elif version > CURRENT_SCHEMA_VERSION:
                raise RuntimeError(
                    f"Snapshot DB schema version {version} is newer than supported {CURRENT_SCHEMA_VERSION}."
                )

    def save_snapshot(self, snapshot: AnalysisSnapshot) -> str:
        """Atomically persist a snapshot; rolls back cleanly on any write error."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO snapshots (
                    snapshot_id, created_utc, project_name, source_fingerprint,
                    profile_name, run_state, tool_versions_json, maven_settings_identity,
                    coverage_json, results_json, result_fingerprint, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.snapshot_id,
                    snapshot.created_utc,
                    snapshot.project_name,
                    snapshot.source_fingerprint,
                    snapshot.profile_name,
                    snapshot.run_state.value,
                    json.dumps(snapshot.tool_versions, sort_keys=True),
                    snapshot.maven_settings_identity,
                    json.dumps(snapshot.coverage, sort_keys=True),
                    json.dumps(snapshot.normalized_results, sort_keys=True),
                    snapshot.result_fingerprint,
                    snapshot.notes,
                ),
            )
        return snapshot.snapshot_id

    def load_snapshot(self, snapshot_id: str) -> AnalysisSnapshot | None:
        """Reopen a saved snapshot without needing access to the original Java project."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM snapshots WHERE snapshot_id = ?;", (snapshot_id,)
            ).fetchone()
        if row is None:
            return None
        return AnalysisSnapshot(
            snapshot_id=row["snapshot_id"],
            created_utc=row["created_utc"],
            project_name=row["project_name"],
            source_fingerprint=row["source_fingerprint"],
            profile_name=row["profile_name"],
            run_state=RunState(row["run_state"]),
            tool_versions=json.loads(row["tool_versions_json"]),
            maven_settings_identity=row["maven_settings_identity"],
            coverage=json.loads(row["coverage_json"]),
            normalized_results=json.loads(row["results_json"]),
            result_fingerprint=row["result_fingerprint"],
            notes=row["notes"],
        )

    def list_snapshots(self) -> tuple[dict[str, Any], ...]:
        """List saved snapshot metadata sorted newest-first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT snapshot_id, created_utc, project_name, profile_name,
                       run_state, source_fingerprint, result_fingerprint, notes
                FROM snapshots
                ORDER BY created_utc DESC;
                """
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def delete_snapshot(self, snapshot_id: str) -> bool:
        """Delete a local snapshot by ID and return True if a row was removed."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM snapshots WHERE snapshot_id = ?;", (snapshot_id,))
            return cur.rowcount > 0
