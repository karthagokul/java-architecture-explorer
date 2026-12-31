"""End-to-end pure-unittest integration tests for the CLI, offline HTML/SVG report, snapshots, and repo hygiene."""

from __future__ import annotations

import csv
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from java_architecture_explorer import __version__
from java_architecture_explorer.cli import EXIT_FAILURE, EXIT_PARTIAL, EXIT_SUCCESS, main as cli_main
from java_architecture_explorer.core import (
    REDACTED_TOKEN,
    RunState,
    SecretRedactor,
    compute_directory_sha256_manifest,
    compute_source_fingerprint,
)
from java_architecture_explorer.pipeline import run_analysis
from java_architecture_explorer.reporting import (
    REPORT_SCHEMA_VERSION,
    export_csv_dependencies,
    export_json_report,
    neutralize_csv_cell,
    render_standalone_html_report,
)
from java_architecture_explorer.storage import (
    CURRENT_SCHEMA_VERSION,
    SnapshotStore,
    compare_snapshots,
    create_snapshot,
)
from tests.unit.test_archives_bytecode_integrations import make_class_bytes, make_jar_bytes

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"


class TestCliAndOfflineHtmlReport(unittest.TestCase):
    def test_cli_analyze_end_to_end_offline_report_and_source_unchanged(self) -> None:
        before_hashes = compute_directory_sha256_manifest(FIXTURE_ROOT)

        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            report_path = tmp / "report.html"
            json_path = tmp / "report.json"
            csv_path = tmp / "deps.csv"

            exit_code = cli_main(
                [
                    "analyze",
                    str(FIXTURE_ROOT),
                    "--profile",
                    "java21",
                    "--output",
                    str(report_path),
                    "--json-output",
                    str(json_path),
                    "--csv-output",
                    str(csv_path),
                    "--config-dir",
                    str(tmp / "cfg"),
                    "--data-dir",
                    str(tmp / "data"),
                    "--no-standard-locations",
                ]
            )
            self.assertEqual(exit_code, EXIT_SUCCESS)
            self.assertTrue(report_path.is_file())
            self.assertTrue(json_path.is_file())
            self.assertTrue(csv_path.is_file())

            html_text = report_path.read_text(encoding="utf-8")

            # Strict offline & CSP guarantees: zero remote URLs / CDNs
            self.assertIn("default-src 'none'", html_text)
            self.assertNotIn("https://", html_text)
            self.assertNotIn("http://", html_text)
            self.assertNotIn("cytoscape", html_text.lower())

            # Inline SVG module diagram present & readable
            self.assertIn("<svg ", html_text)
            self.assertIn("Maven module relationship diagram", html_text)
            self.assertIn("demo-parent", html_text)
            self.assertIn("core-lib", html_text)
            self.assertIn("web-app", html_text)

            # All major report sections, metadata, expandables, and JS-optional fallback
            self.assertIn(f"v{__version__}", html_text)
            self.assertIn("Java 21", html_text)
            self.assertIn("2. Maven Modules", html_text)
            self.assertIn("3. Dependencies Grouped by Scope", html_text)
            self.assertIn("4. Maven Parent, BOM &amp; Compiler Configuration Findings", html_text)
            self.assertIn("5. Existing JAR, WAR &amp; EAR Inventory", html_text)
            self.assertIn("6. Java Class-File Versions", html_text)
            self.assertIn("7. Duplicate Classes Grouped by Library &amp; Severity", html_text)
            self.assertIn("8. Detected Integration Technologies", html_text)
            self.assertIn("9. Optional Application-Server Findings", html_text)
            self.assertIn("10. Optional Java Compatibility &amp; Maven Resolution Results", html_text)
            self.assertIn("11. Evidence Sources, Unknowns, Skipped Checks &amp; Limitations", html_text)
            self.assertIn("<details", html_text)
            self.assertIn("<noscript>", html_text)
            self.assertIn('id="dep-search"', html_text)
            # Non-WebLogic project must NOT fabricate WebLogic findings
            self.assertIn("No application-server deployment descriptors", html_text)

            # Source project files strictly untouched
            self.assertEqual(compute_directory_sha256_manifest(FIXTURE_ROOT), before_hashes)

    def test_cli_missing_java_maven_static_only_and_partial_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            report_path = tmp / "partial.html"

            # Isolate PATH so no Java or Maven is discovered
            env = dict(os.environ)
            env["PATH"] = str(pathlib.Path(sys.executable).parent)
            env["JAVA_HOME"] = ""
            env["MAVEN_HOME"] = ""
            env["M2_HOME"] = ""
            env["PYTHONPATH"] = str(REPO_ROOT / "src")

            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "java_architecture_explorer",
                    "analyze",
                    str(FIXTURE_ROOT),
                    "--profile",
                    "java21",
                    "--approve-maven",
                    "--no-standard-locations",
                    "--config-dir",
                    str(tmp / "cfg"),
                    "--data-dir",
                    str(tmp / "data"),
                    "--output",
                    str(report_path),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            # Partial exit code (2) when optional approved Maven is unavailable, yet report is still created!
            self.assertEqual(proc.returncode, EXIT_PARTIAL, proc.stderr + proc.stdout)
            self.assertTrue(report_path.is_file())
            self.assertIn("Continuing with static analysis", proc.stdout)

            # Invalid project folder returns EXIT_FAILURE (1)
            bad_code = cli_main(["analyze", str(tmp / "does-not-exist"), "--output", str(tmp / "x.html")])
            self.assertEqual(bad_code, EXIT_FAILURE)

    def test_html_escaping_secrets_unicode_spaces_malformed_xml_corrupt_jar_and_weblogic(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            # Project path with spaces AND Unicode characters
            proj = tmp / "My Project Prüf 目录"
            proj.mkdir()

            # Root POM with XSS-like characters in artifactId, valid child, broken XML child, and JDBC secret
            (proj / "pom.xml").write_text(
                "<project>"
                "<groupId>com.example</groupId>"
                "<artifactId>app-&lt;script&gt;alert(1)&lt;/script&gt;</artifactId>"
                "<version>1.0.0</version>"
                "<packaging>pom</packaging>"
                "<properties><maven.compiler.source>1.8</maven.compiler.source><maven.compiler.target>1.8</maven.compiler.target></properties>"
                "<modules><module>sub mod</module><module>broken-mod</module></modules>"
                "</project>",
                encoding="utf-8",
            )

            sub = proj / "sub mod"
            (sub / "src" / "main" / "java" / "com" / "example").mkdir(parents=True)
            (sub / "src" / "main" / "webapp" / "WEB-INF").mkdir(parents=True)
            (sub / "target").mkdir(parents=True)
            (sub / "pom.xml").write_text(
                "<project><groupId>com.example</groupId><artifactId>sub-mod</artifactId><version>1.0.0</version>"
                "<dependencies>"
                "<dependency><groupId>javax.servlet</groupId><artifactId>javax.servlet-api</artifactId><version>3.1.0</version><scope>provided</scope></dependency>"
                "</dependencies></project>",
                encoding="utf-8",
            )
            (sub / "src" / "main" / "java" / "com" / "example" / "Api.java").write_text(
                'package com.example;\nimport javax.ws.rs.Path;\n@Path("/items")\npublic class Api {\n'
                '  String url = "jdbc:oracle:thin:admin:TopSecretPass99@db.internal:1521/ORCL";\n}\n',
                encoding="utf-8",
            )
            (sub / "src" / "main" / "webapp" / "WEB-INF" / "weblogic.xml").write_text(
                "<weblogic-web-app><context-root>/items</context-root></weblogic-web-app>",
                encoding="utf-8",
            )
            # Valid JAR with Java 8 + Java 21 classes AND a corrupt JAR side-by-side
            (sub / "target" / "sub-mod-1.0.0.jar").write_bytes(
                make_jar_bytes(
                    {
                        "com/example/Api.class": make_class_bytes(52, b"a"),
                        "com/example/Modern.class": make_class_bytes(65, b"b"),
                    }
                )
            )
            (sub / "target" / "corrupt-archive.jar").write_bytes(b"not-a-valid-zip")

            # Broken XML child module
            broken = proj / "broken-mod"
            broken.mkdir()
            (broken / "pom.xml").write_text("<project><broken>", encoding="utf-8")

            before_hashes = compute_directory_sha256_manifest(proj)
            result = run_analysis(
                proj,
                profile="Java 21",
                storage_paths=None,
                include_standard_locations=False,
            )
            html_text = render_standalone_html_report(result)

            # XSS strictly escaped (never raw <script>alert(1)</script>)
            self.assertNotIn("<script>alert(1)</script>", html_text)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_text)
            # Secret redacted
            self.assertNotIn("TopSecretPass99", html_text)
            # Unicode project name preserved
            self.assertIn("Prüf 目录", html_text)
            # WebLogic section shown because weblogic.xml exists
            self.assertIn("WebLogic Deployment Descriptors", html_text)
            self.assertIn("/items", html_text)
            # Bytecode versions 52 & 65 observed
            self.assertIn("Java 8", html_text)
            self.assertIn("Java 21", html_text)
            # Corrupt archive and broken XML captured without crashing
            self.assertIn("corrupt-archive.jar", html_text)
            # Source project files untouched
            self.assertEqual(compute_directory_sha256_manifest(proj), before_hashes)

    def test_snapshots_comparison_json_and_csv_formula_safety(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            # v1 -> v2 SQLite migration
            db_file = tmp / "legacy_v1.sqlite3"
            conn = sqlite3.connect(str(db_file))
            try:
                with conn:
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
                            'snap-v1', '2026-01-01T00:00:00+00:00', 'legacy', 'fp1',
                            'Java 8', 'partial', '{"java":"1.8"}', NULL,
                            '{"static_pom":"verified"}', '{"modules":[]}'
                        );
                        PRAGMA user_version = 1;
                        """
                    )
            finally:
                conn.close()
            store = SnapshotStore(db_path=db_file)
            self.assertEqual(store.get_schema_version(), CURRENT_SCHEMA_VERSION)
            upgraded = store.load_snapshot("snap-v1")
            self.assertIsNotNone(upgraded)
            self.assertEqual(len(upgraded.result_fingerprint), 64)

            # Coverage-aware comparison & CSV formula neutralization + secret redaction
            secret = "SEEDED_SECRET_999888"
            redactor = SecretRedactor(extra_secrets=[secret])
            snap_a = create_snapshot(
                project_name="demo",
                source_fingerprint="fp-a",
                profile_name="Java 8",
                run_state=RunState.COMPLETE,
                tool_versions={"java": "1.8"},
                coverage={"static_pom": "verified", "artifacts": "verified"},
                normalized_results={
                    "modules": [{"module_id": "g:a"}],
                    "dependencies": [
                        {"module": "g:a", "ga": "=CMD|' /C calc'!A0", "version": "+1.0", "scope": "compile"}
                    ],
                    "artifacts": [{"display_location": "a.jar", "sha256": "111"}],
                    "findings": [{"observation_id": "f1", "coverage_area": "artifacts", "title": secret}],
                },
                redactor=redactor,
            )
            snap_b = create_snapshot(
                project_name="demo",
                source_fingerprint="fp-b",
                profile_name="Java 21",
                run_state=RunState.PARTIAL,
                tool_versions={"java": "21"},
                coverage={"static_pom": "verified", "artifacts": "not_run"},
                normalized_results={
                    "modules": [{"module_id": "g:a"}, {"module_id": "g:b"}],
                    "dependencies": [
                        {"module": "g:a", "ga": "=CMD|' /C calc'!A0", "version": "+2.0", "scope": "compile"}
                    ],
                    "artifacts": [],
                    "findings": [],
                },
                redactor=redactor,
            )
            cmp_res = compare_snapshots(snap_a, snap_b)
            self.assertEqual(cmp_res.modules_added, ("g:b",))
            self.assertEqual(cmp_res.artifacts_removed, ())  # not_run never becomes false removal!

            json_out = export_json_report(snap_a, tmp / "out.json", comparison=cmp_res, redactor=redactor)
            csv_out = export_csv_dependencies(snap_a, tmp / "out.csv", redactor=redactor)
            json_txt = json_out.read_text(encoding="utf-8")
            self.assertEqual(json.loads(json_txt)["report_schema_version"], REPORT_SCHEMA_VERSION)
            self.assertNotIn(secret, json_txt)
            self.assertIn(REDACTED_TOKEN, json_txt)

            self.assertEqual(neutralize_csv_cell("=1+1", redactor), "'=1+1")
            with csv_out.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertTrue(rows[1][1].startswith("'=CMD"))
            self.assertTrue(rows[1][2].startswith("'+1.0"))

    def test_repository_hygiene_zero_third_party_dependencies_and_scripts(self) -> None:
        pyproject_txt = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("dependencies = []", pyproject_txt)
        for forbidden in ("PySide6", "networkx", "defusedxml", "pytest"):
            self.assertNotIn(forbidden, pyproject_txt)

        # Ensure GUI & Cytoscape assets directories are completely removed
        self.assertFalse((REPO_ROOT / "src" / "java_architecture_explorer" / "ui").exists())
        self.assertFalse((REPO_ROOT / "src" / "java_architecture_explorer" / "assets").exists())
        self.assertFalse((REPO_ROOT / "requirements.lock").exists())

        # Ensure zero third-party imports in src/
        forbidden_import_re = re.compile(r"^\s*(?:import|from)\s+(?:PySide6|networkx|defusedxml|pytest|shiboken6)\b", re.MULTILINE)
        for py_file in (REPO_ROOT / "src").rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertIsNone(forbidden_import_re.search(content), f"Forbidden third-party import in {py_file}")

        # Verify scripts exist, use LF for .sh, and never run pip install
        for script_name in ("run.ps1", "run.sh", "test.ps1", "test.sh"):
            sp = REPO_ROOT / "scripts" / script_name
            self.assertTrue(sp.is_file(), f"Missing script {sp}")
            raw = sp.read_bytes()
            txt = raw.decode("utf-8")
            non_comment = "\n".join(
                line for line in txt.splitlines() if not line.lstrip().startswith(("#", "<#", "."))
            )
            self.assertNotIn("pip install", non_comment.lower())
            if script_name.endswith(".sh"):
                self.assertNotIn(b"\r", raw, f"CRLF found in {sp}")


if __name__ == "__main__":
    unittest.main()
