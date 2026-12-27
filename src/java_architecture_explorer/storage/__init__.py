"""SQLite snapshot store, schema migrations, and two-snapshot comparison (T27-T28)."""

from java_architecture_explorer.storage.snapshot_comparator import (
    SnapshotComparison,
    compare_snapshots,
)
from java_architecture_explorer.storage.snapshot_store import (
    AnalysisSnapshot,
    CURRENT_SCHEMA_VERSION,
    SnapshotStore,
    compute_normalized_result_fingerprint,
    create_snapshot,
)

__all__ = [
    "AnalysisSnapshot",
    "CURRENT_SCHEMA_VERSION",
    "SnapshotComparison",
    "SnapshotStore",
    "compare_snapshots",
    "compute_normalized_result_fingerprint",
    "create_snapshot",
]
