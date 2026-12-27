"""Integration and unit tests for Milestone M3 (T22-T26 compatibility, WebLogic, runtime evidence)."""

from __future__ import annotations

import os
import pathlib
import sys

import pytest

from java_architecture_explorer.analyzers import (
    build_configuration_inventory,
    discover_jdk_capabilities,
    discover_maven_project,
    import_runtime_evidence,
    inspect_archive_file,
    inspect_weblogic_descriptors,
    parse_pom_files,
    run_java_version_inspection,
    run_jdk_compatibility_analysis,
)
from java_architecture_explorer.core import (
    ConsentGate,
    ConsentRequiredError,
    ObservationStatus,
    compute_directory_sha256_manifest,
)
from java_architecture_explorer.setup import (
    ProfileSwitchManager,
    ToolchainManager,
    resolve_app_storage_paths,
)
from tests.integration.test_m2_architecture_validation import _make_class_bytes, _make_jar_bytes
from tests.unit.test_t03_toolchains import _create_fake_java, _create_fake_maven, _write_exec_script

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"


def _create_fake_jdk_with_compat_outputs(
    home_dir: pathlib.Path,
    version_str: str,
    *,
    jdeps_output: str,
    jdeprscan_output: str | None = None,
) -> pathlib.Path:
    _create_fake_java(
        home_dir,
        version_str,
        include_javac=True,
        include_jdeps=True,
        include_jdeprscan=(jdeprscan_output is not None),
    )
    jdeps_txt = home_dir / "_jdeps_out.txt"
    jdeps_txt.write_text(jdeps_output, encoding="utf-8")
    _write_exec_script(
        home_dir / "bin" / "jdeps",
        win_body=f'@echo off\r\n"{sys.executable}" -c "import pathlib; print(pathlib.Path(r\'{jdeps_txt}\').read_text())"\r\nexit /b 0\r\n',
        posix_body=f'"{sys.executable}" -c "import pathlib; print(pathlib.Path(r\'{jdeps_txt}\').read_text())"\nexit 0\n',
    )
    if jdeprscan_output is not None:
        jdepr_txt = home_dir / "_jdepr_out.txt"
        jdepr_txt.write_text(jdeprscan_output, encoding="utf-8")
        _write_exec_script(
            home_dir / "bin" / "jdeprscan",
            win_body=f'@echo off\r\n"{sys.executable}" -c "import pathlib; print(pathlib.Path(r\'{jdepr_txt}\').read_text())"\r\nexit /b 0\r\n',
            posix_body=f'"{sys.executable}" -c "import pathlib; print(pathlib.Path(r\'{jdepr_txt}\').read_text())"\nexit 0\n',
        )
    return home_dir


def test_t22_and_t23_jdk_compat_and_java8_vs_java21_workflow(tmp_path: pathlib.Path) -> None:
    before_hashes = compute_directory_sha256_manifest(FIXTURE_ROOT)
    global_java_before = os.environ.get("JAVA_HOME")
    global_path_before = os.environ.get("PATH")

    paths = resolve_app_storage_paths(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    jdk8 = _create_fake_jdk_with_compat_outputs(
        tmp_path / "jdk8",
        "1.8.0_432",
        jdeps_output=(
            "app.jar -> java.base\n"
            "   com.example.Legacy -> sun.misc.Unsafe JDK internal API (rt.jar)\n"
            "   com.example.Legacy -> com.missing.Helper not found\n"
        ),
        jdeprscan_output=None,  # Unavailable on JDK 8
    )
    jdk21 = _create_fake_jdk_with_compat_outputs(
        tmp_path / "jdk21",
        "21.0.5",
        jdeps_output=(
            "app.jar -> java.base\n"
            "   com.example.Legacy -> sun.misc.Unsafe JDK internal API (jdk.unsupported)\n"
        ),
        jdeprscan_output=(
            "Scanning jar app.jar\n"
            "class com/example/Legacy uses deprecated class java/lang/SecurityManager (for removal)\n"
        ),
    )
    mvn39 = _create_fake_maven(tmp_path / "maven-3.9.9", "3.9.9")

    mgr = ToolchainManager(storage_paths=paths)
    switcher = ProfileSwitchManager(mgr)
    switcher.configure_profile(name="Java 8", target_java_major=8, java_home=jdk8, maven_path=mvn39)
    switcher.configure_profile(name="Java 21", target_java_major=21, java_home=jdk21, maven_path=mvn39)

    ctx8 = switcher.switch_active_profile("Java 8", run_live_maven_check=True)
    ctx21 = switcher.switch_active_profile("Java 21", run_live_maven_check=True)

    # Capabilities: Java 8 has no jdeprscan; Java 21 has both jdeps and jdeprscan
    caps8 = discover_jdk_capabilities(ctx8.validation.java)
    caps21 = discover_jdk_capabilities(ctx21.validation.java)
    assert caps8.supports_jdeps is True and caps8.supports_jdeprscan is False
    assert caps21.supports_jdeps is True and caps21.supports_jdeprscan is True

    # Build sample JARs: Java 8 (52) and Java 21 (65)
    jar_j8 = tmp_path / "app-java8.jar"
    jar_j8.write_bytes(_make_jar_bytes({"com/example/Legacy.class": _make_class_bytes(52)}))
    jar_j21 = tmp_path / "app-java21.jar"
    jar_j21.write_bytes(_make_jar_bytes({"com/example/Modern.class": _make_class_bytes(65)}))

    # 1. Consent gate blocks unapproved JDK compatibility run
    with pytest.raises(ConsentRequiredError):
        run_jdk_compatibility_analysis([jar_j8], ctx21, ConsentGate(tool_name="jdeps", approved=False))

    # 2. Missing artifacts -> NOT_RUN (never fake pass)
    no_art_res = run_jdk_compatibility_analysis([], ctx21, ConsentGate(tool_name="jdeps", approved=True))
    assert no_art_res.jdeps_status == ObservationStatus.NOT_RUN

    # 3. Approved JDK 21 run detects internal API + deprecated-for-removal API
    res21 = run_jdk_compatibility_analysis(
        [jar_j8], ctx21, ConsentGate(tool_name="jdeps/jdeprscan", approved=True), target_release=21
    )
    assert res21.jdeps_status == ObservationStatus.VERIFIED
    assert res21.jdeprscan_status == ObservationStatus.VERIFIED
    kinds21 = {f.kind for f in res21.findings}
    assert "jdk_internal_api" in kinds21
    assert "deprecated_for_removal" in kinds21

    # 4. Approved JDK 8 run executes jdeps and explicitly marks jdeprscan NOT_SUPPORTED
    res8 = run_jdk_compatibility_analysis(
        [jar_j8], ctx8, ConsentGate(tool_name="jdeps", approved=True), target_release=8
    )
    assert res8.jdeps_status == ObservationStatus.VERIFIED
    assert res8.jdeprscan_status == ObservationStatus.NOT_SUPPORTED
    assert {f.kind for f in res8.findings} == {"jdk_internal_api", "unresolved_reference"}

    # 5. T23 Explicit Java 8 vs Java 21 workflow checks
    struct = discover_maven_project(FIXTURE_ROOT)
    parsed = parse_pom_files([pathlib.Path(m.pom_path) for m in struct.reactor_modules], FIXTURE_ROOT)
    build_inv = build_configuration_inventory(parsed)

    # Java 21 artifact under Java 8 target -> flags bytecode 65 exceeds Java 8 (52)!
    report_j8_on_j21_art = run_java_version_inspection(
        context=ctx8,
        build_inventories=build_inv,
        artifact_paths=[jar_j21],
        jdk_consent_gate=ConsentGate(tool_name="jdeps", approved=True),
    )
    assert any(o.severity == "error" and "exceeds Java 8" in o.title for o in report_j8_on_j21_art.observations)
    assert report_j8_on_j21_art.runtime_observations_status == ObservationStatus.NOT_RUN

    # Java 8 artifact under Java 21 target -> warns lower bytecode never guarantees compatibility!
    report_j21_on_j8_art = run_java_version_inspection(
        context=ctx21,
        build_inventories=build_inv,
        artifact_paths=[jar_j8],
        jdk_consent_gate=ConsentGate(tool_name="jdeps/jdeprscan", approved=True),
    )
    assert any("never guarantees runtime compatibility" in o.summary.lower() for o in report_j21_on_j8_art.observations)

    # Switch back to Java 8: global environment & fixture hashes untouched
    ctx8_back = switcher.switch_active_profile("Java 8", run_live_maven_check=True)
    assert ctx8_back.runtime_distinction.maven_jvm_major == 8
    assert os.environ.get("JAVA_HOME") == global_java_before
    assert os.environ.get("PATH") == global_path_before
    assert compute_directory_sha256_manifest(FIXTURE_ROOT) == before_hashes


def test_t24_and_t25_weblogic_descriptors_and_runtime_evidence_importer(
    tmp_path: pathlib.Path,
) -> None:
    # 1. Non-WebLogic project returns is_weblogic_project=False cleanly
    non_wl = inspect_weblogic_descriptors(FIXTURE_ROOT)
    assert non_wl.is_weblogic_project is False

    # 2. WebLogic project with web.xml, weblogic.xml, weblogic-application.xml + XXE trap file
    wl_root = tmp_path / "wl_app"
    web_inf = wl_root / "src" / "main" / "webapp" / "WEB-INF"
    meta_inf = wl_root / "ear" / "META-INF"
    web_inf.mkdir(parents=True)
    meta_inf.mkdir(parents=True)

    (web_inf / "web.xml").write_text(
        "<web-app><resource-ref><res-ref-name>jdbc/OrdersDS</res-ref-name>"
        "<res-type>javax.sql.DataSource</res-type></resource-ref></web-app>",
        encoding="utf-8",
    )
    (web_inf / "weblogic.xml").write_text(
        "<weblogic-web-app>"
        "<context-root>/orders-api</context-root>"
        "<container-descriptor>"
        "<prefer-web-inf-classes>false</prefer-web-inf-classes>"
        "<prefer-application-packages><package-name>com.fasterxml.jackson.*</package-name></prefer-application-packages>"
        "<prefer-application-resources><resource-name>META-INF/services/javax.xml.bind.JAXBContext</resource-name></prefer-application-resources>"
        "</container-descriptor>"
        "<library-ref><library-name>jax-rs</library-name><specification-version>2.0</specification-version></library-ref>"
        "<resource-description><res-ref-name>jdbc/OrdersDS</res-ref-name><jndi-name>jdbc/WLOrdersDS</jndi-name></resource-description>"
        "</weblogic-web-app>",
        encoding="utf-8",
    )
    (meta_inf / "weblogic-application.xml").write_text(
        "<weblogic-application>"
        "<prefer-application-packages><package-name>org.slf4j.*</package-name></prefer-application-packages>"
        "</weblogic-application>",
        encoding="utf-8",
    )
    # Safe XXE handling inside a broken descriptor
    xxe_dir = wl_root / "malicious"
    xxe_dir.mkdir()
    (xxe_dir / "weblogic-ejb-jar.xml").write_text(
        '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><root>&xxe;</root>',
        encoding="utf-8",
    )

    pom = wl_root / "pom.xml"
    pom.write_text(
        "<project><groupId>com.example</groupId><artifactId>wl-orders</artifactId><version>1.0</version>"
        "<dependencies><dependency><groupId>javax.servlet</groupId><artifactId>javax.servlet-api</artifactId>"
        "<version>3.1.0</version><scope>provided</scope></dependency></dependencies></project>",
        encoding="utf-8",
    )
    parsed = parse_pom_files([pom], wl_root)
    wl_res = inspect_weblogic_descriptors(wl_root, parsed_poms=parsed)

    assert wl_res.is_weblogic_project is True
    assert "com.fasterxml.jackson.*" in wl_res.prefer_application_packages
    assert "org.slf4j.*" in wl_res.prefer_application_packages
    assert "META-INF/services/javax.xml.bind.JAXBContext" in wl_res.prefer_application_resources
    assert wl_res.prefer_web_inf_classes is False
    assert wl_res.context_roots == ("/orders-api",)
    assert wl_res.library_refs[0]["library_name"] == "jax-rs"
    assert "javax.servlet:javax.servlet-api" in wl_res.server_supplied_candidates
    assert any("Failed to safely parse descriptor" in w for w in wl_res.warnings)

    # 3. T25 Runtime evidence importer (with & without logs)
    war_file = tmp_path / "orders.war"
    war_file.write_bytes(
        _make_jar_bytes(
            {
                "WEB-INF/lib/jackson-databind-2.15.2.jar": _make_jar_bytes(
                    {"com/fasterxml/jackson/databind/ObjectMapper.class": _make_class_bytes(52)}
                )
            }
        )
    )
    war_inv = inspect_archive_file(war_file)

    # Without runtime logs -> class_origin_status is UNKNOWN
    no_logs = import_runtime_evidence(app_archives=[war_inv])
    assert no_logs.class_origin_status == ObservationStatus.UNKNOWN

    # With server library inventory + classloading/error logs
    srv_inv_file = tmp_path / "weblogic_server_libs.txt"
    srv_inv_file.write_text(
        "/u01/oracle/wlserver/modules/jackson-databind-2.13.4.jar\n"
        "/u01/oracle/wlserver/modules/javax.servlet-api-3.1.0.jar\n",
        encoding="utf-8",
    )
    runtime_log = tmp_path / "weblogic_java21_run.log"
    runtime_log.write_text(
        "[class,load] com.fasterxml.jackson.databind.ObjectMapper source: file:/u01/oracle/wlserver/modules/jackson-databind-2.13.4.jar\n"
        "java.lang.reflect.InaccessibleObjectException: Unable to make field private final byte[] java.lang.String.value accessible: module java.base does not opens java.lang\n"
        "javax.xml.bind.JAXBException: Implementation of JAXB-API has not been found on module path or classpath\n",
        encoding="utf-8",
    )

    rt = import_runtime_evidence(
        run_label="experiment-b-java21",
        java_version="21.0.13.1",
        weblogic_version="14.1.2.0",
        application_identity="orders.war",
        server_inventory_paths=[srv_inv_file],
        log_paths=[runtime_log],
        app_archives=[war_inv],
    )
    assert rt.class_origin_status == ObservationStatus.VERIFIED
    assert rt.observed_class_origins[0].fqcn == "com.fasterxml.jackson.databind.ObjectMapper"
    assert len(rt.server_vs_app_overlaps) == 1
    assert rt.server_vs_app_overlaps[0]["server_library"] == "jackson-databind-2.13.4.jar"
    err_cats = {e.category for e in rt.runtime_errors}
    assert "reflective_access_failure" in err_cats
    assert "class_or_provider_conflict" in err_cats
    for err_obs in rt.runtime_errors:
        assert err_obs.observed_status == ObservationStatus.VERIFIED
        assert err_obs.inferred_status == ObservationStatus.INFERRED
