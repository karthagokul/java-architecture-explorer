"""Consent-gated, checksum-verified portable Java/Maven installation assistant (T04)."""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import os
import platform
import re
import shutil
import ssl
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path
from typing import Callable

from java_architecture_explorer.setup.catalog import (
    ToolchainArtifact,
    get_catalog_for_platform,
    manual_installation_instructions,
    normalize_architecture,
)
from java_architecture_explorer.setup.config_store import ToolchainProfile
from java_architecture_explorer.setup.manager import ToolchainManager
from java_architecture_explorer.setup.toolchains import (
    JavaInstallation,
    MavenInstallation,
    validate_java_installation,
    validate_maven_installation,
    validate_toolchain_combination,
)

MAX_ARCHIVE_ENTRIES = 50000
MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB safety cap
DOWNLOAD_CHUNK_BYTES = 65536
_HEX_RE = re.compile(r"^[0-9a-fA-F]{64,128}$")


class ArchiveSafetyError(RuntimeError):
    """Raised when an archive violates checksum, path traversal, or size safety rules."""


class InstallationCancelledError(RuntimeError):
    """Raised when a user cancels an active download or installation."""


@dataclasses.dataclass(frozen=True)
class InstallConsentRequest:
    """Explicit details shown to the user before downloading/installing any tool."""

    artifact: ToolchainArtifact
    source_location: str
    destination_dir: str
    estimated_size_mb: float
    offline_local_archive: bool


@dataclasses.dataclass(frozen=True)
class InstallResult:
    """Outcome of a consent-gated toolchain installation attempt."""

    artifact_id: str
    status: str  # "installed" | "already_installed" | "declined" | "cancelled" | "failed"
    installed_home: str | None = None
    java_info: JavaInstallation | None = None
    maven_info: MavenInstallation | None = None
    diagnostics: tuple[str, ...] = ()
    manual_instructions: str | None = None


ConsentCallback = Callable[[InstallConsentRequest], bool]
CancelCheckCallback = Callable[[], bool]
ProgressCallback = Callable[[int, int | None], None]


def compute_checksum(file_path: Path, algorithm: str = "sha256") -> str:
    """Compute SHA-256 or SHA-512 hex digest of a file."""
    algo = algorithm.lower()
    if algo not in {"sha256", "sha512"}:
        raise ValueError(f"Unsupported checksum algorithm: {algorithm}")
    hasher = hashlib.new(algo)
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(DOWNLOAD_CHUNK_BYTES), b""):
            hasher.update(chunk)
    return hasher.hexdigest().lower()


def verify_archive_checksum(file_path: Path, algorithm: str, expected_hex: str) -> tuple[bool, str]:
    """Constant-time cryptographic checksum verification."""
    actual = compute_checksum(file_path, algorithm)
    expected_clean = expected_hex.strip().lower()
    ok = hmac.compare_digest(actual, expected_clean)
    return ok, actual


def parse_checksum_file(text: str, target_filename: str | None = None) -> str | None:
    """Extract hex digest from standard .sha256.txt or .sha512 files."""
    candidates: list[tuple[str, str | None]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if parts and _HEX_RE.match(parts[0]):
            fname = parts[1].lstrip("*") if len(parts) >= 2 else None
            candidates.append((parts[0].lower(), fname))
    if not candidates:
        return None
    if target_filename:
        for digest, fname in candidates:
            if fname and Path(fname).name == Path(target_filename).name:
                return digest
    return candidates[0][0]


def _is_unsafe_member_path(member_name: str, staging_root: Path) -> bool:
    """Reject absolute paths, Windows drive prefixes, null bytes, and '..' traversal."""
    if not member_name or "\x00" in member_name:
        return True
    normalized = member_name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        return True
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return True
    target = (staging_root / Path(*parts)).resolve() if parts else staging_root.resolve()
    try:
        target.relative_to(staging_root.resolve())
        return False
    except ValueError:
        return True


def _check_disk_space(target_dir: Path, required_bytes: int) -> None:
    """Ensure sufficient free disk space before writing archive contents."""
    probe = target_dir
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    # Require extracted bytes + 20 MiB headroom
    needed = required_bytes + (20 * 1024 * 1024)
    if usage.free < needed:
        free_mb = usage.free / (1024 * 1024)
        needed_mb = needed / (1024 * 1024)
        raise ArchiveSafetyError(
            f"Insufficient disk space at '{probe}': {free_mb:.1f} MiB free, "
            f"need at least {needed_mb:.1f} MiB."
        )


def safe_extract_archive(
    archive_path: Path,
    staging_dir: Path,
    archive_format: str,
    max_entries: int = MAX_ARCHIVE_ENTRIES,
    max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES,
) -> Path:
    """Validate every member for zip-slip/symlinks/size limits, then extract safely."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    staging_resolved = staging_dir.resolve()

    if archive_format == "zip":
        try:
            zf = zipfile.ZipFile(archive_path, "r")
        except zipfile.BadZipFile as exc:
            raise ArchiveSafetyError(f"Corrupted ZIP archive '{archive_path.name}': {exc}") from exc
        with zf:
            infos = zf.infolist()
            if len(infos) > max_entries:
                raise ArchiveSafetyError(
                    f"Archive contains too many entries ({len(infos)} > {max_entries})."
                )
            total_size = 0
            for info in infos:
                if _is_unsafe_member_path(info.filename, staging_resolved):
                    raise ArchiveSafetyError(
                        f"Unsafe archive entry path detected (path traversal blocked): '{info.filename}'"
                    )
                # Detect Unix symlink mode bits in ZIP external_attr
                unix_mode = (info.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    raise ArchiveSafetyError(
                        f"Symlink entry blocked in ZIP archive: '{info.filename}'"
                    )
                total_size += max(0, info.file_size)
                if total_size > max_uncompressed_bytes:
                    raise ArchiveSafetyError(
                        f"Archive uncompressed size exceeds safety limit ({max_uncompressed_bytes} bytes)."
                    )
            _check_disk_space(staging_resolved, total_size)
            zf.extractall(staging_resolved)
    elif archive_format == "tar.gz":
        try:
            tf = tarfile.open(archive_path, "r:gz")
        except (tarfile.TarError, OSError) as exc:
            raise ArchiveSafetyError(f"Corrupted tar.gz archive '{archive_path.name}': {exc}") from exc
        with tf:
            members = tf.getmembers()
            if len(members) > max_entries:
                raise ArchiveSafetyError(
                    f"Archive contains too many entries ({len(members)} > {max_entries})."
                )
            total_size = 0
            for member in members:
                if _is_unsafe_member_path(member.name, staging_resolved):
                    raise ArchiveSafetyError(
                        f"Unsafe archive entry path detected (path traversal blocked): '{member.name}'"
                    )
                if member.issym() or member.islnk():
                    link_target = member.linkname
                    if not link_target or link_target.startswith("/"):
                        raise ArchiveSafetyError(
                            f"Unsafe absolute symlink/hardlink blocked: '{member.name}' -> '{link_target}'"
                        )
                    parent_dir = (staging_resolved / Path(member.name).parent).resolve()
                    resolved_link = (parent_dir / link_target).resolve()
                    try:
                        resolved_link.relative_to(staging_resolved)
                    except ValueError as exc:
                        raise ArchiveSafetyError(
                            f"Escaping symlink/hardlink blocked: '{member.name}' -> '{link_target}'"
                        ) from exc
                if member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                    raise ArchiveSafetyError(f"Special device node blocked in archive: '{member.name}'")
                total_size += max(0, member.size)
                if total_size > max_uncompressed_bytes:
                    raise ArchiveSafetyError(
                        f"Archive uncompressed size exceeds safety limit ({max_uncompressed_bytes} bytes)."
                    )
            _check_disk_space(staging_resolved, total_size)
            tf.extractall(staging_resolved)
    else:
        raise ArchiveSafetyError(f"Unsupported archive format: '{archive_format}'")

    # Unwrap single top-level directory common to Temurin & Apache Maven archives
    entries = [p for p in staging_resolved.iterdir() if not p.name.startswith(".")]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return staging_resolved


def _build_ssl_context() -> ssl.SSLContext:
    """Create TLS context respecting corporate custom CA bundles if configured."""
    cafile = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
    if cafile and Path(cafile).is_file():
        return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


def _validate_https_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ArchiveSafetyError(f"Refused non-HTTPS download URL: '{url}'")


def _download_file(
    url: str,
    dest_path: Path,
    timeout: float = 60.0,
    is_cancelled: CancelCheckCallback | None = None,
    on_progress: ProgressCallback | None = None,
) -> None:
    """Stream an HTTPS file download with cancellation and bounded chunk writes."""
    _validate_https_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "JavaArchitectureExplorer/0.1"})
    ctx = _build_ssl_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        total_hdr = resp.headers.get("Content-Length")
        total_bytes = int(total_hdr) if (total_hdr and total_hdr.isdigit()) else None
        if total_bytes is not None:
            _check_disk_space(dest_path.parent, total_bytes)
        downloaded = 0
        with dest_path.open("wb") as out:
            while True:
                if is_cancelled and is_cancelled():
                    raise InstallationCancelledError("Download cancelled by user.")
                chunk = resp.read(DOWNLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if on_progress:
                    on_progress(downloaded, total_bytes)


def _fetch_text_https(url: str, timeout: float = 30.0) -> str:
    _validate_https_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "JavaArchitectureExplorer/0.1"})
    ctx = _build_ssl_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read(16384).decode("utf-8", errors="replace")


class ToolchainInstaller:
    """Shared Python installer for verified, user-local Java and Maven toolchains."""

    def __init__(
        self,
        manager: ToolchainManager,
        system_name: str | None = None,
        architecture: str | None = None,
    ) -> None:
        self.manager = manager
        self.system_name = system_name or platform.system()
        self.architecture = normalize_architecture(architecture or platform.machine())

    def available_catalog(self) -> tuple[ToolchainArtifact, ...]:
        """Return approved catalog entries for the current OS and architecture."""
        return get_catalog_for_platform(self.system_name, self.architecture)

    def _validate_existing_install(
        self, artifact: ToolchainArtifact, target_dir: Path
    ) -> tuple[bool, JavaInstallation | None, MavenInstallation | None]:
        if not target_dir.is_dir():
            return False, None, None
        if artifact.tool_kind == "jdk":
            info = validate_java_installation(
                target_dir, source="app_managed", system_name=self.system_name
            )
            ok = info.valid and info.kind == "JDK" and (
                artifact.java_major is None or info.major_version == artifact.java_major
            )
            return ok, info, None
        info_m = validate_maven_installation(
            target_dir, source="app_managed", system_name=self.system_name
        )
        return info_m.valid, None, info_m

    def install_artifact(
        self,
        artifact: ToolchainArtifact,
        consent_callback: ConsentCallback,
        *,
        local_archive_path: Path | None = None,
        expected_checksum_override: str | None = None,
        offline: bool = False,
        is_cancelled: CancelCheckCallback | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> InstallResult:
        """Install a verified catalog artifact into the per-user tools directory."""
        manual_hint = manual_installation_instructions(self.system_name)

        if artifact.os_name != self.system_name or artifact.architecture != self.architecture:
            return InstallResult(
                artifact_id=artifact.artifact_id,
                status="failed",
                diagnostics=(
                    f"Unsupported platform/architecture for '{artifact.artifact_id}': "
                    f"artifact targets {artifact.os_name}/{artifact.architecture}, "
                    f"host is {self.system_name}/{self.architecture}.",
                ),
                manual_instructions=manual_hint,
            )

        writable, err = self.manager.paths.check_writable()
        if not writable:
            return InstallResult(
                artifact_id=artifact.artifact_id,
                status="failed",
                diagnostics=(err or "Per-user tools directory is not writable.",),
                manual_instructions=manual_hint,
            )

        final_dir = self.manager.paths.tools_dir / artifact.install_subdir

        # Idempotency: reuse an already-installed valid tool without re-downloading
        already_ok, existing_java, existing_maven = self._validate_existing_install(
            artifact, final_dir
        )
        if already_ok:
            return InstallResult(
                artifact_id=artifact.artifact_id,
                status="already_installed",
                installed_home=str(final_dir),
                java_info=existing_java,
                maven_info=existing_maven,
                diagnostics=(f"Reusing existing verified installation at '{final_dir}'.",),
            )

        if offline and local_archive_path is None:
            return InstallResult(
                artifact_id=artifact.artifact_id,
                status="failed",
                diagnostics=(
                    f"Offline mode active and no local archive supplied for '{artifact.distribution} {artifact.version}'. "
                    "Supply a pre-downloaded verified archive, select an existing folder manually, "
                    "or continue in static-only mode.",
                ),
                manual_instructions=manual_hint,
            )

        source_desc = str(local_archive_path) if local_archive_path else artifact.url
        consent_req = InstallConsentRequest(
            artifact=artifact,
            source_location=source_desc,
            destination_dir=str(final_dir),
            estimated_size_mb=artifact.estimated_size_mb,
            offline_local_archive=(local_archive_path is not None),
        )
        if not consent_callback(consent_req):
            return InstallResult(
                artifact_id=artifact.artifact_id,
                status="declined",
                diagnostics=(
                    f"User declined installation of {artifact.distribution} {artifact.version}. "
                    "Existing tools were left untouched.",
                ),
                manual_instructions=manual_hint,
            )

        staging_root = self.manager.paths.tools_dir / ".staging" / f"{artifact.artifact_id}-{uuid.uuid4().hex[:8]}"
        staging_root.mkdir(parents=True, exist_ok=True)
        download_path = staging_root / f"archive.{artifact.archive_format}"
        extract_root = staging_root / "extracted"

        try:
            if local_archive_path is not None:
                if not local_archive_path.is_file():
                    raise ArchiveSafetyError(f"Local archive does not exist: '{local_archive_path}'")
                archive_to_verify = local_archive_path
            else:
                download_errors: list[str] = []
                downloaded = False
                for candidate_url in (artifact.url, *artifact.fallback_urls):
                    try:
                        _download_file(
                            candidate_url,
                            download_path,
                            is_cancelled=is_cancelled,
                            on_progress=on_progress,
                        )
                        downloaded = True
                        break
                    except InstallationCancelledError:
                        raise
                    except (urllib.error.URLError, OSError, ArchiveSafetyError) as exc:
                        download_errors.append(f"{candidate_url}: {exc}")
                if not downloaded:
                    raise ArchiveSafetyError(
                        "Failed to download toolchain archive (network/proxy restriction or outage): "
                        + "; ".join(download_errors)
                    )
                archive_to_verify = download_path

            # Resolve trusted checksum before extraction
            expected_hex = expected_checksum_override or artifact.expected_checksum
            if expected_hex is None:
                if offline:
                    raise ArchiveSafetyError(
                        f"Cannot verify checksum offline for '{artifact.artifact_id}' without a pinned "
                        "or explicitly supplied expected checksum."
                    )
                checksum_text = _fetch_text_https(artifact.checksum_url)
                expected_hex = parse_checksum_file(
                    checksum_text, target_filename=Path(urllib.parse.urlparse(artifact.url).path).name
                )
                if not expected_hex:
                    raise ArchiveSafetyError(
                        f"Could not parse published checksum from '{artifact.checksum_url}'."
                    )

            checksum_ok, actual_hex = verify_archive_checksum(
                archive_to_verify, artifact.checksum_algorithm, expected_hex
            )
            if not checksum_ok:
                raise ArchiveSafetyError(
                    f"Checksum verification failed ({artifact.checksum_algorithm}) for '{artifact.artifact_id}': "
                    f"expected {expected_hex}, got {actual_hex}. Refusing extraction."
                )

            if is_cancelled and is_cancelled():
                raise InstallationCancelledError("Installation cancelled before extraction.")

            extracted_home = safe_extract_archive(
                archive_to_verify, extract_root, artifact.archive_format
            )

            # Validate extracted binaries BEFORE promoting into final directory
            java_res: JavaInstallation | None = None
            maven_res: MavenInstallation | None = None
            if artifact.tool_kind == "jdk":
                java_res = validate_java_installation(
                    extracted_home, source="app_managed", system_name=self.system_name
                )
                if not java_res.valid or java_res.kind != "JDK":
                    raise ArchiveSafetyError(
                        f"Extracted archive did not produce a valid JDK: {'; '.join(java_res.diagnostics)}"
                    )
                if artifact.java_major is not None and java_res.major_version != artifact.java_major:
                    raise ArchiveSafetyError(
                        f"Extracted JDK reported Java {java_res.major_version}, expected Java {artifact.java_major}."
                    )
            else:
                # Pass any discovered JDK to help probe mvn -version cleanly
                discovery = self.manager.discover(include_standard_locations=True)
                probe_jdk = discovery.java_candidates[0].home_dir if discovery.java_candidates else None
                maven_res = validate_maven_installation(
                    extracted_home,
                    source="app_managed",
                    java_home_for_probe=probe_jdk,
                    system_name=self.system_name,
                )
                if not maven_res.valid:
                    raise ArchiveSafetyError(
                        f"Extracted archive did not produce a valid Maven installation: "
                        f"{'; '.join(maven_res.diagnostics)}"
                    )

            # Promote atomically without breaking existing valid installations
            if final_dir.exists():
                backup_dir = staging_root / "backup_existing"
                shutil.move(str(final_dir), str(backup_dir))
                try:
                    shutil.move(str(extracted_home), str(final_dir))
                except Exception:
                    shutil.move(str(backup_dir), str(final_dir))
                    raise
            else:
                shutil.move(str(extracted_home), str(final_dir))

            # Re-validate from final destination path so returned executable paths are exact
            if artifact.tool_kind == "jdk":
                final_java = validate_java_installation(
                    final_dir, source="app_managed", system_name=self.system_name
                )
                return InstallResult(
                    artifact_id=artifact.artifact_id,
                    status="installed",
                    installed_home=str(final_dir),
                    java_info=final_java,
                    diagnostics=(
                        f"Installed and verified {artifact.distribution} {final_java.raw_version} "
                        f"into '{final_dir}' (global PATH unchanged).",
                    ),
                )

            discovery_after = self.manager.discover(include_standard_locations=True)
            probe_jdk_after = (
                discovery_after.java_candidates[0].home_dir
                if discovery_after.java_candidates
                else None
            )
            final_maven = validate_maven_installation(
                final_dir,
                source="app_managed",
                java_home_for_probe=probe_jdk_after,
                system_name=self.system_name,
            )
            return InstallResult(
                artifact_id=artifact.artifact_id,
                status="installed",
                installed_home=str(final_dir),
                maven_info=final_maven,
                diagnostics=(
                    f"Installed and verified Apache Maven {final_maven.version} "
                    f"into '{final_dir}' (global PATH unchanged).",
                ),
            )
        except InstallationCancelledError as exc:
            return InstallResult(
                artifact_id=artifact.artifact_id,
                status="cancelled",
                diagnostics=(str(exc), "Existing installations remain untouched."),
                manual_instructions=manual_hint,
            )
        except Exception as exc:
            return InstallResult(
                artifact_id=artifact.artifact_id,
                status="failed",
                diagnostics=(str(exc), "Existing installations remain untouched."),
                manual_instructions=manual_hint,
            )
        finally:
            shutil.rmtree(staging_root, ignore_errors=True)

    def auto_configure_profiles(
        self, include_standard_locations: bool = True
    ) -> dict[str, ToolchainProfile]:
        """Create or refresh Java 8 and Java 21 profiles from verified JDKs and compatible Maven."""
        discovery = self.manager.discover(include_standard_locations=include_standard_locations)
        cfg = self.manager.load_config()

        verified_mavens = [
            m
            for m in discovery.maven_candidates
            if not m.is_wrapper and m.valid and m.version is not None
        ]

        configured: dict[str, ToolchainProfile] = {}
        for target_major, profile_name in ((8, "Java 8"), (21, "Java 21")):
            matching_jdks = [
                j
                for j in discovery.java_candidates
                if j.valid and j.major_version == target_major
            ]
            # Prefer full JDK over JRE
            matching_jdks.sort(key=lambda item: (0 if item.kind == "JDK" else 1))
            if not matching_jdks:
                continue
            chosen_jdk = matching_jdks[0]

            chosen_maven_path: str | None = None
            for cand_mvn in verified_mavens:
                combo = validate_toolchain_combination(
                    java=chosen_jdk,
                    maven=cand_mvn,
                    profile_target_java_major=target_major,
                    run_live_maven_check=False,
                    system_name=self.system_name,
                )
                if combo.compatible and combo.verified_for_execution:
                    chosen_maven_path = cand_mvn.home_dir or cand_mvn.mvn_executable
                    break

            existing = cfg.profiles.get(profile_name)
            profile = ToolchainProfile(
                name=profile_name,
                target_java_major=target_major,
                java_home=chosen_jdk.home_dir,
                maven_path=chosen_maven_path or (existing.maven_path if existing else None),
                maven_settings_file=existing.maven_settings_file if existing else None,
                maven_local_repo=existing.maven_local_repo if existing else None,
                active_maven_profiles=existing.active_maven_profiles if existing else (),
                allow_project_wrapper=existing.allow_project_wrapper if existing else False,
            )
            self.manager.save_profile(
                profile,
                set_active=(cfg.active_profile is None and profile_name == "Java 21"),
            )
            configured[profile_name] = profile

        return configured
