"""Machine-local per-user profile and toolchain configuration store."""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path
from typing import Any

from java_architecture_explorer.setup.paths import AppStoragePaths, resolve_app_storage_paths

CONFIG_SCHEMA_VERSION = 1


class ConfigStoreError(RuntimeError):
    """Raised when machine-local configuration cannot be read or written safely."""


@dataclasses.dataclass(frozen=True)
class ToolchainProfile:
    """Named analysis profile pairing a JDK, Maven installation, and Maven options."""

    name: str
    target_java_major: int | None = None
    java_home: str | None = None
    maven_path: str | None = None
    maven_settings_file: str | None = None
    maven_local_repo: str | None = None
    active_maven_profiles: tuple[str, ...] = ()
    allow_project_wrapper: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "target_java_major": self.target_java_major,
            "java_home": self.java_home,
            "maven_path": self.maven_path,
            "maven_settings_file": self.maven_settings_file,
            "maven_local_repo": self.maven_local_repo,
            "active_maven_profiles": list(self.active_maven_profiles),
            "allow_project_wrapper": self.allow_project_wrapper,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolchainProfile:
        name = str(data.get("name", "")).strip()
        if not name:
            raise ConfigStoreError("Toolchain profile entry is missing a non-empty 'name'.")
        raw_major = data.get("target_java_major")
        target_major = int(raw_major) if raw_major is not None else None
        raw_profiles = data.get("active_maven_profiles") or []
        return cls(
            name=name,
            target_java_major=target_major,
            java_home=str(data["java_home"]) if data.get("java_home") else None,
            maven_path=str(data["maven_path"]) if data.get("maven_path") else None,
            maven_settings_file=(
                str(data["maven_settings_file"]) if data.get("maven_settings_file") else None
            ),
            maven_local_repo=(
                str(data["maven_local_repo"]) if data.get("maven_local_repo") else None
            ),
            active_maven_profiles=tuple(str(p) for p in raw_profiles if str(p).strip()),
            allow_project_wrapper=bool(data.get("allow_project_wrapper", False)),
        )


@dataclasses.dataclass(frozen=True)
class AppConfig:
    """Machine-local application toolchain configuration persisted in user config dir."""

    schema_version: int = CONFIG_SCHEMA_VERSION
    active_profile: str | None = None
    manual_java_paths: tuple[str, ...] = ()
    manual_maven_paths: tuple[str, ...] = ()
    extra_discovery_dirs: tuple[str, ...] = ()
    profiles: dict[str, ToolchainProfile] = dataclasses.field(default_factory=dict)
    last_project_root: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "active_profile": self.active_profile,
            "manual_java_paths": list(self.manual_java_paths),
            "manual_maven_paths": list(self.manual_maven_paths),
            "extra_discovery_dirs": list(self.extra_discovery_dirs),
            "profiles": {
                name: profile.to_dict() for name, profile in sorted(self.profiles.items())
            },
            "last_project_root": self.last_project_root,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        if not isinstance(data, dict):
            raise ConfigStoreError("Configuration root must be a JSON object.")
        schema_version = int(data.get("schema_version", CONFIG_SCHEMA_VERSION))
        if schema_version > CONFIG_SCHEMA_VERSION:
            raise ConfigStoreError(
                f"Configuration schema version {schema_version} is newer than supported "
                f"version {CONFIG_SCHEMA_VERSION}."
            )
        raw_profiles = data.get("profiles") or {}
        if not isinstance(raw_profiles, dict):
            raise ConfigStoreError("Configuration field 'profiles' must be an object.")
        profiles: dict[str, ToolchainProfile] = {}
        for key, value in raw_profiles.items():
            if not isinstance(value, dict):
                raise ConfigStoreError(f"Profile '{key}' must be an object.")
            profile_payload = dict(value)
            profile_payload.setdefault("name", key)
            profile = ToolchainProfile.from_dict(profile_payload)
            profiles[profile.name] = profile

        active = data.get("active_profile")
        active_profile = str(active) if active else None

        manual_java = tuple(
            dict.fromkeys(str(p) for p in (data.get("manual_java_paths") or []) if str(p).strip())
        )
        manual_maven = tuple(
            dict.fromkeys(str(p) for p in (data.get("manual_maven_paths") or []) if str(p).strip())
        )
        extra_dirs = tuple(
            dict.fromkeys(
                str(p) for p in (data.get("extra_discovery_dirs") or []) if str(p).strip()
            )
        )
        last_root = data.get("last_project_root")

        return cls(
            schema_version=schema_version,
            active_profile=active_profile,
            manual_java_paths=manual_java,
            manual_maven_paths=manual_maven,
            extra_discovery_dirs=extra_dirs,
            profiles=profiles,
            last_project_root=str(last_root) if last_root else None,
        )


class ProfileConfigStore:
    """Reads and atomically writes machine-local toolchain profiles in per-user storage."""

    def __init__(self, storage_paths: AppStoragePaths | None = None) -> None:
        self.paths = storage_paths or resolve_app_storage_paths()

    @property
    def config_file(self) -> Path:
        return self.paths.config_file

    def load(self) -> AppConfig:
        """Load configuration from disk, returning default empty config if not created yet."""
        if not self.config_file.exists():
            return AppConfig()
        try:
            raw_text = self.config_file.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigStoreError(
                f"Failed to read configuration file '{self.config_file}': {exc}"
            ) from exc
        return AppConfig.from_dict(parsed)

    def save(self, config: AppConfig) -> Path:
        """Atomically persist configuration to the per-user config directory."""
        writable, err = self.paths.check_writable()
        if not writable:
            raise ConfigStoreError(err or "Configuration directory is not writable.")
        tmp_file = self.config_file.with_suffix(".json.tmp")
        payload = json.dumps(config.to_dict(), indent=2, ensure_ascii=False) + "\n"
        try:
            tmp_file.write_text(payload, encoding="utf-8")
            os.replace(tmp_file, self.config_file)
        except OSError as exc:
            raise ConfigStoreError(
                f"Failed to save configuration file '{self.config_file}': {exc}"
            ) from exc
        return self.config_file

    def register_manual_java(self, path: str | Path) -> AppConfig:
        """Add a manually selected Java path to machine-local config."""
        cfg = self.load()
        normalized = str(Path(path).expanduser().resolve())
        updated_paths = tuple(dict.fromkeys([*cfg.manual_java_paths, normalized]))
        updated = dataclasses.replace(cfg, manual_java_paths=updated_paths)
        self.save(updated)
        return updated

    def register_manual_maven(self, path: str | Path) -> AppConfig:
        """Add a manually selected Maven or wrapper path to machine-local config."""
        cfg = self.load()
        normalized = str(Path(path).expanduser().resolve())
        updated_paths = tuple(dict.fromkeys([*cfg.manual_maven_paths, normalized]))
        updated = dataclasses.replace(cfg, manual_maven_paths=updated_paths)
        self.save(updated)
        return updated

    def register_discovery_dir(self, directory: str | Path) -> AppConfig:
        """Add a bounded additional discovery directory to machine-local config."""
        cfg = self.load()
        normalized = str(Path(directory).expanduser().resolve())
        updated_dirs = tuple(dict.fromkeys([*cfg.extra_discovery_dirs, normalized]))
        updated = dataclasses.replace(cfg, extra_discovery_dirs=updated_dirs)
        self.save(updated)
        return updated

    def upsert_profile(self, profile: ToolchainProfile, set_active: bool = False) -> AppConfig:
        """Create or update a named toolchain profile."""
        cfg = self.load()
        profiles = dict(cfg.profiles)
        profiles[profile.name] = profile
        active = profile.name if set_active else cfg.active_profile
        updated = dataclasses.replace(cfg, profiles=profiles, active_profile=active)
        self.save(updated)
        return updated

    def delete_profile(self, name: str) -> AppConfig:
        """Remove a named toolchain profile."""
        cfg = self.load()
        profiles = dict(cfg.profiles)
        profiles.pop(name, None)
        active = None if cfg.active_profile == name else cfg.active_profile
        updated = dataclasses.replace(cfg, profiles=profiles, active_profile=active)
        self.save(updated)
        return updated
