"""Switchable Java/Maven analysis profiles with isolated subprocess environments (T05)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from java_architecture_explorer.setup.config_store import ToolchainProfile
from java_architecture_explorer.setup.manager import ToolchainManager
from java_architecture_explorer.setup.toolchains import (
    ToolchainCompatibilityResult,
    build_isolated_toolchain_env,
)


@dataclasses.dataclass(frozen=True)
class RuntimeVersionDistinction:
    """Explicit separation between Maven JVM, compiler configuration, and observed bytecode (T05)."""

    maven_jvm_version: str | None
    maven_jvm_major: int | None
    maven_jvm_runtime_path: str | None
    compiler_source: str | None = None
    compiler_target: str | None = None
    compiler_release: str | None = None
    observed_bytecode_majors: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "maven_jvm_version": self.maven_jvm_version,
            "maven_jvm_major": self.maven_jvm_major,
            "maven_jvm_runtime_path": self.maven_jvm_runtime_path,
            "compiler_source": self.compiler_source,
            "compiler_target": self.compiler_target,
            "compiler_release": self.compiler_release,
            "observed_bytecode_majors": list(self.observed_bytecode_majors),
        }


@dataclasses.dataclass(frozen=True)
class ProfileExecutionContext:
    """Validated isolated subprocess environment and Maven CLI options for a selected profile."""

    profile: ToolchainProfile
    validation: ToolchainCompatibilityResult
    subprocess_env: dict[str, str]
    maven_base_args: tuple[str, ...]
    runtime_distinction: RuntimeVersionDistinction

    @property
    def ready_for_maven(self) -> bool:
        return self.validation.compatible and self.validation.verified_for_execution

    @property
    def ready_for_jdk_tools(self) -> bool:
        return self.validation.java is not None and self.validation.java.valid


class ProfileSwitchManager:
    """Manages switching between independent Java 8 / Java 21 profiles without global mutations."""

    def __init__(self, toolchain_manager: ToolchainManager) -> None:
        self.manager = toolchain_manager

    def list_profiles(self) -> dict[str, ToolchainProfile]:
        return dict(self.manager.load_config().profiles)

    def get_active_profile_name(self) -> str | None:
        return self.manager.load_config().active_profile

    def configure_profile(
        self,
        *,
        name: str,
        target_java_major: int | None,
        java_home: str | Path | None,
        maven_path: str | Path | None,
        maven_settings_file: str | Path | None = None,
        maven_local_repo: str | Path | None = None,
        active_maven_profiles: tuple[str, ...] = (),
        allow_project_wrapper: bool = False,
        set_active: bool = False,
    ) -> ToolchainProfile:
        """Create or update a named profile with independent paths and Maven settings."""
        profile = ToolchainProfile(
            name=name,
            target_java_major=target_java_major,
            java_home=str(Path(java_home).expanduser()) if java_home else None,
            maven_path=str(Path(maven_path).expanduser()) if maven_path else None,
            maven_settings_file=(
                str(Path(maven_settings_file).expanduser()) if maven_settings_file else None
            ),
            maven_local_repo=(
                str(Path(maven_local_repo).expanduser()) if maven_local_repo else None
            ),
            active_maven_profiles=tuple(p.strip() for p in active_maven_profiles if p.strip()),
            allow_project_wrapper=allow_project_wrapper,
        )
        self.manager.save_profile(profile, set_active=set_active)
        return profile

    def switch_active_profile(
        self,
        profile_name: str,
        *,
        run_live_maven_check: bool = True,
    ) -> ProfileExecutionContext:
        """Switch active profile in machine-local config and return its isolated execution context."""
        cfg = self.manager.load_config()
        if profile_name not in cfg.profiles:
            raise KeyError(f"Profile '{profile_name}' does not exist.")
        profile = cfg.profiles[profile_name]
        self.manager.save_profile(profile, set_active=True)
        return self.build_execution_context(
            profile, run_live_maven_check=run_live_maven_check
        )

    def build_execution_context(
        self,
        profile: ToolchainProfile,
        *,
        run_live_maven_check: bool = True,
        base_env: dict[str, str] | None = None,
    ) -> ProfileExecutionContext:
        """Validate a profile and build its isolated subprocess environment and Maven arguments.

        Never modifies os.environ or global machine configuration.
        """
        validation = self.manager.validate_profile(
            profile, run_live_maven_check=run_live_maven_check
        )

        java_home = validation.java.home_dir if (validation.java and validation.java.valid) else None
        maven_home = (
            validation.maven.home_dir
            if (validation.maven and validation.maven.valid and not validation.maven.is_wrapper)
            else None
        )

        isolated_env = build_isolated_toolchain_env(
            java_home=java_home,
            maven_home=maven_home,
            base_env=base_env,
            system_name=self.manager._system_name,
        )

        maven_args: list[str] = []
        if profile.maven_settings_file:
            maven_args.extend(["-s", profile.maven_settings_file])
        if profile.maven_local_repo:
            maven_args.append(f"-Dmaven.repo.local={profile.maven_local_repo}")
        if profile.active_maven_profiles:
            maven_args.extend(["-P", ",".join(profile.active_maven_profiles)])

        distinction = RuntimeVersionDistinction(
            maven_jvm_version=validation.effective_maven_java_version,
            maven_jvm_major=validation.effective_maven_java_major,
            maven_jvm_runtime_path=validation.effective_maven_java_home,
        )

        return ProfileExecutionContext(
            profile=profile,
            validation=validation,
            subprocess_env=isolated_env,
            maven_base_args=tuple(maven_args),
            runtime_distinction=distinction,
        )
