"""Integration and unit tests for Milestone M2 (T15-T21 architecture, UI, archives, source, integrations)."""

from __future__ import annotations

import io
import pathlib
import time
import zipfile

import pytest

from java_architecture_explorer.analyzers import (
    analyze_bytecode_and_duplicates,
    compare_packaged_vs_declared,
    discover_integration_technologies,
    inspect_archive_file,
    parse_class_header,
    parse_pom_files,
    scan_java_sources,
    strip_java_comments_and_strings,
)
from java_architecture_explorer.core import (
    ObservationStatus,
    REDACTED_TOKEN,
    SecretRedactor,
    compute_directory_sha256_manifest,
)
from java_architecture_explorer.setup import resolve_app_storage_paths
from java_architecture_explorer.ui import (
    build_offline_cytoscape_html,
    verify_bundled_graph_assets,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"


def _make_class_bytes(major_version: int, body: bytes = b"stub") -> bytes:
    """Construct a valid minimal JVM class file header (0xCAFEBABE, minor=0, major=N)."""
    return b"\xca\xfe\xba\xbe" + (0).to_bytes(2, "big") + major_version.to_bytes(2, "big") + body


def _make_jar_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_t15_offline_cytoscape_assets_xss_escaping_and_500_node_scale() -> None:
    ok, msg = verify_bundled_graph_assets()
    assert ok is True, msg
    assert "cytoscape.min.js" in msg

    malicious_label = '</script><img src=x onerror="alert(1)">'
    html = build_offline_cytoscape_html(
        {
            "nodes": [{"data": {"id": malicious_label, "label": malicious_label, "node_type": "library"}}],
            "edges": [],
        },
        is_static_only=True,
    )
    # Zero remote CDN links and strict CSP
    assert "https://" not in html[:1000]
    assert "http://" not in html[:1000]
    assert "default-src 'none'" in html
    assert "not exhaustive transitive closure" in html
    # Malicious script breakout strictly escaped
    assert "</script><img" not in html
    assert "\\u003c/script\\u003e" in html

    # Scale check: 500 nodes and 2,000 edges builds rapidly with largeGraph flag
    nodes = [{"data": {"id": f"n{i}", "label": f"n{i}", "node_type": "library"}} for i in range(500)]
    edges = [
        {"data": {"id": f"e{i}", "source": f"n{i % 500}", "target": f"n{(i * 7 + 1) % 500}"}}
        for i in range(2000)
    ]
    start = time.monotonic()
    large_html = build_offline_cytoscape_html({"nodes": nodes, "edges": edges}, is_static_only=False)
    elapsed = time.monotonic() - start
    assert elapsed < 3.0
    assert '"largeGraph": true' in large_html


def test_t16_and_t21_ui_explorer_and_graph_sync_offscreen(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    import threading

    from PySide6.QtWidgets import QApplication

    from java_architecture_explorer.core import CancellationToken, RunState
    from java_architecture_explorer.ui import (
        MainWindow,
        apply_light_theme,
        execute_static_analysis_pipeline,
    )

    before_hashes = compute_directory_sha256_manifest(FIXTURE_ROOT)
    app = QApplication.instance() or QApplication([])
    assert app is not None
    apply_light_theme(app)
    assert app.palette().window().color().name().lower() == "#f8fafc"

    storage = resolve_app_storage_paths(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    main_tid = threading.get_ident()
    win = MainWindow(storage_paths=storage, include_standard_locations=False)
    try:
        win.set_project_root(FIXTURE_ROOT)
        win.run_static_analysis_for_project(FIXTURE_ROOT)

        # Wait via Qt event loop while background QThread runs off the UI thread
        deadline = time.monotonic() + 15.0
        while win._active_worker is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.02)
        app.processEvents()

        assert win._active_worker is None
        assert win._last_worker_thread_id is not None
        assert win._last_worker_thread_id != main_tid  # Proves work executed OFF the Qt UI thread!

        # Automatically switches to Tab 2 (Project & Dependencies) so results are immediately visible
        assert win.tabs.currentWidget() is win.explorer_tab
        # Hierarchical module tree nests children under root parent module
        assert win.explorer_view.module_tree.topLevelItemCount() >= 1
        assert win.explorer_view.dep_tree.topLevelItemCount() >= 3
        assert win.explorer_view.dep_table.rowCount() >= 5
        assert "Static declared dependency tree" in win.graph_view.last_rendered_html
        assert "node.highlighted" in win.graph_view.last_rendered_html
        assert "edge.highlighted" in win.graph_view.last_rendered_html
        assert "background: #ffffff" in win.graph_view.last_rendered_html
        assert "source=1.8" in win.compiler_target_label.text()
        assert win._last_snapshot is not None

        # Verify cooperative cancellation leaves valid partial results
        tok = CancellationToken()
        tok.cancel()
        cancelled_bundle = execute_static_analysis_pipeline(FIXTURE_ROOT, cancel_token=tok)
        assert cancelled_bundle.cancelled is True
        assert cancelled_bundle.snapshot.run_state == RunState.CANCELLED
        assert len(cancelled_bundle.parsed_poms) >= 3

        # Filter by scope 'provided' -> shows javax.servlet-api only
        win.explorer_view.scope_combo.setCurrentText("provided")
        assert win.explorer_view.dep_table.rowCount() == 1
        assert win.explorer_view.dep_table.item(0, 0).text() == "javax.servlet:javax.servlet-api"

        # Explicit cancelled / partial state banner works cleanly
        win.explorer_view.set_view_state("cancelled", "User cancelled Maven resolution; static results retained.")
        assert "cancelled" in win.explorer_view.state_banner.text()
    finally:
        win.close()

    assert compute_directory_sha256_manifest(FIXTURE_ROOT) == before_hashes


def test_t17_and_t18_archive_inspection_mrjar_duplicates_bytecode_52_65_and_safety(
    tmp_path: pathlib.Path,
) -> None:
    # 1. Bytecode header parser verifies Java 8 (52) and Java 21 (65)
    assert parse_class_header(_make_class_bytes(52)) == (52, 0, "Java 8")
    assert parse_class_header(_make_class_bytes(65)) == (65, 0, "Java 21")
    assert parse_class_header(b"not-a-class") == (None, None, None)

    # 2. Build WAR containing nested JARs (one with pom.properties, one unknown, one MR-JAR, and duplicate classes)
    jar_a_bytes = _make_jar_bytes(
        {
            "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\nMulti-Release: true\n",
            "META-INF/maven/commons-io/commons-io/pom.properties": (
                b"groupId=commons-io\nartifactId=commons-io\nversion=2.11.0\n"
            ),
            "org/apache/commons/io/IOUtils.class": _make_class_bytes(52, b"v1"),
            # Multi-release Java 21 variant of SAME class inside SAME jar -> NOT a duplicate!
            "META-INF/versions/21/org/apache/commons/io/IOUtils.class": _make_class_bytes(65, b"v21"),
            "com/shared/DupIdentical.class": _make_class_bytes(52, b"same-bytes"),
            "com/shared/DupDifferent.class": _make_class_bytes(52, b"impl-A"),
        }
    )
    jar_b_bytes = _make_jar_bytes(
        {
            "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\n",
            # No pom.properties or Bundle-SymbolicName -> MUST stay coordinate_source='unknown'
            "com/shared/DupIdentical.class": _make_class_bytes(52, b"same-bytes"),
            "com/shared/DupDifferent.class": _make_class_bytes(65, b"impl-B"),
        }
    )
    war_path = tmp_path / "sample-web.war"
    war_path.write_bytes(
        _make_jar_bytes(
            {
                "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\n",
                "WEB-INF/classes/com/example/WebEntry.class": _make_class_bytes(52, b"web"),
                "WEB-INF/lib/commons-io-2.11.0.jar": jar_a_bytes,
                "WEB-INF/lib/mystery-lib-1.0.jar": jar_b_bytes,
            }
        )
    )

    war_inv = inspect_archive_file(war_path)
    assert war_inv.errors == ()
    assert war_inv.web_inf_classes_count == 1
    assert len(war_inv.embedded_archives) == 2

    nested_by_loc = {a.display_location: a for a in war_inv.embedded_archives}
    commons_inv = nested_by_loc["sample-web.war!/WEB-INF/lib/commons-io-2.11.0.jar"]
    mystery_inv = nested_by_loc["sample-web.war!/WEB-INF/lib/mystery-lib-1.0.jar"]
    assert commons_inv.coordinate_source == "pom_properties"
    assert commons_inv.maven_coordinates == ("commons-io:commons-io:2.11.0",)
    assert mystery_inv.coordinate_source == "unknown"
    assert mystery_inv.maven_coordinates == ()

    # Provided/test deps not falsely reported as packaged
    pkg_cmp = compare_packaged_vs_declared(
        [war_inv],
        {
            "commons-io:commons-io": "compile",
            "javax.servlet:javax.servlet-api": "provided",
            "junit:junit": "test",
        },
    )
    assert pkg_cmp["packaged_verified_coordinates"] == ["commons-io:commons-io"]
    assert {"ga": "javax.servlet:javax.servlet-api", "scope": "provided"} in pkg_cmp["declared_not_packaged"]

    # Bytecode & duplicate analysis
    bc = analyze_bytecode_and_duplicates([war_inv])
    assert bc.status == ObservationStatus.VERIFIED
    assert bc.major_version_counts[52] >= 3
    assert bc.major_version_counts[65] >= 2
    assert bc.multi_release_entries_count == 1

    dup_map = {d.fqcn: d for d in bc.duplicate_classes}
    assert "org.apache.commons.io.IOUtils" not in dup_map  # Multi-release variant NOT falsely flagged!
    assert dup_map["com.shared.DupIdentical"].identical_hashes is True
    assert dup_map["com.shared.DupDifferent"].identical_hashes is False
    assert "cannot be claimed" in dup_map["com.shared.DupDifferent"].note

    # Missing artifacts -> NOT_RUN
    empty_bc = analyze_bytecode_and_duplicates([])
    assert empty_bc.status == ObservationStatus.NOT_RUN

    # Safety: corrupted archive, path traversal, and zip-bomb compression ratio guard
    bad_zip = tmp_path / "corrupt.jar"
    bad_zip.write_bytes(b"not a zip file")
    assert inspect_archive_file(bad_zip).errors

    trav_zip = tmp_path / "traversal.jar"
    trav_zip.write_bytes(_make_jar_bytes({"../../evil.class": _make_class_bytes(52)}))
    assert any("Unsafe archive entry path" in e for e in inspect_archive_file(trav_zip).errors)

    bomb_zip = tmp_path / "bomb.jar"
    bomb_zip.write_bytes(_make_jar_bytes({"zeros.bin": b"\x00" * (2 * 1024 * 1024)}))
    bomb_inv = inspect_archive_file(bomb_zip, max_compression_ratio=50.0)
    assert any("Zip-bomb protection" in e for e in bomb_inv.errors)


def test_t19_and_t20_java_source_scanner_and_integration_technologies(tmp_path: pathlib.Path) -> None:
    # Verify comment & string literal stripping ignores fake imports
    sample_java = (
        "package com.example.api;\n"
        "// import fake.commented.ShouldIgnore;\n"
        "/* import fake.block.ShouldIgnore; */\n"
        "import javax.ws.rs.Path;\n"
        "import javax.ws.rs.GET;\n"
        "import java.sql.*;\n"
        "import javax.annotation.Resource;\n"
        '@Path("/orders")\n'
        "public class OrderResource {\n"
        '  String s = "import fake.string.ShouldIgnore;";\n'
        '  String jdbc = "jdbc:postgresql://dbuser:supersecret@db.internal:5432/orders";\n'
        '  @Resource(lookup = "jdbc/OrdersDS")\n'
        "  Object ds;\n"
        "}\n"
    )
    cleaned = strip_java_comments_and_strings(sample_java)
    assert "fake.commented" not in cleaned
    assert "fake.block" not in cleaned
    assert "fake.string" not in cleaned

    prod_file = tmp_path / "src" / "main" / "java" / "com" / "example" / "api" / "OrderResource.java"
    prod_file.parent.mkdir(parents=True)
    prod_file.write_text(sample_java, encoding="utf-8")

    test_file = tmp_path / "src" / "test" / "java" / "com" / "example" / "api" / "OrderTest.java"
    test_file.parent.mkdir(parents=True)
    test_file.write_text(
        "package com.example.api;\nimport org.apache.olingo.server.api.OData;\npublic class OrderTest {}\n",
        encoding="utf-8",
    )

    gen_file = tmp_path / "target" / "generated-sources" / "com" / "example" / "gen" / "GenSoap.java"
    gen_file.parent.mkdir(parents=True)
    gen_file.write_text(
        "package com.example.gen;\nimport javax.jws.WebService;\n@WebService public interface GenSoap {}\n",
        encoding="utf-8",
    )

    # persistence.xml for JPA + JDBC DataSource
    pers_xml = tmp_path / "src" / "main" / "resources" / "META-INF" / "persistence.xml"
    pers_xml.parent.mkdir(parents=True)
    pers_xml.write_text(
        '<persistence><persistence-unit name="OrdersPU"><jta-data-source>jdbc/OrdersDS</jta-data-source></persistence-unit></persistence>',
        encoding="utf-8",
    )

    # POM declaring JMS dependency ONLY (no JMS source/config -> dependency_only!)
    pom_path = tmp_path / "pom.xml"
    pom_path.write_text(
        "<project><groupId>com.example</groupId><artifactId>app</artifactId><version>1.0</version>"
        "<dependencies><dependency><groupId>org.apache.activemq</groupId>"
        "<artifactId>activemq-client</artifactId><version>5.18.0</version></dependency></dependencies></project>",
        encoding="utf-8",
    )

    src_analysis = scan_java_sources(tmp_path)
    assert src_analysis.files_scanned == 3
    kinds = {u.relative_path.split("/")[-1]: u.source_root_kind for u in src_analysis.units}
    assert kinds == {
        "OrderResource.java": "production",
        "OrderTest.java": "test",
        "GenSoap.java": "generated",
    }
    assert src_analysis.has_incomplete_wildcards is True
    assert not any("fake." in e.target_package for e in src_analysis.package_edges)

    parsed_poms = parse_pom_files([pom_path], tmp_path)
    findings = discover_integration_technologies(
        tmp_path,
        source_analysis=src_analysis,
        parsed_poms=parsed_poms,
        redactor=SecretRedactor(),
    )
    by_tech = {f.technology: f for f in findings}

    assert by_tech["REST"].confidence == "source_observed"
    assert "@Path(/orders)" in by_tech["REST"].endpoints_or_resources
    assert by_tech["SOAP"].confidence == "source_observed"
    assert by_tech["JPA/ORM"].confidence == "config_observed"
    assert "persistence-unit:OrdersPU" in by_tech["JPA/ORM"].endpoints_or_resources
    assert by_tech["JDBC"].confidence == "source_and_config"
    # Credentials in JDBC URL strictly redacted!
    assert all("supersecret" not in r for r in by_tech["JDBC"].endpoints_or_resources)
    assert any(REDACTED_TOKEN in r for r in by_tech["JDBC"].endpoints_or_resources)
    # JMS only in POM -> dependency_only (presence, not usage!)
    assert by_tech["JMS"].confidence == "dependency_only"
    # OData only in src/test/java -> excluded from production integration findings (negative test!)
    assert "OData" not in by_tech
