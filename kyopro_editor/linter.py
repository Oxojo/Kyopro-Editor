"""Real-time C++ diagnostics by running ``g++ -fsyntax-only`` on the buffer.

The source text is passed on stdin, so unsaved edits are checked without
touching the user's files.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .diagnostics import Diagnostic
from .runner import decode_output, run_process

MAX_DIAGNOSTICS = 200
LINT_TIMEOUT_S = 20.0
LINT_MAX_OUTPUT = 1024 * 1024

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_DIAG_RE = re.compile(
    r"^(?P<file>.*?):(?P<line>\d+):(?P<col>\d+):\s*"
    r"(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.*)$"
)
_DIAG_NO_COL_RE = re.compile(
    r"^(?P<file>.*?):(?P<line>\d+):\s*"
    r"(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.*)$"
)


@dataclass(frozen=True)
class LintRequest:
    compiler: str
    flags: tuple[str, ...]
    text: str
    cwd: Path
    timeout_s: float = LINT_TIMEOUT_S
    pch_include_dir: Path | None = None


@dataclass
class LintResult:
    diagnostics: list[Diagnostic] = field(default_factory=list)
    raw: str = ""
    error: str | None = None
    cancelled: bool = False


def parse_diagnostics(
    output: str, max_items: int = MAX_DIAGNOSTICS
) -> list[Diagnostic]:
    """Parse GCC's ``path:line:col: error: ...`` lines."""
    diagnostics: list[Diagnostic] = []
    seen: set[tuple[int, int, str, str]] = set()

    for raw_line in output.splitlines():
        line = _ANSI_RE.sub("", raw_line)
        match = _DIAG_RE.match(line)
        if match:
            column = int(match.group("col"))
        else:
            match = _DIAG_NO_COL_RE.match(line)
            column = 1
        if not match:
            continue

        file_name = match.group("file").strip()
        if file_name not in ("<stdin>", "-"):
            continue  # diagnostics inside included headers cannot be mapped here

        severity_raw = match.group("sev")
        if severity_raw == "note":
            continue
        severity = "error" if "error" in severity_raw else "warning"

        line_no = max(1, int(match.group("line")))
        column = max(1, column)
        message = match.group("msg").strip()
        if not message:
            continue
        key = (line_no, column, severity, message)
        if key in seen:
            continue
        seen.add(key)
        diagnostics.append(Diagnostic(line_no, column, severity, message))
        if len(diagnostics) >= max_items:
            break

    diagnostics.sort(key=lambda item: (item.line, item.column))
    return diagnostics


def lint_argv(request: LintRequest) -> list[str]:
    argv = [request.compiler]
    if request.pch_include_dir is not None:
        argv.extend(["-I", str(request.pch_include_dir)])
    argv.extend(request.flags)
    argv.extend(
        [
            "-fsyntax-only",
            "-fdiagnostics-color=never",
            "-fmax-errors=50",
            "-x",
            "c++",
            "-",
        ]
    )
    return argv


def lint_source(
    request: LintRequest, cancel: threading.Event | None = None
) -> LintResult:
    cancel = cancel or threading.Event()
    argv = lint_argv(request)
    outcome = run_process(
        argv,
        cwd=request.cwd,
        timeout_s=request.timeout_s,
        cancel=cancel,
        stdin_bytes=request.text.encode("utf-8"),
        max_output=LINT_MAX_OUTPUT,
    )
    raw = decode_output(outcome.stderr)

    if outcome.error:
        return LintResult(raw=raw, error=outcome.error)
    if outcome.cancelled:
        return LintResult(raw=raw, cancelled=True)
    if outcome.timed_out:
        return LintResult(raw=raw, error="構文チェックがタイムアウトしました")
    return LintResult(diagnostics=parse_diagnostics(raw), raw=raw)


class LintWorker(QThread):
    """Runs :func:`lint_source` off the UI thread."""

    completed = Signal(object)

    def __init__(self, request: LintRequest, parent=None) -> None:
        super().__init__(parent)
        self.request = request
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            result = lint_source(self.request, self._cancel)
        except Exception as exc:  # pragma: no cover - defensive
            result = LintResult(error=f"{type(exc).__name__}: {exc}")
        self.completed.emit(result)
