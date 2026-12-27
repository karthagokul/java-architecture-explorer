"""High-level toolchain manager combining discovery, validation, and profile persistence."""

from __future__ import annotations

from pathlib import Path

from java_architecture_explorer.setup.config_store import (
    AppConfig,
    ProfileConfigStore,
    ToolchainProfile,
)
from java_architecture_explorer.setup.paths import AppStoragePaths, resolve_app_storage_paths
from java_architecture_explorer.setup.toolchains import (
    DiscoveryReport,
    JavaInstallation,
    MavenInstallation,
    ToolchainCompatibilityResult,
    discover_toolchains,
    validate_java_installation,
    validate_maven_installation,
    validate_toolchain_combination,
)


class ToolchainManager:
    """Coordinates toolchain discovery, validation, manual registration, and profile store."""

    def __init__(
        self,
        storage_paths: AppStoragePaths | None = None,
        env: dict[str, str] | None = None,
        system_name: str | None = None,
    ) -> None:
        self.paths = storage_paths or resolve_app_storage_paths(system_name=system_name, env=env)
        self.store = ProfileConfigStore(self.paths)
        self._env = env
        self._system_name = system_name

    def load_config(self) -> AppConfig:
        """Load persisted machine-local profile configuration."""
        return self.store.load()

    def discover(
        self,
        project_root: Path | None = None,
        extra_search_dirs: tuple[str | Path, ...] | list[str | Path] = (),
        include_standard_locations: bool = True,
    ) -> DiscoveryReport:
        """Discover all Java/Maven candidates across explicit settings, env, PATH, configured dirs, OS, and app tools."""
        cfg = self.store.load()
        explicit_java: list[str] = list(cfg.manual_java_paths)
        explicit_maven: list[str] = list(cfg.manual_maven_paths)

        for profile in cfg.profiles.values():
            if profile.java_home:
                explicit_java.append(profile.java_home)
            if profile.maven_path:
                explicit_maven.append(profile.maven_path)

        combined_search_dirs: list[str | Path] = [*cfg.extra_discovery_dirs, *extra_search_dirs]

        return discover_toolchains(
            explicit_java_paths=explicit_java,
            explicit_maven_paths=explicit_maven,
            app_tools_dir=self.paths.tools_dir,
            extra_search_dirs=combined_search_dirs,
            project_root=project_root,
            env=self._env,
            include_standard_locations=include_standard_locations,
            system_name=self._system_name,
        )

    def add_discovery_dir(self, directory: str | Path) -> AppConfig:
        """Persist an additional bounded discovery directory in per-user config."""
        return self.store.register_discovery_dir(directory)

    def select_manual_java(self, path: str | Path, persist: bool = True) -> JavaInstallation:
        """Validate a user-selected Java/JDK folder or executable and optionally persist it."""
        result = validate_java_installation(
            path, source="manual", system_name=self._system_name
        )
        if result.valid and persist:
            self.store.register_manual_java(result.home_dir)
        return result

    def select_manual_maven(
        self,
        path: str | Path,
        persist: bool = True,
        java_home_for_probe: str | Path | None = None,
        allow_execute_wrapper: bool = False,
    ) -> MavenInstallation:
        """Validate a user-selected Maven folder/executable (or wrapper without execution)."""
        result = validate_maven_installation(
            path,
            source="manual",
            java_home_for_probe=java_home_for_probe,
            allow_execute_wrapper=allow_execute_wrapper,
            system_name=self._system_name,
        )
        if result.valid and persist:
            target_to_save = result.mvn_executable if result.is_wrapper else (result.home_dir or result.mvn_executable)
            self.store.register_manual_maven(target_to_save)
        return result

    def save_profile(
        self,
        profile: ToolchainProfile,
        set_active: bool = False,
    ) -> AppConfig:
        """Persist a named analysis profile in the per-user configuration store."""
        return self.store.upsert_profile(profile, set_active=set_active)

    def validate_profile(
        self,
        profile: ToolchainProfile,
        run_live_maven_check: bool = True,
    ) -> ToolchainCompatibilityResult:
        """Validate a profile's Java/Maven executables and return effective paths + diagnostics."""
        java_info: JavaInstallation | None = None
        if profile.java_home:
            java_info = validate_java_installation(
                profile.java_home, source="explicit", system_name=self._system_name
            )

        maven_info: MavenInstallation | None = None
        if profile.maven_path:
            maven_info = validate_maven_installation(
                profile.maven_path,
                source="explicit",
                java_home_for_probe=(java_info.home_dir if (java_info and java_info.valid) else None),
                allow_execute_wrapper=profile.allow_project_wrapper,
                system_name=self._system_name,
            )

        return validate_toolchain_combination(
            java=java_info,
            maven=maven_info,
            profile_target_java_major=profile.target_java_major,
            run_live_maven_check=run_live_maven_check,
            allow_execute_wrapper=profile.allow_project_wrapper,
            system_name=self._system_name,
        )

    def validate_named_profile(
        self,
        profile_name: str,
        run_live_maven_check: bool = True,
    ) -> ToolchainCompatibilityResult:
        """Load and validate a persisted profile by name."""
        cfg = self.store.load()
        if profile_name not in cfg.profiles:
            return ToolchainCompatibilityResult(
                compatible=False,
                java=None,
                maven=None,
                effective_java_executable=None,
                effective_javac_executable=None,
                effective_mvn_executable=None,
                effective_maven_java_version=None,
                effective_maven_java_major=None,
                errors=(f"Profile '{profile_name}' does not exist in '{self.paths.config_file}'.",),
            )
        return self.validate_profile(
            cfg.profiles[profile_name], run_live_maven_check=run_live_maven_check
        )

    @staticmethod
    def format_effective_executables(
        profile_name: str, result: ToolchainCompatibilityResult
    ) -> str:
        """Render the effective executable paths, Maven JVM runtime, and diagnostics before analysis."""
        if result.compatible and result.verified_for_execution:
            status = "COMPATIBLE (VERIFIED)"
        elif result.compatible:
            status = "UNVERIFIED (APPROVAL REQUIRED)"
        else:
            status = "INCOMPATIBLE"
        lines = [
            f"Profile '{profile_name}' [{status}]:",
            f"  Effective java  : {result.effective_java_executable or 'UNAVAILABLE'}",
            f"  Effective javac : {result.effective_javac_executable or 'UNAVAILABLE'}",
            f"  Effective mvn   : {result.effective_mvn_executable or 'UNAVAILABLE'}",
            f"  Maven JVM       : {result.effective_maven_java_version or 'UNKNOWN'}",
            f"  Maven runtime   : {result.effective_maven_java_home or 'UNKNOWN'}",
        ]
        for warning in result.warnings:
            lines.append(f"  [WARN] {warning}")
        for error in result.errors:
            lines.append(f"  [ERROR] {error}")
        return "\n".join(lines)
