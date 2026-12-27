"""Integration and unit tests for Milestone M1 (T08-T14 Maven explorer)."""

from __future__ import annotations

import pathlib

import pytest

from java_architecture_explorer.analyzers import (
    MAVEN_NON_SANDBOX_WARNING,
    build_configuration_inventory,
    discover_maven_project,
    parse_pom_files,
    run_maven_resolution,
)
from java_architecture_explorer.core import (
    ConsentGate,
    ConsentRequiredError,
    EvidenceSource,
    ObservationStatus,
    compute_directory_sha256_manifest,
)
from java_architecture_explorer.graph import (
    DeclaredDependencyGraph,
    ResolvedDependencyAnalyzer,
)
from java_architecture_explorer.setup import (
    ProfileSwitchManager,
    ToolchainManager,
    resolve_app_storage_paths,
)
from tests.unit.test_t03_toolchains import _create_fake_java, _write_exec_script

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"
GOLDEN_TREE = REPO_ROOT / "tests" / "golden" / "m1_maven_tree_verbose.txt"


def test_t08_project_discovery_separates_reactor_conditional_and_unrelated_poms() -> None:
    before_hashes = compute_directory_sha256_manifest(FIXTURE_ROOT)

    # Without active profile: weblogic-ext is conditional, standalone-tool is unrelated
    struct = discover_maven_project(FIXTURE_ROOT)
    reactor_ids = [m.module_id for m in struct.reactor_modules]
    cond_ids = [m.module_id for m in struct.conditional_modules]
    unrelated_ids = [m.module_id for m in struct.unrelated_poms]

    assert set(reactor_ids) == {
        "com.example.explorer:demo-parent",
        "com.example.explorer:core-lib",
        "com.example.explorer:web-app",
    }
    assert cond_ids == ["com.example.explorer:weblogic-ext"]
    assert unrelated_ids == ["org.example.external:standalone-tool"]
    assert any(
        e.parent_module_id == "com.example.explorer:demo-parent"
        and e.child_module_id == "com.example.explorer:web-app"
        for e in struct.module_edges
    )

    # With active profile 'weblogic-extra': weblogic-ext joins reactor
    struct_active = discover_maven_project(FIXTURE_ROOT, active_profiles=("weblogic-extra",))
    assert "com.example.explorer:weblogic-ext" in [m.module_id for m in struct_active.reactor_modules]
    assert struct_active.conditional_modules == ()

    # Fixture repository strictly untouched
    assert compute_directory_sha256_manifest(FIXTURE_ROOT) == before_hashes


def test_t08_handles_cycles_missing_poms_duplicates_and_invalid_xml_safely(
    tmp_path: pathlib.Path,
) -> None:
    # Module A references B, missing-mod, duplicate B, invalid-xml, and B references ../ (cycle)
    (tmp_path / "pom.xml").write_text(
        "<project><groupId>g</groupId><artifactId>root</artifactId><version>1</version>"
        "<packaging>pom</packaging><modules><module>mod-b</module><module>mod-b</module>"
        "<module>missing-mod</module><module>bad-xml</module></modules></project>",
        encoding="utf-8",
    )
    (tmp_path / "mod-b").mkdir()
    (tmp_path / "mod-b" / "pom.xml").write_text(
        "<project><groupId>g</groupId><artifactId>mod-b</artifactId><version>1</version>"
        "<packaging>pom</packaging><modules><module>..</module></modules></project>",
        encoding="utf-8",
    )
    (tmp_path / "bad-xml").mkdir()
    (tmp_path / "bad-xml" / "pom.xml").write_text("<project><broken>", encoding="utf-8")

    struct = discover_maven_project(tmp_path)
    assert any("Cyclic module reference" in d for d in struct.diagnostics)
    assert any("Declared module POM not found" in d for d in struct.diagnostics)
    assert any("Duplicate module path" in d for d in struct.diagnostics)
    assert any("Invalid POM" in d for d in struct.diagnostics)


def test_t09_and_t10_pom_inheritance_boms_unresolved_and_declared_graph() -> None:
    struct = discover_maven_project(FIXTURE_ROOT)
    all_poms = [pathlib.Path(m.pom_path) for m in struct.all_modules()]
    parsed = parse_pom_files(all_poms, FIXTURE_ROOT)

    parent = parsed["com.example.explorer:demo-parent"]
    core = parsed["com.example.explorer:core-lib"]
    web = parsed["com.example.explorer:web-app"]
    standalone = parsed["org.example.external:standalone-tool"]

    # BOM import separated from regular dependencyManagement
    assert [b.ga for b in parent.bom_imports] == ["org.springframework:spring-framework-bom"]
    assert [d.ga for d in parent.dependency_management] == ["commons-io:commons-io"]
    assert parent.dependencies == ()

    # Inheritance, managed version, property interpolation, exclusions, and unresolved expression
    assert core.parent_resolved_locally is True
    assert core.group_id == "com.example.explorer"
    assert core.version == "1.2.0"

    core_deps = {d.ga: d for d in core.dependencies}
    assert core_deps["commons-io:commons-io"].effective_known_version == "2.11.0"
    assert core_deps["commons-io:commons-io"].version_source == "managed_local"
    assert core_deps["com.fasterxml.jackson.core:jackson-databind"].effective_known_version == "2.15.2"
    assert core_deps["com.fasterxml.jackson.core:jackson-databind"].exclusions == (
        "commons-logging:commons-logging",
    )
    assert core_deps["org.example:unmanaged-lib"].version_source == "unresolved"
    assert "${external.unknown.ver}" in core_deps["org.example:unmanaged-lib"].unresolved_expressions

    # External parent flagged explicitly
    assert standalone.external_parent is True
    assert any("External parent POM" in u for u in standalone.unresolved_items)

    # Profile property override when profile is active
    parsed_wl = parse_pom_files(all_poms, FIXTURE_ROOT, active_profiles=("weblogic-extra",))
    assert parsed_wl["com.example.explorer:core-lib"].effective_properties["maven.compiler.target"] == "21"

    # T10 Declared dependency graph
    dep_graph = DeclaredDependencyGraph.from_parsed_poms(
        {k: v for k, v in parsed.items() if k != "org.example.external:standalone-tool"}
    )
    web_direct = {d["target"]: d for d in dep_graph.direct_dependencies("com.example.explorer:web-app")}
    assert web_direct["com.example.explorer:core-lib"]["edge_type"] == "internal_module"
    assert web_direct["javax.servlet:javax.servlet-api"]["edge_type"] == "external_declared"
    assert web_direct["javax.servlet:javax.servlet-api"]["scope"] == "provided"
    assert web_direct["org.slf4j:slf4j-api"]["optional"] is True

    # Reverse refs and path across internal modules (non-exhaustive disclaimer explicit)
    rev = dep_graph.reverse_references("commons-io:commons-io")
    assert [r["source"] for r in rev] == ["com.example.explorer:core-lib"]

    path_res = dep_graph.all_available_paths("commons-io:commons-io")
    assert ("com.example.explorer:web-app", "com.example.explorer:core-lib", "commons-io:commons-io") in path_res.paths
    assert path_res.is_exhaustive is False
    assert path_res.source == EvidenceSource.DECLARED


def test_t11_maven_resolver_consent_offline_failure_and_temp_workspace(
    tmp_path: pathlib.Path,
) -> None:
    before_hashes = compute_directory_sha256_manifest(FIXTURE_ROOT)
    paths = resolve_app_storage_paths(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    jdk21 = _create_fake_java(tmp_path / "jdk21", "21.0.5")
    golden_text = GOLDEN_TREE.read_text(encoding="utf-8")

    # Fake Maven that succeeds on -version and tree/effective-pom, or fails on a failure flag
    mvn_ok_home = tmp_path / "mvn_ok"
    golden_path = tmp_path / "golden_tree.txt"
    golden_path.write_text(golden_text, encoding="utf-8")
    epom_src = tmp_path / "epom_template.xml"
    epom_src.write_text(
        "<projects><project><groupId>com.example.explorer</groupId><artifactId>web-app</artifactId>"
        "<properties><maven.compiler.release>21</maven.compiler.release></properties></project></projects>",
        encoding="utf-8",
    )

    helper_py = tmp_path / "fake_mvn.py"
    helper_py.write_text(
        f"import pathlib, shutil, sys\n"
        f"args = sys.argv[1:]\n"
        f"if args and args[0] == '-version':\n"
        f"    print('Apache Maven 3.9.9 (fake)')\n"
        f"    print(r'Maven home: {mvn_ok_home}')\n"
        f"    print(r'Java version: 21.0.5, vendor: Eclipse Adoptium, runtime: {jdk21}')\n"
        f"    raise SystemExit(0)\n"
        f"if any('effective-pom' in a for a in args):\n"
        f"    out_arg = next((a.split('=', 1)[1] for a in args if a.startswith('-Doutput=')), '.jae_effective_pom.xml')\n"
        f"    shutil.copy2(r'{epom_src}', out_arg)\n"
        f"    raise SystemExit(0)\n"
        f"print(pathlib.Path(r'{golden_path}').read_text(encoding='utf-8'))\n",
        encoding="utf-8",
    )
    import sys as _sys

    _write_exec_script(
        mvn_ok_home / "bin" / "mvn",
        win_body=f'@echo off\r\n"{_sys.executable}" "{helper_py}" %*\r\nexit /b %errorlevel%\r\n',
        posix_body=f'"{_sys.executable}" "{helper_py}" "$@"\nexit $?\n',
    )

    mgr = ToolchainManager(storage_paths=paths)
    switcher = ProfileSwitchManager(mgr)
    switcher.configure_profile(
        name="Java 21",
        target_java_major=21,
        java_home=jdk21,
        maven_path=mvn_ok_home,
        set_active=True,
    )
    ctx = switcher.switch_active_profile("Java 21", run_live_maven_check=True)

    # 1. Blocked without consent
    with pytest.raises(ConsentRequiredError):
        run_maven_resolution(
            FIXTURE_ROOT, ctx, ConsentGate(tool_name="mvn", approved=False), storage_paths=paths
        )

    # 2. Approved offline run in temp workspace succeeds and keeps fixture untouched
    res_ok = run_maven_resolution(
        FIXTURE_ROOT,
        ctx,
        ConsentGate(tool_name="mvn", approved=True),
        allow_online=False,
        use_temp_workspace=True,
        storage_paths=paths,
    )
    assert res_ok.status == ObservationStatus.VERIFIED
    assert res_ok.offline_mode is True
    assert res_ok.used_temp_workspace is True
    assert MAVEN_NON_SANDBOX_WARNING in res_ok.diagnostics
    assert "-o" in res_ok.commands_executed[0]
    assert "commons-io:commons-io:jar:2.11.0" in res_ok.dependency_tree_raw
    assert "<maven.compiler.release>21</maven.compiler.release>" in res_ok.effective_pom_raw
    assert compute_directory_sha256_manifest(FIXTURE_ROOT) == before_hashes

    # 3. Offline resolution failure (missing cache) never retries online
    mvn_fail_home = tmp_path / "mvn_fail"
    fail_py = tmp_path / "fake_mvn_fail.py"
    fail_py.write_text(
        f"import sys\n"
        f"if sys.argv[1:2] == ['-version']:\n"
        f"    print('Apache Maven 3.9.9 (fake)')\n"
        f"    print(r'Maven home: {mvn_fail_home}')\n"
        f"    print(r'Java version: 21.0.5, vendor: Eclipse Adoptium, runtime: {jdk21}')\n"
        f"    raise SystemExit(0)\n"
        f"print('[ERROR] Cannot access central in offline mode')\n"
        f"raise SystemExit(1)\n",
        encoding="utf-8",
    )
    _write_exec_script(
        mvn_fail_home / "bin" / "mvn",
        win_body=f'@echo off\r\n"{_sys.executable}" "{fail_py}" %*\r\nexit /b %errorlevel%\r\n',
        posix_body=f'"{_sys.executable}" "{fail_py}" "$@"\nexit $?\n',
    )
    switcher.configure_profile(
        name="Java 21 Fail",
        target_java_major=21,
        java_home=jdk21,
        maven_path=mvn_fail_home,
    )
    ctx_fail = switcher.switch_active_profile("Java 21 Fail", run_live_maven_check=True)
    res_fail = run_maven_resolution(
        FIXTURE_ROOT,
        ctx_fail,
        ConsentGate(tool_name="mvn", approved=True),
        allow_online=False,
        storage_paths=paths,
    )
    assert res_fail.status == ObservationStatus.FAILED
    assert len(res_fail.commands_executed) == 1  # Never silently retried online!
    assert any("did NOT retry online" in d for d in res_fail.diagnostics)


def test_t12_and_t13_transitive_paths_conflicts_and_build_config_inventory() -> None:
    tree_text = GOLDEN_TREE.read_text(encoding="utf-8")
    analyzer = ResolvedDependencyAnalyzer.from_maven_tree_output(tree_text)

    # Transitive paths + conflict mediation on commons-io
    io_report = analyzer.analyze_library("commons-io:commons-io")
    assert io_report.resolved_versions == ("2.11.0",)
    assert io_report.conflicting_versions == ("2.6",)
    assert io_report.managed_from_versions == ("2.6",)
    assert io_report.has_conflict is True
    assert io_report.verbose_evidence_present is True
    assert ("com.example.explorer:core-lib", "commons-io:commons-io") in io_report.direct_paths
    assert (
        "com.example.explorer:web-app",
        "com.example.explorer:core-lib",
        "commons-io:commons-io",
    ) in io_report.transitive_paths

    # Optional & provided flags preserved
    slf4j = analyzer.analyze_library("org.slf4j:slf4j-api")
    assert True in slf4j.optional_flags
    servlet = analyzer.analyze_library("javax.servlet:javax.servlet-api")
    assert servlet.scopes == ("provided",)

    # Non-verbose tree explicitly warns about missing omission details
    non_verbose = ResolvedDependencyAnalyzer.from_maven_tree_output(
        "[INFO] com.example:app:jar:1.0\n[INFO] \\- commons-io:commons-io:jar:2.11.0:compile\n"
    )
    nv_rep = non_verbose.analyze_library("commons-io:commons-io")
    assert nv_rep.verbose_evidence_present is False
    assert any("-Dverbose" in lim for lim in nv_rep.limitations)

    # T13 Build configuration inventory (declared vs effective)
    struct = discover_maven_project(FIXTURE_ROOT)
    parsed = parse_pom_files([pathlib.Path(m.pom_path) for m in struct.reactor_modules], FIXTURE_ROOT)
    epom_xml = (
        "<projects><project><groupId>com.example.explorer</groupId><artifactId>web-app</artifactId>"
        "<properties><maven.compiler.release>21</maven.compiler.release></properties></project></projects>"
    )
    inv = build_configuration_inventory(parsed, effective_pom_xml=epom_xml, active_profiles=("dev",))

    parent_inv = inv["com.example.explorer:demo-parent"]
    assert parent_inv.declared_compiler.source == "1.8"
    assert parent_inv.declared_compiler.target == "1.8"
    assert [p.artifact_id for p in parent_inv.build_plugins] == ["maven-checkstyle-plugin"]
    assert [p.artifact_id for p in parent_inv.managed_plugins] == ["maven-compiler-plugin"]
    assert parent_inv.plugin_dependencies[0]["dependency"] == "com.example.plugins:style-rules"

    web_inv = inv["com.example.explorer:web-app"]
    assert web_inv.effective_compiler is not None
    assert web_inv.effective_compiler.release == "21"
    assert web_inv.dependency_scope_counts["provided"] == 1
    assert web_inv.dependency_scope_counts["compile"] == 2
