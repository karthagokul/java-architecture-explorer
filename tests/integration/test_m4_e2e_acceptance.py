"""End-to-end Milestone M4 acceptance tests (T27-T32): SQLite snapshots, comparison, exports, secrets."""

from __future__ import annotations

import csv
import json
import pathlib
import sqlite3

from java_architecture_explorer.analyzers import (
    discover_maven_project,
    parse_pom_files,
)
from java_architecture_explorer.core import (
    REDACTED_TOKEN,
    RunState,
    SecretRedactor,
    compute_directory_sha256_manifest,
    compute_source_fingerprint,
)
from java_architecture_explorer.reporting import (
    REPORT_SCHEMA_VERSION,
    export_csv_dependencies,
    export_html_report,
    export_json_report,
    neutralize_csv_cell,
)
from java_architecture_explorer.setup.environment import evaluate_environment
from java_architecture_explorer.storage import (
    CURRENT_SCHEMA_VERSION,
    SnapshotStore,
    compare_snapshots,
    create_snapshot,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"


def test_t27_sqlite_snapshots_reopen_without_source_deterministic_fingerprint_and_v1_migration(
    tmp_path: pathlib.Path,
) -> None:
    # 1. Test schema migration from a genuine v1 SQLite database -> v2
    db_file = tmp_path / "legacy_v1.sqlite3"
    with sqlite3.connect(str(db_file)) as conn:
        conn.executescript(
            """
            CREATE TABLE snapshots (
                snapshot_id TEXT PRIMARY KEY,
                created_utc TEXT NOT NULL,
                project_name TEXT NOT NULL,
                source_fingerprint TEXT NOT NULL,
                profile_name TEXT NOT NULL,
                run_state TEXT NOT NULL,
                tool_versions_json TEXT NOT NULL,
                maven_settings_identity TEXT,
                coverage_json TEXT NOT NULL,
                results_json TEXT NOT NULL
            );
            INSERT INTO snapshots VALUES (
                'snap-v1-legacy', '2026-01-01T00:00:00+00:00', 'legacy-proj', 'fp-1',
                'Java 8', 'partial', '{"java":"1.8.0_432"}', NULL,
                '{"static_pom":"verified"}', '{"modules":[{"module_id":"g:a"}]}'
            );
            PRAGMA user_version = 1;
            """
        )

    migrated_store = SnapshotStore(db_path=db_file)
    assert migrated_store.get_schema_version() == CURRENT_SCHEMA_VERSION
    upgraded = migrated_store.load_snapshot("snap-v1-legacy")
    assert upgraded is not None
    assert upgraded.project_name == "legacy-proj"
    assert len(upgraded.result_fingerprint) == 64  # Backfilled automatically during migration!

    # 2. Save snapshot from a temporary project, delete the source project, and reopen cleanly
    temp_proj = tmp_path / "ephemeral_proj"
    temp_proj.mkdir()
    (temp_proj / "pom.xml").write_text(
        "<project><groupId>com.example</groupId><artifactId>ephemeral</artifactId><version>1.0</version></project>",
        encoding="utf-8",
    )
    src_fp = compute_source_fingerprint(temp_proj)
    norm_results = {
        "modules": [{"module_id": "com.example:ephemeral", "packaging": "jar", "relative_path": "."}],
        "dependencies": [{"module": "com.example:ephemeral", "ga": "commons-io:commons-io", "version": "2.11.0", "scope": "compile"}],
        "artifacts": [],
        "findings": [],
    }
    snap_a = create_snapshot(
        project_name="ephemeral",
        source_fingerprint=src_fp,
        profile_name="Java 8",
        run_state=RunState.COMPLETE,
        tool_versions={"java": "1.8.0_514", "maven": "3.6.3"},
        coverage={"static_pom": "verified", "artifacts": "not_run"},
        normalized_results=norm_results,
    )
    snap_b = create_snapshot(
        project_name="ephemeral",
        source_fingerprint=src_fp,
        profile_name="Java 8",
        run_state=RunState.COMPLETE,
        tool_versions={"java": "1.8.0_514", "maven": "3.6.3"},
        coverage={"static_pom": "verified", "artifacts": "not_run"},
        normalized_results=norm_results,
    )
    # Deterministic fingerprint identical despite different snapshot_id & timestamp
    assert snap_a.result_fingerprint == snap_b.result_fingerprint
    assert snap_a.snapshot_id != snap_b.snapshot_id

    store = SnapshotStore(db_path=tmp_path / "snapshots.sqlite3")
    store.save_snapshot(snap_a)

    # Delete original project completely -> snapshot still reopens cleanly!
    (temp_proj / "pom.xml").unlink()
    temp_proj.rmdir()
    reopened = store.load_snapshot(snap_a.snapshot_id)
    assert reopened is not None
    assert reopened.result_fingerprint == snap_a.result_fingerprint
    assert len(store.list_snapshots()) == 1

    # Delete local snapshot
    assert store.delete_snapshot(snap_a.snapshot_id) is True
    assert store.load_snapshot(snap_a.snapshot_id) is None


def test_t28_two_snapshot_comparison_handles_coverage_differences_and_identical_runs() -> None:
    base_results = {
        "modules": [{"module_id": "g:core"}, {"module_id": "g:web"}],
        "dependencies": [
            {"module": "g:core", "ga": "commons-io:commons-io", "version": "2.6", "scope": "compile"},
            {"module": "g:web", "ga": "javax.servlet:javax.servlet-api", "version": "3.1.0", "scope": "provided"},
        ],
        "artifacts": [{"display_location": "web.war", "sha256": "aaa111"}],
        "findings": [
            {"observation_id": "bc-warn-1", "coverage_area": "artifacts", "title": "Java 8 bytecode"},
            {"observation_id": "pom-warn-1", "coverage_area": "static_pom", "title": "Unresolved prop"},
        ],
    }

    snap_full_j8 = create_snapshot(
        project_name="demo",
        source_fingerprint="src-v1",
        profile_name="Java 8",
        run_state=RunState.COMPLETE,
        tool_versions={"java": "1.8.0_514", "maven": "3.6.3"},
        coverage={"static_pom": "verified", "artifacts": "verified", "jdk_compat": "verified"},
        normalized_results=base_results,
    )

    # 1. Identical inputs -> zero result changes
    snap_same = create_snapshot(
        project_name="demo",
        source_fingerprint="src-v1",
        profile_name="Java 8",
        run_state=RunState.COMPLETE,
        tool_versions={"java": "1.8.0_514", "maven": "3.6.3"},
        coverage={"static_pom": "verified", "artifacts": "verified", "jdk_compat": "verified"},
        normalized_results=base_results,
    )
    cmp_same = compare_snapshots(snap_full_j8, snap_same)
    assert cmp_same.has_result_changes is False
    assert cmp_same.coverage_differences == ()

    # 2. Complete vs partial snapshot: artifacts NOT RUN in target must NOT produce false removals!
    partial_j21_results = {
        "modules": [{"module_id": "g:core"}, {"module_id": "g:web"}, {"module_id": "g:jakarta-adapter"}],
        "dependencies": [
            {"module": "g:core", "ga": "commons-io:commons-io", "version": "2.11.0", "scope": "compile"},
            {"module": "g:web", "ga": "jakarta.servlet:jakarta.servlet-api", "version": "6.0.0", "scope": "provided"},
        ],
        "artifacts": [],  # Empty only because artifacts were NOT RUN!
        "findings": [
            {"observation_id": "pom-warn-1", "coverage_area": "static_pom", "title": "Unresolved prop"},
        ],
    }
    snap_partial_j21 = create_snapshot(
        project_name="demo",
        source_fingerprint="src-v2",
        profile_name="Java 21",
        run_state=RunState.PARTIAL,
        tool_versions={"java": "21.0.13.1", "maven": "3.6.3"},
        coverage={"static_pom": "verified", "artifacts": "not_run", "jdk_compat": "not_run"},
        normalized_results=partial_j21_results,
    )
    cmp_diff = compare_snapshots(snap_full_j8, snap_partial_j21)
    assert cmp_diff.has_result_changes is True
    assert cmp_diff.modules_added == ("g:jakarta-adapter",)
    assert cmp_diff.libraries_changed[0]["ga"] == "commons-io:commons-io"
    assert cmp_diff.libraries_changed[0]["baseline_version"] == "2.6"
    assert cmp_diff.libraries_changed[0]["target_version"] == "2.11.0"
    # Critical T28 invariant: unanalyzed artifacts/findings in target NEVER become false removals!
    assert cmp_diff.artifacts_removed == ()
    assert cmp_diff.findings_removed == ()
    assert any(cd["area"] == "artifacts" for cd in cmp_diff.coverage_differences)
    assert "profile_name" in cmp_diff.metadata_changes


def test_t29_t30_t31_exports_escape_html_neutralize_csv_redact_secrets_and_verify_assets(
    tmp_path: pathlib.Path,
) -> None:
    before_hashes = compute_directory_sha256_manifest(FIXTURE_ROOT)
    seeded_secret = "SEEDED_TOP_SECRET_TOKEN_999888"
    redactor = SecretRedactor(extra_secrets=[seeded_secret])

    # Malicious labels + formula injection + Unicode + seeded secret + host home path
    home_sample = str(pathlib.Path.home() / "private_key_dir")
    snapshot = create_snapshot(
        project_name='Demo <script>alert("xss")</script> Prüf 目录',
        source_fingerprint="fp-xss",
        profile_name="Java 21",
        run_state=RunState.COMPLETE,
        tool_versions={"java": "21.0.13.1", "maven": "3.6.3"},
        coverage={"static_pom": "verified", "artifacts": "not_run"},
        maven_settings_identity=f"https://admin:mySecretPass@nexus.corp/settings.xml {seeded_secret}",
        normalized_results={
            "modules": [
                {
                    "module_id": "com.example:<img src=x onerror=alert(1)>",
                    "packaging": "war",
                    "relative_path": home_sample,
                }
            ],
            "dependencies": [
                {
                    "module": "com.example:web",
                    "ga": "=CMD|' /C calc'!A0",
                    "version": "+2.11.0",
                    "scope": "@SUM(A1:A2)",
                    "evidence_source": "declared",
                    "status": "verified",
                },
                {
                    "module": "com.example:üñîçødé",
                    "ga": "commons-io:commons-io",
                    "version": "2.11.0",
                    "scope": "compile",
                    "evidence_source": "declared",
                    "status": "verified",
                },
            ],
            "findings": [
                {
                    "observation_id": "f-1",
                    "severity": "warning",
                    "title": f"Secret check {seeded_secret}",
                    "summary": f"Path {home_sample} token={seeded_secret}",
                    "source": "statically_inferred",
                }
            ],
            "limitations": ["Artifacts not built."],
        },
        redactor=redactor,
    )

    html_path = export_html_report(snapshot, tmp_path / "report.html", redactor=redactor)
    json_path = export_json_report(snapshot, tmp_path / "report.json", redactor=redactor)
    csv_path = export_csv_dependencies(snapshot, tmp_path / "deps.csv", redactor=redactor)

    # 1. HTML offline, CSP locked, strictly escaped, zero secrets, host home masked
    html_text = html_path.read_text(encoding="utf-8")
    assert "default-src 'none'" in html_text
    assert "<script>alert" not in html_text
    assert "<img src=x onerror=" not in html_text
    assert "&lt;script&gt;alert" in html_text
    assert seeded_secret not in html_text
    assert "mySecretPass" not in html_text
    assert str(pathlib.Path.home()) not in html_text
    assert "&lt;USER_HOME&gt;" in html_text
    assert "Prüf 目录" in html_text

    # 2. JSON schema version & stable identifiers, zero secrets
    json_text = json_path.read_text(encoding="utf-8")
    json_data = json.loads(json_text)
    assert json_data["report_schema_version"] == REPORT_SCHEMA_VERSION
    assert json_data["snapshot"]["snapshot_id"] == snapshot.snapshot_id
    assert json_data["snapshot"]["result_fingerprint"] == snapshot.result_fingerprint
    assert seeded_secret not in json_text
    assert "mySecretPass" not in json_text
    assert REDACTED_TOKEN in json_text

    # 3. CSV UTF-8-SIG Unicode + spreadsheet formula injection neutralized
    assert neutralize_csv_cell("=1+1", redactor) == "'=1+1"
    assert neutralize_csv_cell("+cmd", redactor) == "'+cmd"
    assert neutralize_csv_cell("-2+3", redactor) == "'-2+3"
    assert neutralize_csv_cell("@SUM(A1)", redactor) == "'@SUM(A1)"

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["module", "coordinate", "version", "scope", "source", "status"]
    assert rows[1][1].startswith("'=CMD")
    assert rows[1][2].startswith("'+2.11.0")
    assert rows[1][3].startswith("'@SUM")
    assert rows[2][0] == "com.example:üñîçødé"

    # 4. T30 setup engine verifies bundled graph assets cleanly
    env_check = evaluate_environment(REPO_ROOT)
    assert env_check.readiness_state != "blocked"

    # 5. End-to-end static scan on fixture leaves fixture untouched
    struct = discover_maven_project(FIXTURE_ROOT)
    parse_pom_files([pathlib.Path(m.pom_path) for m in struct.reactor_modules], FIXTURE_ROOT)
    assert compute_directory_sha256_manifest(FIXTURE_ROOT) == before_hashes
