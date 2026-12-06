"""Compile & run engine.

The heavy lifting happens in :func:`execute`, which is a plain synchronous
function so it can run inside a ``QThread`` (or be unit-tested directly).
It never touches Qt widgets, and it never blocks the UI thread.
"""

from __future__ import annotations

import hashlib
import locale
import logging
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)

MAX_OUTPUT_BYTES = 4 * 1024 * 1024
COMPILE_TIMEOUT_S = 120.0

STATUS_OK = "OK"
STATUS_CE = "CE"
STATUS_RE = "RE"
STATUS_TLE = "TLE"
STATUS_OLE = "OLE"
STATUS_CANCELLED = "CANCELLED"
STATUS_ERROR = "ERROR"

StageCallback = Callable[[str], None]


@dataclass(frozen=True)
class RunRequest:
    compiler: str
    flags: tuple[str, ...]
    source: Path
    binary: Path
    workdir: Path
    stdin_text: str = ""
    timeout_ms: int = 3000
    pch_dir: Path | None = None


@dataclass
class RunResult:
    status: str
    exit_code: int | None = None
    elapsed_ms: int = 0
    compile_ms: int = 0
    stdout: str = ""
    stderr: str = ""
    message: str = ""


class _Buffer:
    """Byte buffer with a hard cap so runaway output cannot eat memory."""

    def __init__(self, limit: int) -> None:
        self.data = bytearray()
        self.limit = limit
        self.overflow = False

    def add(self, chunk: bytes) -> None:
        if self.overflow or not chunk:
            return
        remaining = self.limit - len(self.data)
        if remaining <= 0:
            self.overflow = True
            return
        self.data.extend(chunk[:remaining])
        if len(chunk) > remaining:
            self.overflow = True


class _Outcome:
    __slots__ = ("returncode", "stdout", "stderr", "cancelled", "timed_out", "overflow", "error")

    def __init__(self) -> None:
        self.returncode: int | None = None
        self.stdout = b""
        self.stderr = b""
        self.cancelled = False
        self.timed_out = False
        self.overflow = False
        self.error: str | None = None


def decode_output(data: bytes) -> str:
    if not data:
        return ""
    encodings = ["utf-8"]
    preferred = locale.getpreferredencoding(False)
    if preferred and preferred.lower() not in ("utf-8", "utf8"):
        encodings.append(preferred)
    encodings.append("cp932")
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _pump(pipe, buffer: _Buffer, overflow: threading.Event) -> None:
    try:
        while True:
            chunk = pipe.read(65536)
            if not chunk:
                break
            buffer.add(chunk)
            if buffer.overflow:
                overflow.set()
                break
    except (OSError, ValueError):
        pass
    finally:
        try:
            pipe.close()
        except (OSError, ValueError):
            pass


def _feed_stdin(pipe, data: bytes) -> None:
    if pipe is None:
        return
    try:
        if data:
            pipe.write(data)
            pipe.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass
    finally:
        try:
            pipe.close()
        except (BrokenPipeError, OSError, ValueError):
            pass


def kill_process_tree(process: subprocess.Popen) -> None:
    """Kill a process *and its children* (the program may spawn threads/processes)."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        process.kill()
    except (OSError, ProcessLookupError):
        pass


def run_process(
    argv: list[str],
    *,
    cwd: Path,
    timeout_s: float,
    cancel: threading.Event,
    stdin_bytes: bytes = b"",
    max_output: int = MAX_OUTPUT_BYTES,
) -> _Outcome:
    outcome = _Outcome()

    popen_kwargs: dict = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(
            subprocess, "CREATE_NO_WINDOW", 0
        ) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    try:
        process = subprocess.Popen(
            argv,
            cwd=str(cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **popen_kwargs,
        )
    except FileNotFoundError:
        outcome.error = f"コマンドが見つかりません: {argv[0]}"
        return outcome
    except OSError as exc:
        outcome.error = f"プロセスを起動できませんでした: {exc}"
        return outcome

    out_buffer = _Buffer(max_output)
    err_buffer = _Buffer(max_output)
    overflow = threading.Event()
    readers = [
        threading.Thread(target=_pump, args=(process.stdout, out_buffer, overflow), daemon=True),
        threading.Thread(target=_pump, args=(process.stderr, err_buffer, overflow), daemon=True),
    ]
    for reader in readers:
        reader.start()
    threading.Thread(target=_feed_stdin, args=(process.stdin, stdin_bytes), daemon=True).start()

    started = time.perf_counter()
    deadline = started + timeout_s
    while True:
        if cancel.is_set():
            outcome.cancelled = True
            break
        if overflow.is_set():
            outcome.overflow = True
            break
        if process.poll() is not None:
            break
        if time.perf_counter() >= deadline:
            outcome.timed_out = True
            break
        time.sleep(0.005)

    if outcome.cancelled or outcome.timed_out or outcome.overflow:
        kill_process_tree(process)

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        kill_process_tree(process)
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass

    for reader in readers:
        reader.join(timeout=2)

    outcome.returncode = process.returncode
    outcome.stdout = bytes(out_buffer.data)
    outcome.stderr = bytes(err_buffer.data)
    outcome.overflow = outcome.overflow or out_buffer.overflow or err_buffer.overflow
    return outcome


def _try_unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        # A stale, locked binary will surface as a compile error instead.
        pass


PCH_VERSION = "1"
_PCH_INCLUDE_RE = re.compile(
    rb"^[ \t]*#[ \t]*include[ \t]*[<\"]bits/stdc\+\+\.h[>\"]",
    re.MULTILINE,
)


def source_uses_bits_header(path: Path) -> bool:
    """Whether the source really includes bits/stdc++.h (not just a comment)."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return False
    return bool(_PCH_INCLUDE_RE.search(data))


def pch_paths(
    compiler: str, flags: tuple[str, ...], pch_dir: Path
) -> tuple[Path, Path, str]:
    """Return (header, gch, resolved compiler) for the current flags."""
    pch_dir = Path(pch_dir)
    resolved = shutil.which(compiler) or compiler
    try:
        compiler_mtime = Path(resolved).stat().st_mtime_ns
    except OSError:
        compiler_mtime = 0
    key = hashlib.sha256(
        f"{PCH_VERSION}|{resolved}|{compiler_mtime}|{chr(31).join(flags)}".encode(
            "utf-8"
        )
    ).hexdigest()[:20]
    header = pch_dir / f"stdcxx-{key}.hpp"
    return header, Path(str(header) + ".gch"), resolved


def pch_ready(compiler: str, flags: tuple[str, ...], pch_dir: Path) -> bool:
    _header, gch, _resolved = pch_paths(compiler, flags, pch_dir)
    try:
        return gch.is_file() and gch.stat().st_size > 0
    except OSError:
        return False


def ensure_pch(
    compiler: str,
    flags: tuple[str, ...],
    pch_dir: Path,
    cancel: threading.Event,
) -> Path | None:
    """Build/reuse a PCH for bits/stdc++.h. Returns its header path."""
    pch_dir = Path(pch_dir)
    header, gch, resolved = pch_paths(compiler, flags, pch_dir)

    try:
        if gch.is_file() and gch.stat().st_size > 0:
            return header
    except OSError:
        pass

    try:
        pch_dir.mkdir(parents=True, exist_ok=True)
        header.write_text("#include <bits/stdc++.h>\n", encoding="utf-8")
    except OSError as exc:
        log.debug("could not prepare PCH header: %s", exc)
        return None

    temporary = Path(str(gch) + ".tmp")
    try:
        temporary.unlink()
    except OSError:
        pass

    outcome = run_process(
        [
            resolved,
            *flags,
            "-x",
            "c++-header",
            str(header),
            "-o",
            str(temporary),
        ],
        cwd=pch_dir,
        timeout_s=120.0,
        cancel=cancel,
        stdin_bytes=b"",
        max_output=1024 * 1024,
    )
    ok = (
        outcome.error is None
        and not outcome.cancelled
        and not outcome.timed_out
        and outcome.returncode == 0
    )
    if not ok:
        log.debug(
            "PCH build failed: %s", decode_output(outcome.stderr)[:500]
        )
        try:
            temporary.unlink()
        except OSError:
            pass
        return None

    try:
        if not temporary.is_file() or temporary.stat().st_size == 0:
            return None
        os.replace(temporary, gch)
    except OSError as exc:
        log.debug("could not install PCH: %s", exc)
        try:
            temporary.unlink()
        except OSError:
            pass
        return None
    return header


def execute(
    request: RunRequest,
    cancel: threading.Event | None = None,
    on_stage: StageCallback | None = None,
) -> RunResult:
    """Compile ``request.source`` and run it with ``request.stdin_text``."""
    cancel = cancel or threading.Event()
    stage = on_stage or (lambda _name: None)

    try:
        request.binary.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return RunResult(STATUS_ERROR, message=f"作業ディレクトリを作成できません: {exc}")

    _try_unlink(request.binary)

    # ---- optional precompiled header -----------------------------------
    pch_header: Path | None = None
    if request.pch_dir is not None and source_uses_bits_header(request.source):
        stage("pch")
        pch_header = ensure_pch(
            request.compiler, request.flags, request.pch_dir, cancel
        )
        if cancel.is_set():
            return RunResult(
                STATUS_CANCELLED, message="PCH の準備をキャンセルしました"
            )

    # ---- compile -------------------------------------------------------
    stage("compile")
    compile_cmd = [request.compiler, *request.flags]
    if pch_header is not None:
        compile_cmd.extend(["-include", str(pch_header)])
    compile_cmd.extend([str(request.source), "-o", str(request.binary)])
    if cancel.is_set():
        return RunResult(STATUS_CANCELLED, message="コンパイル前にキャンセルされました")

    started = time.perf_counter()
    compiled = run_process(
        compile_cmd,
        cwd=request.workdir,
        timeout_s=COMPILE_TIMEOUT_S,
        cancel=cancel,
        stdin_bytes=b"",
    )
    compile_ms = int(round((time.perf_counter() - started) * 1000))
    out = decode_output(compiled.stdout)
    err = decode_output(compiled.stderr)

    if compiled.error:
        return RunResult(
            STATUS_ERROR,
            compile_ms=compile_ms,
            stdout=out,
            stderr=err or compiled.error,
            message=compiled.error,
        )
    if compiled.cancelled:
        return RunResult(
            STATUS_CANCELLED, compile_ms=compile_ms, stdout=out, stderr=err,
            message="コンパイルをキャンセルしました",
        )
    if compiled.timed_out:
        return RunResult(
            STATUS_ERROR, compile_ms=compile_ms, stdout=out, stderr=err,
            message="コンパイルがタイムアウトしました",
        )
    if compiled.returncode != 0:
        return RunResult(
            STATUS_CE,
            exit_code=compiled.returncode,
            compile_ms=compile_ms,
            stdout=out,
            stderr=err,
            message="コンパイルに失敗しました",
        )
    if not request.binary.is_file():
        return RunResult(
            STATUS_ERROR, compile_ms=compile_ms, stdout=out, stderr=err,
            message="コンパイルは成功しましたが実行ファイルが見つかりません",
        )

    # ---- run -----------------------------------------------------------
    stage("run")
    if cancel.is_set():
        return RunResult(STATUS_CANCELLED, compile_ms=compile_ms, message="実行前にキャンセルされました")

    started = time.perf_counter()
    ran = run_process(
        [str(request.binary)],
        cwd=request.workdir,
        timeout_s=max(0.05, request.timeout_ms / 1000.0),
        cancel=cancel,
        stdin_bytes=request.stdin_text.encode("utf-8"),
    )
    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
    out = decode_output(ran.stdout)
    err = decode_output(ran.stderr)

    if ran.error:
        return RunResult(
            STATUS_ERROR,
            elapsed_ms=elapsed_ms,
            compile_ms=compile_ms,
            stdout=out,
            stderr=err or ran.error,
            message=ran.error,
        )
    if ran.cancelled:
        return RunResult(
            STATUS_CANCELLED,
            exit_code=ran.returncode,
            elapsed_ms=elapsed_ms,
            compile_ms=compile_ms,
            stdout=out,
            stderr=err,
            message="実行をキャンセルしました",
        )
    if ran.overflow:
        return RunResult(
            STATUS_OLE,
            exit_code=ran.returncode,
            elapsed_ms=elapsed_ms,
            compile_ms=compile_ms,
            stdout=out,
            stderr=err,
            message=(
                f"出力が上限 ({MAX_OUTPUT_BYTES // (1024 * 1024)} MiB) を超えたため"
                "強制終了しました"
            ),
        )
    if ran.timed_out:
        return RunResult(
            STATUS_TLE,
            exit_code=ran.returncode,
            elapsed_ms=elapsed_ms,
            compile_ms=compile_ms,
            stdout=out,
            stderr=err,
            message=f"実行時間が上限 ({request.timeout_ms} ms) を超えたため強制終了しました",
        )
    if ran.returncode != 0:
        return RunResult(
            STATUS_RE,
            exit_code=ran.returncode,
            elapsed_ms=elapsed_ms,
            compile_ms=compile_ms,
            stdout=out,
            stderr=err,
        )
    return RunResult(
        STATUS_OK,
        exit_code=0,
        elapsed_ms=elapsed_ms,
        compile_ms=compile_ms,
        stdout=out,
        stderr=err,
    )


class PchWorker(QThread):
    """Builds the bits/stdc++.h PCH in the background."""

    completed = Signal(bool)

    def __init__(
        self,
        compiler: str,
        flags: tuple[str, ...],
        pch_dir: Path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.compiler = compiler
        self.flags = flags
        self.pch_dir = pch_dir
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            header = ensure_pch(
                self.compiler, self.flags, self.pch_dir, self._cancel
            )
        except Exception:  # pragma: no cover - defensive
            header = None
        self.completed.emit(header is not None)


class RunWorker(QThread):
    """Runs :func:`execute` off the UI thread and reports back via signals."""

    stage_changed = Signal(str)
    completed = Signal(object)

    def __init__(self, request: RunRequest, parent=None) -> None:
        super().__init__(parent)
        self.request = request
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            result = execute(
                self.request,
                self._cancel,
                lambda stage: self.stage_changed.emit(stage),
            )
        except Exception as exc:  # pragma: no cover - defensive
            result = RunResult(
                STATUS_ERROR,
                stderr=f"{type(exc).__name__}: {exc}",
                message=f"内部エラーが発生しました: {exc}",
            )
        self.completed.emit(result)
