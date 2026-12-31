"""Consent-gated, bounded, cancellable subprocess runner with child-tree termination (T07)."""

from __future__ import annotations

import dataclasses
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Sequence

from java_architecture_explorer.core.redaction import SecretRedactor

DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_MAX_OUTPUT_BYTES = 10 * 1024 * 1024  # 10 MiB


class ConsentRequiredError(PermissionError):
    """Raised when an untrusted tool execution is attempted without explicit user approval."""


class CancellationToken:
    """Thread-safe cooperative cancellation token for long-running analyses and subprocesses."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()


@dataclasses.dataclass(frozen=True)
class ConsentGate:
    """Explicit user authorization record for executing Maven or JDK tools on project inputs."""

    tool_name: str
    approved: bool
    risk_disclosure: str = (
        "Executing Maven plugins, wrappers, or JDK tools against untrusted project data "
        "can run arbitrary project code. Offline mode is not a security sandbox."
    )

    def require_approval(self) -> None:
        if not self.approved:
            raise ConsentRequiredError(
                f"Execution of '{self.tool_name}' blocked: explicit user approval is required. "
                f"{self.risk_disclosure}"
            )


@dataclasses.dataclass(frozen=True)
class SubprocessResult:
    """Captured bounded result from a safe subprocess execution."""

    command: tuple[str, ...]
    redacted_command: str
    cwd: str
    returncode: int
    stdout: str
    stderr: str
    truncated: bool
    timed_out: bool
    cancelled: bool
    duration_seconds: float


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    """Terminate a subprocess and all of its child processes cleanly across Windows and POSIX."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                shell=False,
                check=False,
            )
        except Exception:
            pass
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            proc.kill()


def _bounded_stream_reader(
    stream: Any,
    limit_bytes: int,
    chunks: list[bytes],
    flag: list[bool],
) -> None:
    total = 0
    try:
        while True:
            data = stream.read(16384)
            if not data:
                break
            remaining = limit_bytes - total
            if remaining > 0:
                chunks.append(data[:remaining])
                total += min(len(data), remaining)
            if len(data) > remaining:
                flag[0] = True
    finally:
        try:
            stream.close()
        except Exception:
            pass


def run_safe_subprocess(
    args: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
    cancel_token: CancellationToken | None = None,
    consent_gate: ConsentGate | None = None,
    redactor: SecretRedactor | None = None,
) -> SubprocessResult:
    """Execute a subprocess using argument arrays, explicit cwd/env, timeout, bounds, and cancel."""
    if consent_gate is not None:
        consent_gate.require_approval()

    cmd_list = [str(a) for a in args]
    if not cmd_list:
        raise ValueError("Subprocess argument list must not be empty.")

    effective_redactor = redactor or SecretRedactor()
    redacted_cmd = effective_redactor.redact_text(" ".join(cmd_list))
    resolved_cwd = str(cwd.resolve())

    if cancel_token is not None and cancel_token.is_cancelled:
        return SubprocessResult(
            command=tuple(cmd_list),
            redacted_command=redacted_cmd,
            cwd=resolved_cwd,
            returncode=-1,
            stdout="",
            stderr="",
            truncated=False,
            timed_out=False,
            cancelled=True,
            duration_seconds=0.0,
        )

    popen_kwargs: dict[str, Any] = {
        "cwd": resolved_cwd,
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "shell": False,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    start = time.monotonic()
    proc = subprocess.Popen(cmd_list, **popen_kwargs)

    stdout_chunks: list[bytes] = []
    stderr_chunks: list[bytes] = []
    stdout_trunc = [False]
    stderr_trunc = [False]
    per_stream_limit = max(1024, max_output_bytes // 2)

    t_out = threading.Thread(
        target=_bounded_stream_reader,
        args=(proc.stdout, per_stream_limit, stdout_chunks, stdout_trunc),
        daemon=True,
    )
    t_err = threading.Thread(
        target=_bounded_stream_reader,
        args=(proc.stderr, per_stream_limit, stderr_chunks, stderr_trunc),
        daemon=True,
    )
    t_out.start()
    t_err.start()

    timed_out = False
    cancelled = False
    while proc.poll() is None:
        if cancel_token is not None and cancel_token.is_cancelled:
            cancelled = True
            _terminate_process_tree(proc)
            break
        if (time.monotonic() - start) >= timeout_seconds:
            timed_out = True
            _terminate_process_tree(proc)
            break
        time.sleep(0.05)

    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _terminate_process_tree(proc)
        proc.wait(timeout=5)

    t_out.join(timeout=2)
    t_err.join(timeout=2)
    duration = time.monotonic() - start

    out_text = b"".join(stdout_chunks).decode("utf-8", errors="replace")
    err_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
    truncated = stdout_trunc[0] or stderr_trunc[0]
    if stdout_trunc[0]:
        out_text += "\n... [OUTPUT TRUNCATED AT BOUNDED LIMIT]"
    if stderr_trunc[0]:
        err_text += "\n... [OUTPUT TRUNCATED AT BOUNDED LIMIT]"

    out_text = effective_redactor.redact_text(out_text)
    err_text = effective_redactor.redact_text(err_text)

    return SubprocessResult(
        command=tuple(cmd_list),
        redacted_command=redacted_cmd,
        cwd=resolved_cwd,
        returncode=(proc.returncode if proc.returncode is not None else -1),
        stdout=out_text,
        stderr=err_text,
        truncated=truncated,
        timed_out=timed_out,
        cancelled=cancelled,
        duration_seconds=round(duration, 4),
    )
