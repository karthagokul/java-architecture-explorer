"""Pure-unittest tests for Maven discovery, POM inheritance, scopes, compiler config, and stdlib graph."""

from __future__ import annotations

import pathlib
import tempfile
import unittest

from java_architecture_explorer.analyzers import (
    build_configuration_inventory,
    discover_maven_project,
    parse_pom_files,
)
from java_architecture_explorer.core import (
    EvidenceSource,
    compute_directory_sha256_manifest,
)
from java_architecture_explorer.graph import (
    DeclaredDependencyGraph,
    ResolvedDependencyAnalyzer,
    SimpleDiGraph,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "maven_multi_module"
GOLDEN_TREE = REPO_ROOT / "tests" / "golden" / "m1_maven_tree_verbose.txt"


class TestMavenPomsAndGraph(unittest.TestCase):
    def test_multi_module_discovery_reactor_conditional_and_unrelated_poms(self) -> None:
        before_hashes = compute_directory_sha256_manifest(FIXTURE_ROOT)

        struct = discover_maven_project(FIXTURE_ROOT)
        self.assertEqual(
            {m.module_id for m in struct.reactor_modules},
            {
                "com.example.explorer:demo-parent",
                "com.example.explorer:core-lib",
                "com.example.explorer:web-app",
            },
        )
        self.assertEqual([m.module_id for m in struct.conditional_modules], ["com.example.explorer:weblogic-ext"])
        self.assertEqual([m.module_id for m in struct.unrelated_poms], ["org.example.external:standalone-tool"])
        self.assertTrue(
            any(
                e.parent_module_id == "com.example.explorer:demo-parent"
                and e.child_module_id == "com.example.explorer:web-app"
                for e in struct.module_edges
            )
        )

        struct_active = discover_maven_project(FIXTURE_ROOT, active_profiles=("weblogic-extra",))
        self.assertIn("com.example.explorer:weblogic-ext", [m.module_id for m in struct_active.reactor_modules])
        self.assertEqual(struct_active.conditional_modules, ())
        self.assertEqual(compute_directory_sha256_manifest(FIXTURE_ROOT), before_hashes)

    def test_discovery_handles_cycles_missing_poms_duplicates_and_invalid_xml(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            (tmp / "pom.xml").write_text(
                "<project><groupId>g</groupId><artifactId>root</artifactId><version>1</version>"
                "<packaging>pom</packaging><modules><module>mod-b</module><module>mod-b</module>"
                "<module>missing-mod</module><module>bad-xml</module></modules></project>",
                encoding="utf-8",
            )
            (tmp / "mod-b").mkdir()
            (tmp / "mod-b" / "pom.xml").write_text(
                "<project><groupId>g</groupId><artifactId>mod-b</artifactId><version>1</version>"
                "<packaging>pom</packaging><modules><module>..</module></modules></project>",
                encoding="utf-8",
            )
            (tmp / "bad-xml").mkdir()
            (tmp / "bad-xml" / "pom.xml").write_text("<project><broken>", encoding="utf-8")

            struct = discover_maven_project(tmp)
            self.assertTrue(any("Cyclic module reference" in d for d in struct.diagnostics))
            self.assertTrue(any("Declared module POM not found" in d for d in struct.diagnostics))
            self.assertTrue(any("Duplicate module path" in d for d in struct.diagnostics))
            self.assertTrue(any("Invalid POM" in d for d in struct.diagnostics))

    def test_parent_pom_boms_scopes_unresolved_properties_and_declared_graph(self) -> None:
        struct = discover_maven_project(FIXTURE_ROOT)
        all_poms = [pathlib.Path(m.pom_path) for m in struct.all_modules()]
        parsed = parse_pom_files(all_poms, FIXTURE_ROOT)

        parent = parsed["com.example.explorer:demo-parent"]
        core = parsed["com.example.explorer:core-lib"]
        web = parsed["com.example.explorer:web-app"]
        standalone = parsed["org.example.external:standalone-tool"]

        self.assertEqual([b.ga for b in parent.bom_imports], ["org.springframework:spring-framework-bom"])
        self.assertEqual([d.ga for d in parent.dependency_management], ["commons-io:commons-io"])
        self.assertEqual(parent.dependencies, ())

        self.assertTrue(core.parent_resolved_locally)
        self.assertEqual(core.group_id, "com.example.explorer")
        self.assertEqual(core.version, "1.2.0")

        core_deps = {d.ga: d for d in core.dependencies}
        self.assertEqual(core_deps["commons-io:commons-io"].effective_known_version, "2.11.0")
        self.assertEqual(core_deps["commons-io:commons-io"].version_source, "managed_local")
        self.assertEqual(core_deps["com.fasterxml.jackson.core:jackson-databind"].effective_known_version, "2.15.2")
        self.assertEqual(
            core_deps["com.fasterxml.jackson.core:jackson-databind"].exclusions,
            ("commons-logging:commons-logging",),
        )
        self.assertEqual(core_deps["org.example:unmanaged-lib"].version_source, "unresolved")
        self.assertIn("${external.unknown.ver}", core_deps["org.example:unmanaged-lib"].unresolved_expressions)
        self.assertTrue(standalone.external_parent)

        # Verify all 4 standard Maven scopes (compile, runtime, provided, test)
        with tempfile.TemporaryDirectory() as td:
            sp = pathlib.Path(td) / "pom.xml"
            sp.write_text(
                "<project><groupId>g</groupId><artifactId>scopes</artifactId><version>1</version>"
                "<dependencies>"
                "<dependency><groupId>a</groupId><artifactId>c-lib</artifactId><version>1</version><scope>compile</scope></dependency>"
                "<dependency><groupId>a</groupId><artifactId>r-lib</artifactId><version>1</version><scope>runtime</scope></dependency>"
                "<dependency><groupId>a</groupId><artifactId>p-lib</artifactId><version>1</version><scope>provided</scope></dependency>"
                "<dependency><groupId>a</groupId><artifactId>t-lib</artifactId><version>1</version><scope>test</scope></dependency>"
                "</dependencies></project>",
                encoding="utf-8",
            )
            p_scopes = parse_pom_files([sp], sp.parent)["g:scopes"]
            by_art = {d.artifact_id: d.scope for d in p_scopes.dependencies}
            self.assertEqual(by_art, {"c-lib": "compile", "r-lib": "runtime", "p-lib": "provided", "t-lib": "test"})

        # Declared dependency graph (pure stdlib SimpleDiGraph)
        dep_graph = DeclaredDependencyGraph.from_parsed_poms(
            {k: v for k, v in parsed.items() if k != "org.example.external:standalone-tool"},
            project_structure=struct,
        )
        web_direct = {d["target"]: d for d in dep_graph.direct_dependencies("com.example.explorer:web-app")}
        self.assertEqual(web_direct["com.example.explorer:core-lib"]["edge_type"], "internal_module")
        self.assertEqual(web_direct["javax.servlet:javax.servlet-api"]["scope"], "provided")
        self.assertTrue(web_direct["org.slf4j:slf4j-api"]["optional"])

        path_res = dep_graph.all_available_paths("commons-io:commons-io")
        self.assertIn(
            ("com.example.explorer:web-app", "com.example.explorer:core-lib", "commons-io:commons-io"),
            path_res.paths,
        )
        self.assertFalse(path_res.is_exhaustive)
        self.assertEqual(path_res.source, EvidenceSource.DECLARED)

        mod_only = dep_graph.module_only_elements()
        self.assertTrue(all(n["data"]["node_type"] == "module" for n in mod_only["nodes"]))

    def test_compiler_source_target_release_and_conflict_mediation(self) -> None:
        tree_text = GOLDEN_TREE.read_text(encoding="utf-8")
        analyzer = ResolvedDependencyAnalyzer.from_maven_tree_output(tree_text)
        io_rep = analyzer.analyze_library("commons-io:commons-io")
        self.assertEqual(io_rep.resolved_versions, ("2.11.0",))
        self.assertEqual(io_rep.conflicting_versions, ("2.6",))
        self.assertTrue(io_rep.has_conflict)
        self.assertIn(
            ("com.example.explorer:web-app", "com.example.explorer:core-lib", "commons-io:commons-io"),
            io_rep.transitive_paths,
        )

        struct = discover_maven_project(FIXTURE_ROOT)
        parsed = parse_pom_files([pathlib.Path(m.pom_path) for m in struct.reactor_modules], FIXTURE_ROOT)
        epom_xml = (
            "<projects><project><groupId>com.example.explorer</groupId><artifactId>web-app</artifactId>"
            "<properties><maven.compiler.release>21</maven.compiler.release></properties></project></projects>"
        )
        inv = build_configuration_inventory(parsed, effective_pom_xml=epom_xml, active_profiles=("dev",))
        self.assertEqual(inv["com.example.explorer:demo-parent"].declared_compiler.source, "1.8")
        self.assertEqual(inv["com.example.explorer:demo-parent"].declared_compiler.target, "1.8")
        self.assertEqual(inv["com.example.explorer:web-app"].effective_compiler.release, "21")

    def test_simple_digraph_cycle_safe_paths(self) -> None:
        g = SimpleDiGraph()
        g.add_edge("A", "B")
        g.add_edge("B", "C")
        g.add_edge("C", "A")
        g.add_edge("B", "D")
        paths = list(g.all_simple_paths("A", "D", cutoff=5))
        self.assertEqual(paths, [("A", "B", "D")])


if __name__ == "__main__":
    unittest.main()
