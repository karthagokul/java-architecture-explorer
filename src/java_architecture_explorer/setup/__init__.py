"""Toolchain discovery, approved acquisition, environment verification, and profile management."""

from java_architecture_explorer.setup.catalog import (
    SUPPORTED_CATALOG,
    ToolchainArtifact,
    find_catalog_artifact,
    get_catalog_for_platform,
    manual_installation_instructions,
)
from java_architecture_explorer.setup.config_store import (
    AppConfig,
    ConfigStoreError,
    ProfileConfigStore,
    ToolchainProfile,
)
from java_architecture_explorer.setup.environment import (
    EnvironmentReadiness,
    ImportCheckResult,
    evaluate_environment,
)
from java_architecture_explorer.setup.installer import (
    ArchiveSafetyError,
    InstallConsentRequest,
    InstallResult,
    ToolchainInstaller,
    compute_checksum,
    parse_checksum_file,
    safe_extract_archive,
    verify_archive_checksum,
)
from java_architecture_explorer.setup.manager import ToolchainManager
from java_architecture_explorer.setup.paths import AppStoragePaths, resolve_app_storage_paths
from java_architecture_explorer.setup.profiles import (
    ProfileExecutionContext,
    ProfileSwitchManager,
    RuntimeVersionDistinction,
)
from java_architecture_explorer.setup.toolchains import (
    DiscoveryReport,
    JavaInstallation,
    MavenInstallation,
    ToolchainCompatibilityResult,
    build_isolated_toolchain_env,
    discover_project_maven_wrappers,
    discover_toolchains,
    minimum_java_for_maven,
    parse_java_major_version,
    parse_java_version_output,
    parse_javac_version_output,
    parse_maven_version_output,
    validate_java_installation,
    validate_maven_installation,
    validate_toolchain_combination,
)

__all__ = [
    "AppConfig",
    "AppStoragePaths",
    "ConfigStoreError",
    "DiscoveryReport",
    "EnvironmentReadiness",
    "ImportCheckResult",
    "JavaInstallation",
    "MavenInstallation",
    "ProfileConfigStore",
    "ToolchainCompatibilityResult",
    "ToolchainManager",
    "ToolchainProfile",
    "build_isolated_toolchain_env",
    "discover_project_maven_wrappers",
    "discover_toolchains",
    "evaluate_environment",
    "minimum_java_for_maven",
    "parse_java_major_version",
    "parse_java_version_output",
    "parse_javac_version_output",
    "parse_maven_version_output",
    "resolve_app_storage_paths",
    "validate_java_installation",
    "validate_maven_installation",
    "validate_toolchain_combination",
]
