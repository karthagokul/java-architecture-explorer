"""Per-user writable application storage paths (outside repository and target projects)."""

from __future__ import annotations

import dataclasses
import os
import platform
import tempfile
from pathlib import Path

APP_DIR_NAME_WINDOWS = "JavaArchitectureExplorer"
APP_DIR_NAME_LINUX = "java-architecture-explorer"


@dataclasses.dataclass(frozen=True)
class AppStoragePaths:
    """Per-user directories for machine-local config, managed tools, snapshots, logs, and workspaces."""

    config_dir: Path
    data_dir: Path
    tools_dir: Path
    snapshots_dir: Path
    logs_dir: Path
    workspaces_dir: Path

    @property
    def config_file(self) -> Path:
        """Path to the machine-local profile and toolchain configuration JSON file."""
        return self.config_dir / "config.json"

    def ensure_directories(self) -> None:
        """Create all per-user directories without requiring administrator rights."""
        for directory in (
            self.config_dir,
            self.data_dir,
            self.tools_dir,
            self.snapshots_dir,
            self.logs_dir,
            self.workspaces_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def check_writable(self) -> tuple[bool, str | None]:
        """Ensure config and data directories exist and are writable by the current user."""
        try:
            self.ensure_directories()
            for directory in (self.config_dir, self.data_dir):
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    prefix=".jae_write_test_",
                    dir=str(directory),
                    delete=True,
                    encoding="utf-8",
                ) as handle:
                    handle.write("ok")
                    handle.flush()
            return True, None
        except OSError as exc:
            return (
                False,
                f"Per-user application storage directory is not writable ({exc}). "
                f"Check permissions for '{self.config_dir}' and '{self.data_dir}', or set "
                "JAE_CONFIG_DIR / JAE_DATA_DIR to a writable folder.",
            )


def resolve_app_storage_paths(
    config_dir_override: Path | None = None,
    data_dir_override: Path | None = None,
    system_name: str | None = None,
    env: dict[str, str] | None = None,
) -> AppStoragePaths:
    """Resolve platform-standard per-user config and data directories.

    Windows:
        %LOCALAPPDATA%\\JavaArchitectureExplorer\\{config,tools,snapshots,logs,workspaces}
    Linux:
        Config: ${XDG_CONFIG_HOME:-$HOME/.config}/java-architecture-explorer
        Data  : ${XDG_DATA_HOME:-$HOME/.local/share}/java-architecture-explorer
    """
    effective_env = env if env is not None else os.environ
    os_name = system_name or platform.system()

    env_config = effective_env.get("JAE_CONFIG_DIR")
    env_data = effective_env.get("JAE_DATA_DIR")

    if os_name == "Windows":
        local_app_data = effective_env.get("LOCALAPPDATA")
        base = (
            Path(local_app_data) / APP_DIR_NAME_WINDOWS
            if local_app_data
            else Path.home() / "AppData" / "Local" / APP_DIR_NAME_WINDOWS
        )
        default_config = base / "config"
        default_data = base
    else:
        xdg_config = effective_env.get("XDG_CONFIG_HOME")
        xdg_data = effective_env.get("XDG_DATA_HOME")
        default_config = (
            Path(xdg_config) / APP_DIR_NAME_LINUX
            if xdg_config
            else Path.home() / ".config" / APP_DIR_NAME_LINUX
        )
        default_data = (
            Path(xdg_data) / APP_DIR_NAME_LINUX
            if xdg_data
            else Path.home() / ".local" / "share" / APP_DIR_NAME_LINUX
        )

    config_dir = Path(config_dir_override or env_config or default_config).expanduser().resolve()
    data_dir = Path(data_dir_override or env_data or default_data).expanduser().resolve()

    return AppStoragePaths(
        config_dir=config_dir,
        data_dir=data_dir,
        tools_dir=data_dir / "tools",
        snapshots_dir=data_dir / "snapshots",
        logs_dir=data_dir / "logs",
        workspaces_dir=data_dir / "workspaces",
    )
