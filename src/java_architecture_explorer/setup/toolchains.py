"""Cross-platform Java/Maven discovery, actual-output validation, and compatibility checks."""

from __future__ import annotations

import dataclasses
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Iterable

MAX_CAPTURE_BYTES = 65536
DEFAULT_PROBE_TIMEOUT_SECONDS = 15.0

_ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_WIN_BATCH_DANGEROUS_CHARS_RE = re.compile(r"[\r\n\x00&|<>^%!]")
_JAVA_VERSION_QUOTED_RE = re.compile(
    r'(?:openjdk|java)\s+version\s+"([^"]+)"', re.IGNORECASE
)
_JAVAC_VERSION_RE = re.compile(r"javac\s+([0-9][0-9A-Za-z._+-]*)", re.IGNORECASE)
_MAVEN_VERSION_RE = re.compile(r"Apache Maven\s+([0-9]+(?:\.[0-9]+)*(?:-[A-Za-z0-9._-]+)?)", re.IGNORECASE)
_MAVEN_HOME_RE = re.compile(r"Maven home:\s*(.+)", re.IGNORECASE)
_MAVEN_JAVA_RE = re.compile(
    r"Java version:\s*([^,\r\n]+)(?:,\s*vendor:\s*([^,\r\n]+))?(?:,\s*runtime:\s*(.+))?",
    re.IGNORECASE,
)
_WRAPPER_DIST_VER_RE = re.compile(r"apache-maven-([0-9]+(?:\.[0-9]+)+)", re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class JavaInstallation:
    """Validated or rejected Java/JDK installation candidate."""

    home_dir: str
    java_executable: str
    javac_executable: str | None
    jar_executable: str | None
    jdeps_executable: str | None
    jdeprscan_executable: str | None
    kind: str  # "JDK", "JRE", "invalid"
    raw_version: str | None
    major_version: int | None
    vendor_summary: str | None
    source: str
    valid: bool
    diagnostics: tuple[str, ...] = ()
    raw_output: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class MavenInstallation:
    """Validated, rejected, or unexecuted-wrapper Maven candidate."""

    home_dir: str | None
    mvn_executable: str
    version: str | None
    major_minor: tuple[int, int] | None
    effective_java_version: str | None
    effective_java_major: int | None
    effective_java_home: str | None
    is_wrapper: bool
    trusted_for_execution: bool
    wrapper_properties_version: str | None
    source: str
    valid: bool
    diagnostics: tuple[str, ...] = ()
    raw_output: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = dataclasses.asdict(self)
        data["major_minor"] = list(self.major_minor) if self.major_minor is not None else None
        return data


@dataclasses.dataclass(frozen=True)
class ToolchainCompatibilityResult:
    """Result of validating a Java + Maven pairing and its effective executable paths."""

    compatible: bool
    java: JavaInstallation | None
    maven: MavenInstallation | None
    effective_java_executable: str | None
    effective_javac_executable: str | None
    effective_mvn_executable: str | None
    effective_maven_java_version: str | None
    effective_maven_java_major: int | None
    effective_maven_java_home: str | None = None
    verified_for_execution: bool = False
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "compatible": self.compatible,
            "verified_for_execution": self.verified_for_execution,
            "java": self.java.to_dict() if self.java else None,
            "maven": self.maven.to_dict() if self.maven else None,
            "effective_java_executable": self.effective_java_executable,
            "effective_javac_executable": self.effective_javac_executable,
            "effective_mvn_executable": self.effective_mvn_executable,
            "effective_maven_java_version": self.effective_maven_java_version,
            "effective_maven_java_major": self.effective_maven_java_major,
            "effective_maven_java_home": self.effective_maven_java_home,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


@dataclasses.dataclass(frozen=True)
class DiscoveryReport:
    """Aggregated cross-platform Java/Maven discovery results."""

    java_candidates: tuple[JavaInstallation, ...]
    invalid_java_candidates: tuple[JavaInstallation, ...]
    maven_candidates: tuple[MavenInstallation, ...]
    invalid_maven_candidates: tuple[MavenInstallation, ...]
    project_wrappers: tuple[MavenInstallation, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "java_candidates": [c.to_dict() for c in self.java_candidates],
            "invalid_java_candidates": [c.to_dict() for c in self.invalid_java_candidates],
            "maven_candidates": [c.to_dict() for c in self.maven_candidates],
            "invalid_maven_candidates": [c.to_dict() for c in self.invalid_maven_candidates],
            "project_wrappers": [c.to_dict() for c in self.project_wrappers],
        }


def strip_ansi(text: str) -> str:
    """Remove ANSI color escape sequences from command output."""
    return _ANSI_ESCAPE_RE.sub("", text)


def parse_java_major_version(raw_version: str | None) -> int | None:
    """Convert raw Java version strings ('1.8.0_432', '21.0.5', '17') to integer major version."""
    if not raw_version:
        return None
    cleaned = raw_version.strip()
    if cleaned.startswith("1."):
        parts = cleaned.split(".")
        if len(parts) >= 2 and parts[1].isdigit():
            return int(parts[1])
        return None
    match = re.match(r"^(\d+)", cleaned)
    return int(match.group(1)) if match else None


def parse_java_version_output(output: str) -> tuple[str | None, int | None, str | None]:
    """Parse actual `java -version` output into (raw_version, major_version, vendor_summary)."""
    clean = strip_ansi(output)
    match = _JAVA_VERSION_QUOTED_RE.search(clean)
    if not match:
        return None, None, None
    raw_version = match.group(1).strip()
    major = parse_java_major_version(raw_version)

    lines = [line.strip() for line in clean.splitlines() if line.strip()]
    vendor_summary = lines[1] if len(lines) >= 2 else (lines[0] if lines else None)
    return raw_version, major, vendor_summary


def parse_javac_version_output(output: str) -> tuple[str | None, int | None]:
    """Parse actual `javac -version` output into (raw_version, major_version)."""
    clean = strip_ansi(output)
    match = _JAVAC_VERSION_RE.search(clean)
    if not match:
        return None, None
    raw = match.group(1).strip()
    return raw, parse_java_major_version(raw)


def parse_maven_version_output(output: str) -> dict[str, Any]:
    """Parse actual `mvn -version` output into structured version and effective JVM fields."""
    clean = strip_ansi(output)
    maven_match = _MAVEN_VERSION_RE.search(clean)
    version = maven_match.group(1).strip() if maven_match else None

    major_minor: tuple[int, int] | None = None
    if version:
        parts = version.split("-")[0].split(".")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            major_minor = (int(parts[0]), int(parts[1]))

    home_match = _MAVEN_HOME_RE.search(clean)
    maven_home = home_match.group(1).strip() if home_match else None

    java_match = _MAVEN_JAVA_RE.search(clean)
    java_ver = java_match.group(1).strip() if java_match else None
    java_major = parse_java_major_version(java_ver)
    java_runtime = java_match.group(3).strip() if (java_match and java_match.group(3)) else None

    return {
        "version": version,
        "major_minor": major_minor,
        "maven_home": maven_home,
        "effective_java_version": java_ver,
        "effective_java_major": java_major,
        "effective_java_home": java_runtime,
    }


def _validate_windows_batch_args(args: list[str]) -> str | None:
    """Reject cmd.exe metacharacters when invoking .cmd/.bat files on Windows."""
    if not args:
        return "Empty command argument list."
    exe = args[0]
    if not exe.lower().endswith((".cmd", ".bat")):
        return None
    for index, token in enumerate(args):
        if _WIN_BATCH_DANGEROUS_CHARS_RE.search(token):
            label = "batch executable path" if index == 0 else f"argument #{index}"
            return (
                f"Refused to invoke Windows batch script: unsafe cmd.exe metacharacter "
                f"found in {label} ('{token}')."
            )
    return None


def _run_probe_command(
    args: list[str],
    env: dict[str, str] | None = None,
    timeout: float = DEFAULT_PROBE_TIMEOUT_SECONDS,
) -> tuple[int, str, str | None]:
    """Run a bounded, non-shell probe command returning (returncode, combined_output, error)."""
    if _is_windows():
        batch_error = _validate_windows_batch_args(args)
        if batch_error is not None:
            return -1, "", batch_error

    try:
        completed = subprocess.run(
            args,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return -1, "", f"Timed out after {timeout:.0f}s while executing '{args[0]}'."
    except OSError as exc:
        return -1, "", f"Failed to execute '{args[0]}': {exc}"

    raw_bytes = (completed.stdout or b"") + b"\n" + (completed.stderr or b"")
    truncated = raw_bytes[:MAX_CAPTURE_BYTES]
    text = truncated.decode("utf-8", errors="replace").strip()
    return completed.returncode, text, None


def _is_windows(system_name: str | None = None) -> bool:
    return (system_name or platform.system()) == "Windows"


def _exe_names(base: str, system_name: str | None = None) -> tuple[str, ...]:
    if _is_windows(system_name):
        if base == "mvn":
            return ("mvn.cmd", "mvn.bat", "mvn.exe")
        if base == "mvnw":
            return ("mvnw.cmd", "mvnw.bat")
        return (f"{base}.exe", f"{base}.cmd", f"{base}.bat")
    return (base,)


def _find_tool_in_bin(bin_dir: Path, tool_base: str, system_name: str | None = None) -> Path | None:
    for name in _exe_names(tool_base, system_name):
        candidate = bin_dir / name
        if candidate.is_file():
            return candidate
    return None


def _resolve_java_home_and_exe(
    target_path: Path, system_name: str | None = None
) -> tuple[Path | None, Path | None]:
    """Accept a JDK/JRE home directory OR a direct java executable path."""
    path = target_path.expanduser()
    if path.is_file():
        exe = path.resolve()
        parent = exe.parent
        home = parent.parent if parent.name.lower() == "bin" else parent
        return home, exe
    if path.is_dir():
        resolved_dir = path.resolve()
        # Support passing either JAVA_HOME or JAVA_HOME/bin
        if resolved_dir.name.lower() == "bin":
            exe = _find_tool_in_bin(resolved_dir, "java", system_name)
            if exe:
                return resolved_dir.parent, exe
        bin_dir = resolved_dir / "bin"
        if bin_dir.is_dir():
            exe = _find_tool_in_bin(bin_dir, "java", system_name)
            if exe:
                return resolved_dir, exe
        # Handle jre/bin layout inside older JDKs or mac-like nested folders
        jre_bin = resolved_dir / "jre" / "bin"
        if jre_bin.is_dir():
            exe = _find_tool_in_bin(jre_bin, "java", system_name)
            if exe:
                return resolved_dir, exe
        return resolved_dir, None
    return None, None


def validate_java_installation(
    target_path: str | Path,
    source: str = "manual",
    timeout: float = DEFAULT_PROBE_TIMEOUT_SECONDS,
    system_name: str | None = None,
) -> JavaInstallation:
    """Validate a Java/JDK candidate using actual `java -version` and `javac -version` outputs."""
    input_path = Path(target_path)
    home_dir, java_exe = _resolve_java_home_and_exe(input_path, system_name)
    if java_exe is None or home_dir is None:
        return JavaInstallation(
            home_dir=str(input_path),
            java_executable="",
            javac_executable=None,
            jar_executable=None,
            jdeps_executable=None,
            jdeprscan_executable=None,
            kind="invalid",
            raw_version=None,
            major_version=None,
            vendor_summary=None,
            source=source,
            valid=False,
            diagnostics=(
                f"No runnable Java executable found under '{input_path}'. "
                "Select a JDK home directory containing bin/java (or bin\\java.exe on Windows).",
            ),
        )

    rc, out, err = _run_probe_command([str(java_exe), "-version"], timeout=timeout)
    if err is not None or rc != 0:
        detail = err or f"'{java_exe} -version' exited with code {rc}."
        return JavaInstallation(
            home_dir=str(home_dir),
            java_executable=str(java_exe),
            javac_executable=None,
            jar_executable=None,
            jdeps_executable=None,
            jdeprscan_executable=None,
            kind="invalid",
            raw_version=None,
            major_version=None,
            vendor_summary=None,
            source=source,
            valid=False,
            diagnostics=(
                f"Java executable validation failed for '{java_exe}': {detail}",
            ),
            raw_output=out,
        )

    raw_version, major, vendor_summary = parse_java_version_output(out)
    if raw_version is None or major is None:
        return JavaInstallation(
            home_dir=str(home_dir),
            java_executable=str(java_exe),
            javac_executable=None,
            jar_executable=None,
            jdeps_executable=None,
            jdeprscan_executable=None,
            kind="invalid",
            raw_version=None,
            major_version=None,
            vendor_summary=None,
            source=source,
            valid=False,
            diagnostics=(
                f"Could not parse Java version from actual output of '{java_exe} -version'. "
                "Directory names are not trusted; verify this is a genuine Java runtime.",
            ),
            raw_output=out,
        )

    bin_dir = java_exe.parent
    javac_exe = _find_tool_in_bin(bin_dir, "javac", system_name)
    jar_exe = _find_tool_in_bin(bin_dir, "jar", system_name)
    jdeps_exe = _find_tool_in_bin(bin_dir, "jdeps", system_name)
    jdeprscan_exe = _find_tool_in_bin(bin_dir, "jdeprscan", system_name)

    diagnostics: list[str] = []
    kind = "JRE"
    validated_javac: str | None = None

    if javac_exe is not None:
        c_rc, c_out, c_err = _run_probe_command([str(javac_exe), "-version"], timeout=timeout)
        c_raw, c_major = parse_javac_version_output(c_out)
        if c_err is None and c_rc == 0 and c_raw is not None:
            kind = "JDK"
            validated_javac = str(javac_exe)
            if c_major is not None and c_major != major:
                diagnostics.append(
                    f"Version mismatch between java ({raw_version}) and javac ({c_raw}) in '{home_dir}'."
                )
        else:
            diagnostics.append(
                f"Found '{javac_exe}' but `javac -version` failed ({c_err or f'exit {c_rc}'}); "
                "treating installation as JRE."
            )
    else:
        diagnostics.append(
            f"Installation at '{home_dir}' is a JRE (no javac compiler found). "
            "Full JDK installations are recommended for compilation and jdeps/jdeprscan inspection."
        )

    return JavaInstallation(
        home_dir=str(home_dir),
        java_executable=str(java_exe),
        javac_executable=validated_javac,
        jar_executable=str(jar_exe) if jar_exe else None,
        jdeps_executable=str(jdeps_exe) if jdeps_exe else None,
        jdeprscan_executable=str(jdeprscan_exe) if jdeprscan_exe else None,
        kind=kind,
        raw_version=raw_version,
        major_version=major,
        vendor_summary=vendor_summary,
        source=source,
        valid=True,
        diagnostics=tuple(diagnostics),
        raw_output=out,
    )


def _is_maven_wrapper_file(path: Path) -> bool:
    return path.name.lower() in {"mvnw", "mvnw.cmd", "mvnw.bat"}


def _read_wrapper_properties_version(project_root: Path) -> str | None:
    props = project_root / ".mvn" / "wrapper" / "maven-wrapper.properties"
    if not props.is_file():
        return None
    try:
        text = props.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip() == "distributionUrl":
            match = _WRAPPER_DIST_VER_RE.search(value.strip())
            if match:
                return match.group(1)
    return None


def discover_project_maven_wrappers(
    project_root: str | Path, system_name: str | None = None
) -> tuple[MavenInstallation, ...]:
    """Detect Maven wrapper scripts inside a selected project WITHOUT executing them."""
    root = Path(project_root).expanduser()
    if not root.is_dir():
        return ()
    resolved_root = root.resolve()
    props_version = _read_wrapper_properties_version(resolved_root)
    major_minor: tuple[int, int] | None = None
    if props_version:
        parts = props_version.split(".")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            major_minor = (int(parts[0]), int(parts[1]))

    found: list[MavenInstallation] = []
    candidates = ("mvnw.cmd", "mvnw") if _is_windows(system_name) else ("mvnw", "mvnw.cmd")
    for name in candidates:
        wrapper_path = resolved_root / name
        if wrapper_path.is_file():
            found.append(
                MavenInstallation(
                    home_dir=str(resolved_root),
                    mvn_executable=str(wrapper_path),
                    version=None,  # Not executed yet; properties version kept separately
                    major_minor=major_minor,
                    effective_java_version=None,
                    effective_java_major=None,
                    effective_java_home=None,
                    is_wrapper=True,
                    trusted_for_execution=False,
                    wrapper_properties_version=props_version,
                    source="project_wrapper",
                    valid=True,
                    diagnostics=(
                        "Detected project Maven wrapper. Wrappers can execute arbitrary project code "
                        "or download binaries and are NEVER executed automatically without explicit user approval.",
                    ),
                )
            )
            # Prefer platform-native wrapper first if present
            if (name == "mvnw.cmd" and _is_windows(system_name)) or (
                name == "mvnw" and not _is_windows(system_name)
            ):
                break
    return tuple(found)


def _resolve_maven_home_and_exe(
    target_path: Path, system_name: str | None = None
) -> tuple[Path | None, Path | None, bool]:
    """Accept a Maven home dir, bin/mvn(.cmd), or project wrapper path."""
    path = target_path.expanduser()
    if path.is_file():
        exe = path.resolve()
        is_wrapper = _is_maven_wrapper_file(exe)
        if is_wrapper:
            return exe.parent, exe, True
        parent = exe.parent
        home = parent.parent if parent.name.lower() == "bin" else parent
        return home, exe, False
    if path.is_dir():
        resolved_dir = path.resolve()
        if resolved_dir.name.lower() == "bin":
            exe = _find_tool_in_bin(resolved_dir, "mvn", system_name)
            if exe:
                return resolved_dir.parent, exe, False
        bin_dir = resolved_dir / "bin"
        if bin_dir.is_dir():
            exe = _find_tool_in_bin(bin_dir, "mvn", system_name)
            if exe:
                return resolved_dir, exe, False
        # Check if user manually selected a project directory containing a Maven wrapper
        wrapper = _find_tool_in_bin(resolved_dir, "mvnw", system_name)
        if wrapper:
            return resolved_dir, wrapper, True
        return resolved_dir, None, False
    return None, None, False


def build_isolated_toolchain_env(
    java_home: str | Path | None = None,
    maven_home: str | Path | None = None,
    base_env: dict[str, str] | None = None,
    system_name: str | None = None,
) -> dict[str, str]:
    """Construct a subprocess-only environment with isolated JAVA_HOME/MAVEN_HOME/PATH.

    Never mutates os.environ or global machine configuration.
    """
    env = dict(base_env if base_env is not None else os.environ)
    path_sep = ";" if _is_windows(system_name) else ":"
    prepend_dirs: list[str] = []

    if java_home:
        j_home = str(Path(java_home).resolve())
        env["JAVA_HOME"] = j_home
        prepend_dirs.append(str(Path(j_home) / "bin"))
    if maven_home:
        m_home = str(Path(maven_home).resolve())
        env["MAVEN_HOME"] = m_home
        env["M2_HOME"] = m_home
        prepend_dirs.append(str(Path(m_home) / "bin"))

    if prepend_dirs:
        existing_path = env.get("PATH", "")
        env["PATH"] = path_sep.join(prepend_dirs + ([existing_path] if existing_path else []))

    return env


def validate_maven_installation(
    target_path: str | Path,
    source: str = "manual",
    java_home_for_probe: str | Path | None = None,
    allow_execute_wrapper: bool = False,
    timeout: float = DEFAULT_PROBE_TIMEOUT_SECONDS,
    system_name: str | None = None,
) -> MavenInstallation:
    """Validate a Maven candidate via actual `mvn -version` output.

    Project wrappers (`mvnw`/`mvnw.cmd`) are NEVER executed unless `allow_execute_wrapper=True`.
    """
    input_path = Path(target_path)
    home_dir, mvn_exe, is_wrapper = _resolve_maven_home_and_exe(input_path, system_name)

    if mvn_exe is None:
        return MavenInstallation(
            home_dir=str(input_path),
            mvn_executable="",
            version=None,
            major_minor=None,
            effective_java_version=None,
            effective_java_major=None,
            effective_java_home=None,
            is_wrapper=False,
            trusted_for_execution=False,
            wrapper_properties_version=None,
            source=source,
            valid=False,
            diagnostics=(
                f"No Maven executable found under '{input_path}'. "
                "Select a Maven home directory containing bin/mvn (or bin\\mvn.cmd on Windows), "
                "or a project containing a Maven wrapper.",
            ),
        )

    props_version = _read_wrapper_properties_version(home_dir) if (is_wrapper and home_dir) else None
    if is_wrapper and not allow_execute_wrapper:
        major_minor: tuple[int, int] | None = None
        if props_version:
            parts = props_version.split(".")
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                major_minor = (int(parts[0]), int(parts[1]))
        return MavenInstallation(
            home_dir=str(home_dir) if home_dir else None,
            mvn_executable=str(mvn_exe),
            version=None,
            major_minor=major_minor,
            effective_java_version=None,
            effective_java_major=None,
            effective_java_home=None,
            is_wrapper=True,
            trusted_for_execution=False,
            wrapper_properties_version=props_version,
            source=source,
            valid=True,
            diagnostics=(
                f"Maven wrapper '{mvn_exe}' was registered without execution. "
                "Explicit user approval is required before executing any project wrapper.",
            ),
        )

    probe_env = build_isolated_toolchain_env(
        java_home=java_home_for_probe,
        maven_home=home_dir if not is_wrapper else None,
        system_name=system_name,
    )
    rc, out, err = _run_probe_command([str(mvn_exe), "-version"], env=probe_env, timeout=timeout)
    if err is not None or rc != 0:
        detail = err or f"'{mvn_exe} -version' exited with code {rc}."
        return MavenInstallation(
            home_dir=str(home_dir) if home_dir else None,
            mvn_executable=str(mvn_exe),
            version=None,
            major_minor=None,
            effective_java_version=None,
            effective_java_major=None,
            effective_java_home=None,
            is_wrapper=is_wrapper,
            trusted_for_execution=allow_execute_wrapper if is_wrapper else True,
            wrapper_properties_version=props_version,
            source=source,
            valid=False,
            diagnostics=(
                f"Maven executable validation failed for '{mvn_exe}': {detail}",
            ),
            raw_output=out,
        )

    parsed = parse_maven_version_output(out)
    if not parsed["version"]:
        return MavenInstallation(
            home_dir=str(home_dir) if home_dir else None,
            mvn_executable=str(mvn_exe),
            version=None,
            major_minor=None,
            effective_java_version=parsed["effective_java_version"],
            effective_java_major=parsed["effective_java_major"],
            effective_java_home=parsed["effective_java_home"],
            is_wrapper=is_wrapper,
            trusted_for_execution=allow_execute_wrapper if is_wrapper else True,
            wrapper_properties_version=props_version,
            source=source,
            valid=False,
            diagnostics=(
                f"Could not parse Apache Maven version from actual output of '{mvn_exe} -version'. "
                "Directory names are not trusted; verify this is a valid Apache Maven installation.",
            ),
            raw_output=out,
        )

    raw_home = parsed["maven_home"]
    if raw_home:
        candidate_home = Path(raw_home)
        resolved_home = str(candidate_home.resolve()) if candidate_home.exists() else raw_home
    else:
        resolved_home = str(home_dir) if home_dir else None
    return MavenInstallation(
        home_dir=resolved_home,
        mvn_executable=str(mvn_exe),
        version=parsed["version"],
        major_minor=parsed["major_minor"],
        effective_java_version=parsed["effective_java_version"],
        effective_java_major=parsed["effective_java_major"],
        effective_java_home=parsed["effective_java_home"],
        is_wrapper=is_wrapper,
        trusted_for_execution=allow_execute_wrapper if is_wrapper else True,
        wrapper_properties_version=props_version,
        source=source,
        valid=True,
        diagnostics=(),
        raw_output=out,
    )


def minimum_java_for_maven(major_minor: tuple[int, int] | None) -> int | None:
    """Return the minimum Java major version required to run a given Maven release."""
    if major_minor is None:
        return None
    major, minor = major_minor
    if major >= 4:
        return 17
    if major == 3 and minor >= 9:
        return 8
    if major == 3 and minor >= 8:
        return 7
    if major == 3:
        return 7
    return None


def validate_toolchain_combination(
    java: JavaInstallation | None,
    maven: MavenInstallation | None,
    profile_target_java_major: int | None = None,
    run_live_maven_check: bool = True,
    allow_execute_wrapper: bool = False,
    system_name: str | None = None,
) -> ToolchainCompatibilityResult:
    """Validate compatibility between a selected Java installation and Maven installation."""
    errors: list[str] = []
    warnings: list[str] = []

    if java is None:
        errors.append("No Java/JDK installation is configured for this profile.")
    elif not java.valid:
        errors.append(
            f"Configured Java installation at '{java.home_dir}' is invalid: "
            + ("; ".join(java.diagnostics) or "unknown error")
        )
    else:
        if java.kind != "JDK":
            warnings.append(
                f"Configured Java at '{java.home_dir}' is a {java.kind}, not a full JDK; "
                "compiler and JDK compatibility tools (javac, jdeps, jdeprscan) may be unavailable."
            )
        if profile_target_java_major is not None and java.major_version != profile_target_java_major:
            errors.append(
                f"Profile targets Java {profile_target_java_major}, but selected Java at "
                f"'{java.home_dir}' reported version {java.raw_version} (Java {java.major_version})."
            )

    if maven is None:
        errors.append("No Maven installation is configured for this profile.")
    elif not maven.valid:
        errors.append(
            f"Configured Maven installation at '{maven.mvn_executable or maven.home_dir}' is invalid: "
            + ("; ".join(maven.diagnostics) or "unknown error")
        )

    effective_mvn = maven
    if (
        java is not None
        and java.valid
        and maven is not None
        and maven.valid
    ):
        # Check static Maven-vs-JDK minimum requirement first
        req_java = minimum_java_for_maven(maven.major_minor)
        if req_java is not None and java.major_version is not None and java.major_version < req_java:
            ver_label = maven.version or maven.wrapper_properties_version or "unknown"
            errors.append(
                f"Incompatible toolchain pairing: Apache Maven {ver_label} requires Java {req_java}+ "
                f"and cannot run with Java {java.major_version} ({java.raw_version}). "
                "Select Apache Maven 3.9.x or 3.8.x for Java 8 profiles."
            )

        if maven.is_wrapper and not allow_execute_wrapper:
            warnings.append(
                f"Selected Maven is a project wrapper ('{maven.mvn_executable}'). "
                "Live `mvn -version` verification was skipped until explicit user approval is granted."
            )
        elif run_live_maven_check and not errors:
            live = validate_maven_installation(
                maven.mvn_executable,
                source=maven.source,
                java_home_for_probe=java.home_dir,
                allow_execute_wrapper=allow_execute_wrapper,
                system_name=system_name,
            )
            effective_mvn = live
            if not live.valid:
                errors.append(
                    f"Maven failed to run under selected Java {java.raw_version} ('{java.home_dir}'): "
                    + ("; ".join(live.diagnostics) or "mvn -version failed")
                )
            else:
                live_req = minimum_java_for_maven(live.major_minor)
                if live_req is not None and java.major_version is not None and java.major_version < live_req:
                    errors.append(
                        f"Incompatible toolchain pairing: Apache Maven {live.version} requires Java {live_req}+ "
                        f"and cannot run with Java {java.major_version}."
                    )
                if (
                    live.effective_java_major is not None
                    and java.major_version is not None
                    and live.effective_java_major != java.major_version
                ):
                    errors.append(
                        f"Maven effective JVM mismatch: profile selected Java {java.major_version} "
                        f"({java.raw_version} at '{java.home_dir}'), but `mvn -version` reported "
                        f"Java {live.effective_java_major} ({live.effective_java_version} at "
                        f"'{live.effective_java_home}')."
                    )

    is_compatible = len(errors) == 0
    is_unverified_wrapper = (
        effective_mvn is not None
        and effective_mvn.is_wrapper
        and not effective_mvn.trusted_for_execution
    )
    verified_for_execution = (
        is_compatible
        and java is not None
        and java.valid
        and effective_mvn is not None
        and effective_mvn.valid
        and not is_unverified_wrapper
        and effective_mvn.version is not None
    )

    return ToolchainCompatibilityResult(
        compatible=is_compatible,
        java=java,
        maven=effective_mvn,
        effective_java_executable=(java.java_executable if (java and java.valid) else None),
        effective_javac_executable=(java.javac_executable if (java and java.valid) else None),
        effective_mvn_executable=(
            effective_mvn.mvn_executable if (effective_mvn and effective_mvn.valid) else None
        ),
        effective_maven_java_version=(
            effective_mvn.effective_java_version if effective_mvn else None
        ),
        effective_maven_java_major=(
            effective_mvn.effective_java_major if effective_mvn else None
        ),
        effective_maven_java_home=(
            effective_mvn.effective_java_home if effective_mvn else None
        ),
        verified_for_execution=verified_for_execution,
        errors=tuple(errors),
        warnings=tuple(warnings),
    )


def _iter_subdirs_containing_bin(parent_dirs: Iterable[Path], tool_base: str, system_name: str | None) -> list[Path]:
    """Scan parent vendor/tools directories up to depth 2 for directories containing bin/<tool>."""
    discovered: list[Path] = []
    for base in parent_dirs:
        if not base.is_dir():
            continue
        if _find_tool_in_bin(base / "bin", tool_base, system_name):
            discovered.append(base)
        try:
            children = sorted(base.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in children:
            if not child.is_dir():
                continue
            if _find_tool_in_bin(child / "bin", tool_base, system_name):
                discovered.append(child)
                continue
            # One additional level for archives extracted into <tool-dir>/<inner-folder>/bin
            try:
                grandchildren = sorted(child.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for grand in grandchildren:
                if grand.is_dir() and _find_tool_in_bin(grand / "bin", tool_base, system_name):
                    discovered.append(grand)
    return discovered


def _standard_java_roots(system_name: str | None = None, env: dict[str, str] | None = None) -> list[Path]:
    effective_env = env if env is not None else os.environ
    if _is_windows(system_name):
        roots = [
            Path(r"C:\Program Files\Eclipse Adoptium"),
            Path(r"C:\Program Files\Java"),
            Path(r"C:\Program Files\Microsoft"),
            Path(r"C:\Program Files\Zulu"),
            Path(r"C:\Program Files\Amazon Corretto"),
            Path(r"C:\Program Files\BellSoft"),
            Path(r"C:\Program Files\Semeru"),
            Path(r"C:\tools"),
        ]
        local_app_data = effective_env.get("LOCALAPPDATA")
        if local_app_data:
            roots.append(Path(local_app_data) / "Programs" / "Eclipse Adoptium")
        return roots
    return [
        Path("/usr/lib/jvm"),
        Path("/usr/java"),
        Path("/opt/java"),
        Path("/opt"),
    ]


def _standard_maven_roots(system_name: str | None = None, env: dict[str, str] | None = None) -> list[Path]:
    effective_env = env if env is not None else os.environ
    if _is_windows(system_name):
        roots = [
            Path(r"C:\Program Files\Apache"),
            Path(r"C:\Program Files\Maven"),
            Path(r"C:\apache-maven"),
            Path(r"C:\tools"),
        ]
        local_app_data = effective_env.get("LOCALAPPDATA")
        if local_app_data:
            roots.append(Path(local_app_data) / "Programs" / "Apache")
        return roots
    return [
        Path("/usr/share/maven"),
        Path("/opt/maven"),
        Path("/opt"),
    ]


def _parse_extra_search_dirs(
    extra_search_dirs: Iterable[str | Path],
    env: dict[str, str],
    system_name: str | None = None,
) -> list[Path]:
    """Collect configured and env-provided bounded discovery directories (never unrestricted scans)."""
    roots: list[Path] = []
    seen: set[str] = set()
    sep = ";" if _is_windows(system_name) else ":"

    env_dirs_raw = env.get("JAE_TOOL_SEARCH_DIRS", "")
    env_dirs = [part.strip() for part in env_dirs_raw.split(sep) if part.strip()]

    for raw in [*extra_search_dirs, *env_dirs]:
        text = str(raw).strip()
        if not text:
            continue
        candidate = Path(text).expanduser()
        key = str(candidate).lower() if _is_windows(system_name) else str(candidate)
        if key not in seen:
            seen.add(key)
            roots.append(candidate)
    return roots


def discover_toolchains(
    explicit_java_paths: Iterable[str | Path] = (),
    explicit_maven_paths: Iterable[str | Path] = (),
    app_tools_dir: Path | None = None,
    extra_search_dirs: Iterable[str | Path] = (),
    project_root: Path | None = None,
    env: dict[str, str] | None = None,
    include_standard_locations: bool = True,
    system_name: str | None = None,
) -> DiscoveryReport:
    """Discover and validate all Java and Maven candidates from every configured source.

    Discovery priority (for source attribution when paths deduplicate):
      1. explicit settings / manual selections
      2. environment variables (JAVA_HOME / MAVEN_HOME / M2_HOME)
      3. PATH
      4. app-managed per-user tools directory
      5. configured additional discovery directories (bounded depth <= 2)
      6. standard OS installation directories
    Project Maven wrappers are detected safely without executing them.
    """
    effective_env = env if env is not None else os.environ
    java_raw_candidates: list[tuple[Path, str]] = []
    maven_raw_candidates: list[tuple[Path, str]] = []

    # 1. Explicit / manual paths
    for p in explicit_java_paths:
        if str(p).strip():
            java_raw_candidates.append((Path(p), "explicit"))
    for p in explicit_maven_paths:
        if str(p).strip():
            maven_raw_candidates.append((Path(p), "explicit"))

    # 2. Environment variables
    if effective_env.get("JAVA_HOME"):
        java_raw_candidates.append((Path(effective_env["JAVA_HOME"]), "env:JAVA_HOME"))
    if effective_env.get("MAVEN_HOME"):
        maven_raw_candidates.append((Path(effective_env["MAVEN_HOME"]), "env:MAVEN_HOME"))
    if effective_env.get("M2_HOME"):
        maven_raw_candidates.append((Path(effective_env["M2_HOME"]), "env:M2_HOME"))

    # 3. PATH
    path_var = effective_env.get("PATH", "")
    for java_name in _exe_names("java", system_name):
        found = shutil.which(java_name, path=path_var)
        if found:
            java_raw_candidates.append((Path(found), "PATH"))
            break
    for mvn_name in _exe_names("mvn", system_name):
        found = shutil.which(mvn_name, path=path_var)
        if found:
            maven_raw_candidates.append((Path(found), "PATH"))
            break

    # 4. App-managed per-user tools directory
    if app_tools_dir is not None and app_tools_dir.is_dir():
        for j_dir in _iter_subdirs_containing_bin([app_tools_dir], "java", system_name):
            java_raw_candidates.append((j_dir, "app_managed"))
        for m_dir in _iter_subdirs_containing_bin([app_tools_dir], "mvn", system_name):
            maven_raw_candidates.append((m_dir, "app_managed"))

    # 5. Configurable additional discovery directories (bounded depth <= 2)
    configured_dirs = _parse_extra_search_dirs(extra_search_dirs, effective_env, system_name)
    if configured_dirs:
        for j_dir in _iter_subdirs_containing_bin(configured_dirs, "java", system_name):
            java_raw_candidates.append((j_dir, "configured_search_dir"))
        for m_dir in _iter_subdirs_containing_bin(configured_dirs, "mvn", system_name):
            maven_raw_candidates.append((m_dir, "configured_search_dir"))

    # 6. Standard OS locations
    if include_standard_locations:
        for j_dir in _iter_subdirs_containing_bin(
            _standard_java_roots(system_name, effective_env), "java", system_name
        ):
            java_raw_candidates.append((j_dir, "standard_location"))
        for m_dir in _iter_subdirs_containing_bin(
            _standard_maven_roots(system_name, effective_env), "mvn", system_name
        ):
            maven_raw_candidates.append((m_dir, "standard_location"))

    # Deduplicate and validate Java candidates
    seen_java: set[str] = set()
    valid_javas: list[JavaInstallation] = []
    invalid_javas: list[JavaInstallation] = []

    for candidate_path, source in java_raw_candidates:
        home_dir, java_exe = _resolve_java_home_and_exe(candidate_path, system_name)
        dedup_key = str(java_exe or candidate_path.expanduser()).lower() if _is_windows(system_name) else str(java_exe or candidate_path.expanduser())
        if dedup_key in seen_java:
            continue
        seen_java.add(dedup_key)

        result = validate_java_installation(candidate_path, source=source, system_name=system_name)
        if result.valid:
            valid_javas.append(result)
        else:
            invalid_javas.append(result)

    # Pick a valid Java home if available to help probe Maven installations when JAVA_HOME is unset
    probe_java_home = valid_javas[0].home_dir if valid_javas else None

    seen_maven: set[str] = set()
    valid_mavens: list[MavenInstallation] = []
    invalid_mavens: list[MavenInstallation] = []

    for candidate_path, source in maven_raw_candidates:
        _, mvn_exe, _ = _resolve_maven_home_and_exe(candidate_path, system_name)
        dedup_key = str(mvn_exe or candidate_path.expanduser()).lower() if _is_windows(system_name) else str(mvn_exe or candidate_path.expanduser())
        if dedup_key in seen_maven:
            continue
        seen_maven.add(dedup_key)

        result = validate_maven_installation(
            candidate_path,
            source=source,
            java_home_for_probe=probe_java_home,
            allow_execute_wrapper=False,
            system_name=system_name,
        )
        if result.valid:
            valid_mavens.append(result)
        else:
            invalid_mavens.append(result)

    wrappers = (
        discover_project_maven_wrappers(project_root, system_name=system_name)
        if project_root is not None
        else ()
    )

    return DiscoveryReport(
        java_candidates=tuple(valid_javas),
        invalid_java_candidates=tuple(invalid_javas),
        maven_candidates=tuple(valid_mavens),
        invalid_maven_candidates=tuple(invalid_mavens),
        project_wrappers=wrappers,
    )
