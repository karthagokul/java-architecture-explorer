"""Verified toolchain catalog and manual installation guidance for T04."""

from __future__ import annotations

import dataclasses


@dataclasses.dataclass(frozen=True)
class ToolchainArtifact:
    """Catalog entry for an approved portable JDK or Apache Maven archive."""

    artifact_id: str
    tool_kind: str  # "jdk" | "maven"
    java_major: int | None
    distribution: str
    version: str
    license_name: str
    os_name: str  # "Windows" | "Linux"
    architecture: str  # "x86_64"
    archive_format: str  # "zip" | "tar.gz"
    url: str
    fallback_urls: tuple[str, ...]
    checksum_url: str
    checksum_algorithm: str  # "sha256" | "sha512"
    expected_checksum: str | None
    estimated_size_mb: float
    install_subdir: str


SUPPORTED_CATALOG: tuple[ToolchainArtifact, ...] = (
    ToolchainArtifact(
        artifact_id="temurin-jdk-8-windows-x64",
        tool_kind="jdk",
        java_major=8,
        distribution="Eclipse Temurin OpenJDK 8 (LTS)",
        version="8u432-b06",
        license_name="GPLv2 with Classpath Exception (GPLv2+CE)",
        os_name="Windows",
        architecture="x86_64",
        archive_format="zip",
        url=(
            "https://github.com/adoptium/temurin8-binaries/releases/download/"
            "jdk8u432-b06/OpenJDK8U-jdk_x64_windows_hotspot_8u432b06.zip"
        ),
        fallback_urls=(
            "https://api.adoptium.net/v3/binary/version/jdk8u432-b06/windows/x64/jdk/hotspot/normal/eclipse",
        ),
        checksum_url=(
            "https://github.com/adoptium/temurin8-binaries/releases/download/"
            "jdk8u432-b06/OpenJDK8U-jdk_x64_windows_hotspot_8u432b06.zip.sha256.txt"
        ),
        checksum_algorithm="sha256",
        expected_checksum=None,
        estimated_size_mb=108.0,
        install_subdir="temurin-jdk-8u432-b06",
    ),
    ToolchainArtifact(
        artifact_id="temurin-jdk-8-linux-x64",
        tool_kind="jdk",
        java_major=8,
        distribution="Eclipse Temurin OpenJDK 8 (LTS)",
        version="8u432-b06",
        license_name="GPLv2 with Classpath Exception (GPLv2+CE)",
        os_name="Linux",
        architecture="x86_64",
        archive_format="tar.gz",
        url=(
            "https://github.com/adoptium/temurin8-binaries/releases/download/"
            "jdk8u432-b06/OpenJDK8U-jdk_x64_linux_hotspot_8u432b06.tar.gz"
        ),
        fallback_urls=(
            "https://api.adoptium.net/v3/binary/version/jdk8u432-b06/linux/x64/jdk/hotspot/normal/eclipse",
        ),
        checksum_url=(
            "https://github.com/adoptium/temurin8-binaries/releases/download/"
            "jdk8u432-b06/OpenJDK8U-jdk_x64_linux_hotspot_8u432b06.tar.gz.sha256.txt"
        ),
        checksum_algorithm="sha256",
        expected_checksum=None,
        estimated_size_mb=106.0,
        install_subdir="temurin-jdk-8u432-b06",
    ),
    ToolchainArtifact(
        artifact_id="temurin-jdk-21-windows-x64",
        tool_kind="jdk",
        java_major=21,
        distribution="Eclipse Temurin OpenJDK 21 (LTS)",
        version="21.0.5+11",
        license_name="GPLv2 with Classpath Exception (GPLv2+CE)",
        os_name="Windows",
        architecture="x86_64",
        archive_format="zip",
        url=(
            "https://github.com/adoptium/temurin21-binaries/releases/download/"
            "jdk-21.0.5%2B11/OpenJDK21U-jdk_x64_windows_hotspot_21.0.5_11.zip"
        ),
        fallback_urls=(
            "https://api.adoptium.net/v3/binary/version/jdk-21.0.5%2B11/windows/x64/jdk/hotspot/normal/eclipse",
        ),
        checksum_url=(
            "https://github.com/adoptium/temurin21-binaries/releases/download/"
            "jdk-21.0.5%2B11/OpenJDK21U-jdk_x64_windows_hotspot_21.0.5_11.zip.sha256.txt"
        ),
        checksum_algorithm="sha256",
        expected_checksum=None,
        estimated_size_mb=192.0,
        install_subdir="temurin-jdk-21.0.5+11",
    ),
    ToolchainArtifact(
        artifact_id="temurin-jdk-21-linux-x64",
        tool_kind="jdk",
        java_major=21,
        distribution="Eclipse Temurin OpenJDK 21 (LTS)",
        version="21.0.5+11",
        license_name="GPLv2 with Classpath Exception (GPLv2+CE)",
        os_name="Linux",
        architecture="x86_64",
        archive_format="tar.gz",
        url=(
            "https://github.com/adoptium/temurin21-binaries/releases/download/"
            "jdk-21.0.5%2B11/OpenJDK21U-jdk_x64_linux_hotspot_21.0.5_11.tar.gz"
        ),
        fallback_urls=(
            "https://api.adoptium.net/v3/binary/version/jdk-21.0.5%2B11/linux/x64/jdk/hotspot/normal/eclipse",
        ),
        checksum_url=(
            "https://github.com/adoptium/temurin21-binaries/releases/download/"
            "jdk-21.0.5%2B11/OpenJDK21U-jdk_x64_linux_hotspot_21.0.5_11.tar.gz.sha256.txt"
        ),
        checksum_algorithm="sha256",
        expected_checksum=None,
        estimated_size_mb=196.0,
        install_subdir="temurin-jdk-21.0.5+11",
    ),
    ToolchainArtifact(
        artifact_id="apache-maven-3.9.9-windows",
        tool_kind="maven",
        java_major=None,
        distribution="Apache Maven (JDK 8 and JDK 21 compatible)",
        version="3.9.9",
        license_name="Apache License 2.0",
        os_name="Windows",
        architecture="x86_64",
        archive_format="zip",
        url="https://dlcdn.apache.org/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.zip",
        fallback_urls=(
            "https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.zip",
        ),
        checksum_url=(
            "https://downloads.apache.org/maven/maven-3/3.9.9/binaries/"
            "apache-maven-3.9.9-bin.zip.sha512"
        ),
        checksum_algorithm="sha512",
        expected_checksum=(
            "7c37c5192f29b4d3f124455d1781b156540d76574c043525277e4577957384d3"
            "6c75190813c563a0e4234389820791843211a9114585c0497c910a912a878998"
        ),
        estimated_size_mb=9.2,
        install_subdir="apache-maven-3.9.9",
    ),
    ToolchainArtifact(
        artifact_id="apache-maven-3.9.9-linux",
        tool_kind="maven",
        java_major=None,
        distribution="Apache Maven (JDK 8 and JDK 21 compatible)",
        version="3.9.9",
        license_name="Apache License 2.0",
        os_name="Linux",
        architecture="x86_64",
        archive_format="tar.gz",
        url="https://dlcdn.apache.org/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz",
        fallback_urls=(
            "https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz",
        ),
        checksum_url=(
            "https://downloads.apache.org/maven/maven-3/3.9.9/binaries/"
            "apache-maven-3.9.9-bin.tar.gz.sha512"
        ),
        checksum_algorithm="sha512",
        expected_checksum=(
            "a555254d6b53d267965a3404ecb14e53c3827c09c3b94b5678835887ab404556"
            "bfaf78dcfe03ba76fa2508649dca8531c74bca4d5846513522404d48e8c4ac8b"
        ),
        estimated_size_mb=9.1,
        install_subdir="apache-maven-3.9.9",
    ),
)


def normalize_architecture(arch: str) -> str:
    """Normalize OS architecture strings to catalog naming."""
    lowered = arch.strip().lower()
    if lowered in {"amd64", "x86_64", "x64"}:
        return "x86_64"
    return lowered


def get_catalog_for_platform(os_name: str, architecture: str) -> tuple[ToolchainArtifact, ...]:
    """Return approved toolchain artifacts matching the target OS and architecture."""
    norm_arch = normalize_architecture(architecture)
    return tuple(
        item
        for item in SUPPORTED_CATALOG
        if item.os_name == os_name and item.architecture == norm_arch
    )


def find_catalog_artifact(
    artifact_id: str,
    catalog: tuple[ToolchainArtifact, ...] = SUPPORTED_CATALOG,
) -> ToolchainArtifact | None:
    """Look up a single artifact by its stable catalog identifier."""
    for item in catalog:
        if item.artifact_id == artifact_id:
            return item
    return None


def manual_installation_instructions(os_name: str) -> str:
    """Return verified manual/package-manager instructions when portable install is unavailable."""
    if os_name == "Windows":
        return (
            "Manual JDK / Maven installation on Windows (no global PATH change required):\n"
            "  1. Eclipse Temurin JDK 8 & JDK 21: https://adoptium.net/temurin/releases/\n"
            "     Or via winget (optional): winget install EclipseAdoptium.Temurin.21.JDK\n"
            "  2. Apache Maven 3.9.x: https://maven.apache.org/download.cgi\n"
            "  3. Extract archives to any user folder and register them without editing PATH:\n"
            "     .venv\\Scripts\\python.exe -m java_architecture_explorer.setup "
            "--add-java <jdk-dir> --add-maven <maven-dir>\n"
            "  Or proceed immediately in static-only mode without Java/Maven."
        )
    return (
        "Manual JDK / Maven installation on Linux (no global PATH change required):\n"
        "  1. Eclipse Temurin JDK 8 & JDK 21 tarballs: https://adoptium.net/temurin/releases/\n"
        "     Or via distro packages (Ubuntu/Debian): sudo apt-get install -y openjdk-21-jdk maven\n"
        "  2. Apache Maven 3.9.x tarball: https://maven.apache.org/download.cgi\n"
        "  3. Extract archives to any user folder and register them without editing PATH:\n"
        "     .venv/bin/python -m java_architecture_explorer.setup "
        "--add-java <jdk-dir> --add-maven <maven-dir>\n"
        "  Or proceed immediately in static-only mode without Java/Maven."
    )
