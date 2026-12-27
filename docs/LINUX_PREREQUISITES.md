# Linux System Prerequisites and Cleanup Guide

Java Architecture Explorer uses a project-local Python `.venv` (`scripts/bootstrap.sh`, `scripts/run.sh`, `scripts/test.sh`) and never executes `sudo` automatically.

## Required System Packages

### Debian 12 / Ubuntu 22.04 LTS / Ubuntu 24.04 LTS
```bash
sudo apt-get update
sudo apt-get install -y \
  python3 python3-venv \
  libgl1 libegl1 libxkbcommon-x11-0 libdbus-1-3 libnss3 \
  libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 \
  libxcb-xinerama0 libfontconfig1 libasound2t64
```
*(On Ubuntu 22.04 / Debian 12, use `libasound2` instead of `libasound2t64`.)*

### RHEL 9 / Rocky Linux 9 / Fedora 40+
```bash
sudo dnf install -y \
  python3 mesa-libGL mesa-libEGL libxkbcommon-x11 dbus-libs nss \
  xcb-util-cursor xcb-util-wm xcb-util-keysyms fontconfig alsa-lib
```

## Storage & Cleanup

- Project-local virtual environment: `<repo>/.venv/` (gitignored; safe to delete and recreate via `bash scripts/bootstrap.sh`).
- Per-user configuration (preserved across repo cleanup): `${XDG_CONFIG_HOME:-$HOME/.config}/java-architecture-explorer/`
- Per-user snapshots, logs, and managed JDK/Maven toolchains (preserved across repo cleanup): `${XDG_DATA_HOME:-$HOME/.local/share}/java-architecture-explorer/`
- Removing `<repo>/.venv/` does **not** remove your saved profiles, snapshots, or managed toolchains unless you explicitly delete those per-user XDG directories.
