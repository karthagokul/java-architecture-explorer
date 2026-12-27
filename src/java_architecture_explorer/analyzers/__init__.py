"""Static POM/source, Maven, archive/bytecode, JDK, WebLogic, and runtime analyzers."""

from java_architecture_explorer.analyzers.archive_inspector import (
    ArchiveInventory,
    ClassEntryRecord,
    JAVA_MAJOR_VERSION_MAP,
    compare_packaged_vs_declared,
    discover_project_artifacts,
    inspect_archive_file,
    parse_class_header,
)
from java_architecture_explorer.analyzers.build_config import (
    CompilerSettings,
    ModuleBuildInventory,
    build_configuration_inventory,
)
from java_architecture_explorer.analyzers.bytecode_inspector import (
    BytecodeSummary,
    DuplicateClassFinding,
    analyze_bytecode_and_duplicates,
)
from java_architecture_explorer.analyzers.integration_scanner import (
    IntegrationFinding,
    discover_integration_technologies,
)
from java_architecture_explorer.analyzers.java_source_scanner import (
    JavaSourceAnalysis,
    JavaSourceUnit,
    PackageReferenceEdge,
    scan_java_sources,
    strip_java_comments_and_strings,
)
from java_architecture_explorer.analyzers.java_version_workflow import (
    JavaVersionInspectionReport,
    run_java_version_inspection,
)
from java_architecture_explorer.analyzers.jdk_compat import (
    JdkCompatibilityFinding,
    JdkCompatibilityResult,
    JdkToolCapabilities,
    discover_jdk_capabilities,
    parse_jdeprscan_output,
    parse_jdeps_output,
    run_jdk_compatibility_analysis,
)
from java_architecture_explorer.analyzers.maven_resolver import (
    MAVEN_NON_SANDBOX_WARNING,
    MavenResolutionResult,
    run_maven_resolution,
)
from java_architecture_explorer.analyzers.pom_parser import (
    DeclaredDependency,
    DeclaredPlugin,
    DeclaredProfile,
    MavenCoordinate,
    ParsedPom,
    PluginExecution,
    parse_pom_files,
)
from java_architecture_explorer.analyzers.project_discovery import (
    DiscoveredModule,
    ModuleEdge,
    ProjectStructure,
    discover_maven_project,
)
from java_architecture_explorer.analyzers.runtime_importer import (
    ObservedClassOrigin,
    RuntimeErrorObservation,
    RuntimeEvidenceReport,
    import_runtime_evidence,
)
from java_architecture_explorer.analyzers.weblogic_inspector import (
    WebLogicInspectionResult,
    inspect_weblogic_descriptors,
)

__all__ = [
    "CompilerSettings",
    "DeclaredDependency",
    "DeclaredPlugin",
    "DeclaredProfile",
    "DiscoveredModule",
    "MAVEN_NON_SANDBOX_WARNING",
    "MavenCoordinate",
    "MavenResolutionResult",
    "ModuleBuildInventory",
    "ModuleEdge",
    "ParsedPom",
    "PluginExecution",
    "ProjectStructure",
    "build_configuration_inventory",
    "discover_maven_project",
    "parse_pom_files",
    "run_maven_resolution",
]
