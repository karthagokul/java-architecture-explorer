"""Pure-unittest tests for JAR/WAR/EAR archives, bytecode versions, duplicate grouping, integrations, and WebLogic."""

from __future__ import annotations

import io
import pathlib
import tempfile
import unittest
import zipfile

from java_architecture_explorer.analyzers import (
    ArchiveInventory,
    BytecodeSummary,
    DuplicateClassFinding,
    analyze_bytecode_and_duplicates,
    compare_packaged_vs_declared,
    discover_integration_technologies,
    import_runtime_evidence,
    inspect_archive_file,
    inspect_weblogic_descriptors,
    parse_class_header,
    parse_pom_files,
    scan_java_sources,
    strip_java_comments_and_strings,
)
from java_architecture_explorer.core import (
    ObservationStatus,
    REDACTED_TOKEN,
    SecretRedactor,
)
from java_architecture_explorer.pipeline import group_duplicate_classes

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"


def make_class_bytes(major_version: int, body: bytes = b"stub") -> bytes:
    """Build a valid minimal JVM class file header (0xCAFEBABE, minor=0, major=N)."""
    return b"\xca\xfe\xba\xbe" + (0).to_bytes(2, "big") + major_version.to_bytes(2, "big") + body


def make_jar_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class TestArchivesBytecodeAndIntegrations(unittest.TestCase):
    def test_jar_war_ear_bytecode_52_65_mrjar_and_safety_guards(self) -> None:
        self.assertEqual(parse_class_header(make_class_bytes(52)), (52, 0, "Java 8"))
        self.assertEqual(parse_class_header(make_class_bytes(65)), (65, 0, "Java 21"))
        self.assertEqual(parse_class_header(b"not-a-class"), (None, None, None))

        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            jar_a = make_jar_bytes(
                {
                    "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\nMulti-Release: true\n",
                    "META-INF/maven/commons-io/commons-io/pom.properties": (
                        b"groupId=commons-io\nartifactId=commons-io\nversion=2.11.0\n"
                    ),
                    "org/apache/commons/io/IOUtils.class": make_class_bytes(52, b"v1"),
                    "META-INF/versions/21/org/apache/commons/io/IOUtils.class": make_class_bytes(65, b"v21"),
                    "com/shared/DupIdentical.class": make_class_bytes(52, b"same-bytes"),
                    "com/shared/DupDifferent.class": make_class_bytes(52, b"impl-A"),
                }
            )
            jar_b = make_jar_bytes(
                {
                    "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\n",
                    "com/shared/DupIdentical.class": make_class_bytes(52, b"same-bytes"),
                    "com/shared/DupDifferent.class": make_class_bytes(65, b"impl-B"),
                }
            )
            war_bytes = make_jar_bytes(
                {
                    "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\n",
                    "WEB-INF/classes/com/example/WebEntry.class": make_class_bytes(52, b"web"),
                    "WEB-INF/lib/commons-io-2.11.0.jar": jar_a,
                    "WEB-INF/lib/mystery-lib-1.0.jar": jar_b,
                }
            )
            war_path = tmp / "sample-web.war"
            war_path.write_bytes(war_bytes)

            ear_path = tmp / "enterprise-app.ear"
            ear_path.write_bytes(
                make_jar_bytes(
                    {
                        "META-INF/application.xml": b"<application><module><web><web-uri>sample-web.war</web-uri></web></module></application>",
                        "sample-web.war": war_bytes,
                    }
                )
            )

            war_inv = inspect_archive_file(war_path)
            self.assertEqual(war_inv.errors, ())
            self.assertEqual(war_inv.web_inf_classes_count, 1)
            self.assertEqual(len(war_inv.embedded_archives), 2)

            ear_inv = inspect_archive_file(ear_path)
            self.assertEqual(ear_inv.archive_type, "ear")
            self.assertEqual(len(ear_inv.embedded_archives), 1)

            nested = {a.display_location: a for a in war_inv.embedded_archives}
            self.assertEqual(
                nested["sample-web.war!/WEB-INF/lib/commons-io-2.11.0.jar"].coordinate_source,
                "pom_properties",
            )
            self.assertEqual(
                nested["sample-web.war!/WEB-INF/lib/mystery-lib-1.0.jar"].coordinate_source,
                "unknown",
            )

            pkg_cmp = compare_packaged_vs_declared(
                [war_inv],
                {
                    "commons-io:commons-io": "compile",
                    "javax.servlet:javax.servlet-api": "provided",
                },
            )
            self.assertEqual(pkg_cmp["packaged_verified_coordinates"], ["commons-io:commons-io"])

            bc = analyze_bytecode_and_duplicates([war_inv])
            self.assertEqual(bc.status, ObservationStatus.VERIFIED)
            self.assertGreaterEqual(bc.major_version_counts[52], 3)
            self.assertGreaterEqual(bc.major_version_counts[65], 2)
            self.assertEqual(bc.multi_release_entries_count, 1)

            dup_map = {d.fqcn: d for d in bc.duplicate_classes}
            self.assertNotIn("org.apache.commons.io.IOUtils", dup_map)
            self.assertTrue(dup_map["com.shared.DupIdentical"].identical_hashes)
            self.assertFalse(dup_map["com.shared.DupDifferent"].identical_hashes)

            # Corrupt, path traversal, and zip-bomb archive protections
            bad_zip = tmp / "corrupt.jar"
            bad_zip.write_bytes(b"not a zip")
            self.assertTrue(inspect_archive_file(bad_zip).errors)

            trav_zip = tmp / "traversal.jar"
            trav_zip.write_bytes(make_jar_bytes({"../../evil.class": make_class_bytes(52)}))
            self.assertTrue(any("Unsafe archive entry path" in e for e in inspect_archive_file(trav_zip).errors))

            bomb_zip = tmp / "bomb.jar"
            bomb_zip.write_bytes(make_jar_bytes({"zeros.bin": b"\x00" * (2 * 1024 * 1024)}))
            bomb_inv = inspect_archive_file(bomb_zip, max_compression_ratio=50.0)
            self.assertTrue(any("Zip-bomb protection" in e for e in bomb_inv.errors))

    def test_duplicate_class_grouping_by_severity_and_library(self) -> None:
        inventories: list[ArchiveInventory] = []
        for idx in range(1, 13):
            coord = f"com.vendor:lib-{idx:02d}:1.0.0"
            art = f"lib-{idx:02d}-1.0.0.jar"
            locs = [f"app.war!/WEB-INF/lib/{art}"]
            if idx >= 9:
                locs.append(f"admin.war!/WEB-INF/lib/{art}")
            for loc in locs:
                inventories.append(
                    ArchiveInventory(
                        archive_path=f"/tmp/{loc}",
                        display_location=loc,
                        archive_type="jar",
                        sha256=f"sha-{idx}",
                        size_bytes=1024,
                        manifest={},
                        maven_coordinates=(coord,),
                        coordinate_source="pom_properties",
                        class_entries=(),
                        embedded_archives=(),
                        ear_modules=(),
                        web_inf_classes_count=0,
                        warnings=(),
                        errors=(),
                        evidence=(),
                    )
                )

        dups: list[DuplicateClassFinding] = []
        for i in range(100):
            dups.append(
                DuplicateClassFinding(
                    fqcn=f"com.conflict.C{i}",
                    multi_release_version=None,
                    occurrences=(
                        {"archive_location": "app.war!/WEB-INF/lib/lib-01-1.0.0.jar", "class_sha256": "a"},
                        {"archive_location": "app.war!/WEB-INF/lib/lib-02-1.0.0.jar", "class_sha256": "b"},
                    ),
                    identical_hashes=False,
                    note="Differs",
                    evidence=(),
                )
            )
        for i in range(406):
            a = 3 + (i % 3) * 2
            b = a + 1
            dups.append(
                DuplicateClassFinding(
                    fqcn=f"com.overlap.I{i}",
                    multi_release_version=None,
                    occurrences=(
                        {"archive_location": f"app.war!/WEB-INF/lib/lib-{a:02d}-1.0.0.jar", "class_sha256": "same"},
                        {"archive_location": f"app.war!/WEB-INF/lib/lib-{b:02d}-1.0.0.jar", "class_sha256": "same"},
                    ),
                    identical_hashes=True,
                    note="Identical across libs",
                    evidence=(),
                )
            )
        for i in range(1200):
            idx = 9 + (i % 4)
            dups.append(
                DuplicateClassFinding(
                    fqcn=f"com.info.N{i}",
                    multi_release_version=None,
                    occurrences=(
                        {"archive_location": f"app.war!/WEB-INF/lib/lib-{idx:02d}-1.0.0.jar", "class_sha256": "same"},
                        {"archive_location": f"admin.war!/WEB-INF/lib/lib-{idx:02d}-1.0.0.jar", "class_sha256": "same"},
                    ),
                    identical_hashes=True,
                    note="Same lib in 2 WARs",
                    evidence=(),
                )
            )

        bc = BytecodeSummary(
            total_classes_scanned=9000,
            major_version_counts={52: 8500, 65: 500},
            major_version_labels={52: "Java 8", 65: "Java 21"},
            min_major_version=52,
            max_major_version=65,
            multi_release_entries_count=0,
            duplicate_classes=tuple(dups),
            status=ObservationStatus.VERIFIED,
        )
        grouped = group_duplicate_classes(inventories, bc)
        self.assertEqual(grouped.summary_text, "1,706 duplicate classes found across 12 libraries.")
        self.assertEqual(grouped.counts_by_severity, {"Critical": 100, "Important": 406, "Informational": 1200})
        self.assertEqual(grouped.groups[0].severity, "Critical")

    def test_java_source_and_integration_technology_evidence(self) -> None:
        sample_java = (
            "package com.example.api;\n"
            "// import fake.commented.ShouldIgnore;\n"
            "import javax.ws.rs.Path;\n"
            "import java.sql.*;\n"
            '@Path("/orders")\n'
            "public class OrderResource {\n"
            '  String jdbc = "jdbc:postgresql://dbuser:supersecret@db.internal:5432/orders";\n'
            "}\n"
        )
        self.assertNotIn("fake.commented", strip_java_comments_and_strings(sample_java))

        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            prod = tmp / "src" / "main" / "java" / "com" / "example" / "api" / "OrderResource.java"
            prod.parent.mkdir(parents=True)
            prod.write_text(sample_java, encoding="utf-8")

            test_f = tmp / "src" / "test" / "java" / "com" / "example" / "api" / "OrderTest.java"
            test_f.parent.mkdir(parents=True)
            test_f.write_text("package com.example.api;\nimport org.apache.olingo.server.api.OData;\n", encoding="utf-8")

            pers = tmp / "src" / "main" / "resources" / "META-INF" / "persistence.xml"
            pers.parent.mkdir(parents=True)
            pers.write_text(
                '<persistence><persistence-unit name="OrdersPU"><jta-data-source>jdbc/OrdersDS</jta-data-source></persistence-unit></persistence>',
                encoding="utf-8",
            )

            pom = tmp / "pom.xml"
            pom.write_text(
                "<project><groupId>com.example</groupId><artifactId>app</artifactId><version>1.0</version>"
                "<dependencies><dependency><groupId>org.apache.activemq</groupId>"
                "<artifactId>activemq-client</artifactId><version>5.18.0</version></dependency></dependencies></project>",
                encoding="utf-8",
            )

            src_analysis = scan_java_sources(tmp)
            self.assertEqual(src_analysis.files_scanned, 2)
            self.assertTrue(src_analysis.has_incomplete_wildcards)

            parsed = parse_pom_files([pom], tmp)
            findings = discover_integration_technologies(
                tmp, source_analysis=src_analysis, parsed_poms=parsed, redactor=SecretRedactor()
            )
            by_tech = {f.technology: f for f in findings}
            self.assertEqual(by_tech["REST"].confidence, "source_observed")
            self.assertEqual(by_tech["JPA/ORM"].confidence, "config_observed")
            self.assertEqual(by_tech["JMS"].confidence, "dependency_only")
            self.assertNotIn("OData", by_tech)
            self.assertTrue(all("supersecret" not in r for r in by_tech["JDBC"].endpoints_or_resources))
            self.assertTrue(any(REDACTED_TOKEN in r for r in by_tech["JDBC"].endpoints_or_resources))

    def test_optional_weblogic_descriptors_and_runtime_evidence(self) -> None:
        non_wl = inspect_weblogic_descriptors(FIXTURE_ROOT)
        self.assertFalse(non_wl.is_weblogic_project)

        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            web_inf = tmp / "src" / "main" / "webapp" / "WEB-INF"
            web_inf.mkdir(parents=True)
            (web_inf / "weblogic.xml").write_text(
                "<weblogic-web-app><context-root>/orders-api</context-root>"
                "<container-descriptor><prefer-web-inf-classes>false</prefer-web-inf-classes>"
                "<prefer-application-packages><package-name>com.fasterxml.jackson.*</package-name></prefer-application-packages>"
                "</container-descriptor></weblogic-web-app>",
                encoding="utf-8",
            )
            # XXE descriptor blocked safely
            (web_inf / "weblogic-ejb-jar.xml").write_text(
                '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><root>&xxe;</root>',
                encoding="utf-8",
            )
            wl_res = inspect_weblogic_descriptors(tmp)
            self.assertTrue(wl_res.is_weblogic_project)
            self.assertEqual(wl_res.context_roots, ("/orders-api",))
            self.assertIn("com.fasterxml.jackson.*", wl_res.prefer_application_packages)
            self.assertTrue(any("Failed to safely parse descriptor" in w for w in wl_res.warnings))

            # Runtime log import separates observed error from inferred cause
            log_path = tmp / "server.log"
            log_path.write_text(
                "[class,load] com.fasterxml.jackson.databind.ObjectMapper source: file:/wl/jackson.jar\n"
                "java.lang.reflect.InaccessibleObjectException: module java.base does not opens java.lang\n",
                encoding="utf-8",
            )
            rt = import_runtime_evidence(run_label="test-run", log_paths=[log_path])
            self.assertEqual(rt.class_origin_status, ObservationStatus.VERIFIED)
            self.assertEqual(rt.observed_class_origins[0].fqcn, "com.fasterxml.jackson.databind.ObjectMapper")
            self.assertEqual(rt.runtime_errors[0].observed_status, ObservationStatus.VERIFIED)
            self.assertEqual(rt.runtime_errors[0].inferred_status, ObservationStatus.INFERRED)


if __name__ == "__main__":
    unittest.main()
