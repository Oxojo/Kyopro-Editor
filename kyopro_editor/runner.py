"""Compile & run engine.

The heavy lifting happens in :func:`execute`, which is a plain synchronous
function so it can run inside a ``QThread`` (or be unit-tested directly).
It never touches Qt widgets, and it never blocks the UI thread.
"""

from __future__ import annotations

import hashlib
import json
import locale
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)

MAX_OUTPUT_BYTES = 4 * 1024 * 1024
COMPILE_TIMEOUT_S = 120.0
CACHE_VERSION = "1"
CACHE_KEEP = 24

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
    slim_pch: bool = False
    cache_dir: Path | None = None


@dataclass
class RunResult:
    status: str
    exit_code: int | None = None
    elapsed_ms: int = 0
    compile_ms: int = 0
    stdout: str = ""
    stderr: str = ""
    message: str = ""
    cache_hit: bool = False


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


def _pump(pipe, buffer: _Buffer, overflow: threading.Event, wake: threading.Event) -> None:
    try:
        while True:
            chunk = pipe.read(65536)
            if not chunk:
                break
            buffer.add(chunk)
            if buffer.overflow:
                overflow.set()
                wake.set()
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
    wake = threading.Event()
    readers = [
        threading.Thread(
            target=_pump, args=(process.stdout, out_buffer, overflow, wake), daemon=True
        ),
        threading.Thread(
            target=_pump, args=(process.stderr, err_buffer, overflow, wake), daemon=True
        ),
    ]
    for reader in readers:
        reader.start()
    threading.Thread(target=_feed_stdin, args=(process.stdin, stdin_bytes), daemon=True).start()

    def _wait_exit() -> None:
        try:
            process.wait()
        finally:
            wake.set()

    waiter = threading.Thread(target=_wait_exit, daemon=True)
    waiter.start()

    started = time.perf_counter()
    deadline = started + timeout_s
    # Wait for process exit / output overflow via an event (no busy polling),
    # while still checking cancel and the deadline at short intervals.
    while True:
        if cancel.is_set():
            outcome.cancelled = True
            break
        if overflow.is_set():
            outcome.overflow = True
            break
        if process.poll() is not None:
            break
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            outcome.timed_out = True
            break
        wake.wait(min(remaining, 0.01))
        wake.clear()

    if outcome.cancelled or outcome.timed_out or outcome.overflow:
        kill_process_tree(process)

    waiter.join(timeout=5)
    if waiter.is_alive():
        kill_process_tree(process)
        waiter.join(timeout=2)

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


# ---------------------------------------------------------------------------
# Compiler family, PCH and slim PCH
# ---------------------------------------------------------------------------

PCH_VERSION = "2"
PCH_KEEP = 4
_FAMILY_CACHE: dict[str, str] = {}

_PCH_INCLUDE_RE = re.compile(
    rb"^[ \t]*#[ \t]*include[ \t]*[<\"]bits/stdc\+\+\.h[>\"]",
    re.MULTILINE,
)

# Headers removed from the "slim" PCH. They are the slow C++20 headers
# (notably <format> and <chrono> which cause ~1s of deferred template
# instantiation in GCC) and threading/filesystem extras rarely needed for
# typical competitive-programming solutions.
HEAVY_PCH_HEADERS: tuple[str, ...] = (
    "format",
    "chrono",
    "regex",
    "filesystem",
    "ranges",
    "thread",
    "future",
    "execution",
    "print",
    "stacktrace",
    "barrier",
    "latch",
    "semaphore",
    "stop_token",
    "syncstream",
    "coroutine",
    "condition_variable",
    "shared_mutex",
    "mutex",
)

_HEAVY_IDENTIFIERS: tuple[str, ...] = HEAVY_PCH_HEADERS + (
    "format_to",
    "format_to_n",
    "formatted_size",
    "vformat",
    "regex_match",
    "regex_search",
    "regex_replace",
    "smatch",
    "cmatch",
    "wregex",
    "views",
    "jthread",
    "async",
    "promise",
    "packaged_task",
    "osyncstream",
    "coroutine_handle",
    "println",
    "directory_iterator",
    "recursive_directory_iterator",
    "filesystem_error",
    "condition_variable_any",
    "shared_lock",
    "unique_lock",
    "scoped_lock",
    "lock_guard",
    "stop_source",
    "stop_callback",
    "counting_semaphore",
    "binary_semaphore",
)

_HEAVY_IDENT_RE = re.compile(
    rb"\b(?:" + b"|".join(re.escape(item).encode("ascii") for item in _HEAVY_IDENTIFIERS) + rb")\b"
)
_HEAVY_IDENT_STR_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(item) for item in _HEAVY_IDENTIFIERS) + r")\b"
)

_SLIM_FALLBACK_HEADER = """\
#include <cassert>
#include <cctype>
#include <cerrno>
#include <cfloat>
#include <cinttypes>
#include <climits>
#include <clocale>
#include <cmath>
#include <csetjmp>
#include <csignal>
#include <cstdarg>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <cwchar>
#include <cwctype>
#include <algorithm>
#include <array>
#include <bitset>
#include <complex>
#include <deque>
#include <exception>
#include <functional>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <limits>
#include <list>
#include <map>
#include <memory>
#include <new>
#include <numeric>
#include <queue>
#include <random>
#include <set>
#include <sstream>
#include <stack>
#include <stdexcept>
#include <string>
#include <tuple>
#include <type_traits>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <valarray>
#include <vector>
"""


def compiler_family(compiler: str) -> str:
    """Return ``"clang"`` or ``"gcc"`` for *compiler* (cached)."""
    cached = _FAMILY_CACHE.get(compiler)
    if cached is not None:
        return cached

    name = Path(compiler).name.lower()
    family: str | None = None
    if "clang" in name:
        family = "clang"
    elif any(token in name for token in ("g++", "gcc", "c++", "mingw")):
        family = "gcc"
    if family is None:
        family = "gcc"
        try:
            completed = subprocess.run(
                [compiler, "--version"],
                capture_output=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                if os.name == "nt"
                else 0,
            )
            text = (completed.stdout + completed.stderr).decode(
                "utf-8", errors="replace"
            ).lower()
            if "clang" in text:
                family = "clang"
        except (OSError, subprocess.SubprocessError):
            pass
    _FAMILY_CACHE[compiler] = family
    return family


def pch_flags(flags: tuple[str, ...]) -> tuple[str, ...]:
    """Keep only flags that affect precompiled-header compatibility."""
    kept: list[str] = []
    skip_next = False
    for flag in flags:
        if skip_next:
            skip_next = False
            continue
        if flag in (
            "-I",
            "-isystem",
            "-iquote",
            "-idirafter",
            "-include",
            "-imacros",
            "-MF",
            "-MT",
            "-MQ",
            "-o",
        ):
            skip_next = True
            continue
        if flag.startswith(("-I", "-isystem", "-iquote", "-idirafter")):
            continue
        if flag.startswith("-W") or flag == "-w":
            continue
        if flag in ("-M", "-MM", "-MD", "-MMD", "-MP"):
            continue
        if flag.startswith("-MF") or flag.startswith("-MT") or flag.startswith("-MQ"):
            continue
        if flag.startswith(
            ("-std=", "-O", "-D", "-U", "-f", "-m", "-g", "-pthread", "-pipe")
        ):
            kept.append(flag)
    return tuple(kept)


def _normalized_source_bytes(source: bytes) -> bytes:
    if source.startswith(b"\xef\xbb\xbf"):
        return source[3:]
    return source


def source_bytes_uses_bits_header(data: bytes) -> bool:
    return bool(_PCH_INCLUDE_RE.search(_normalized_source_bytes(data)))


def source_uses_bits_header(path: Path) -> bool:
    """Whether the source really includes bits/stdc++.h (not just a comment)."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return False
    return source_bytes_uses_bits_header(data)


def source_supports_pch(data: bytes) -> bool:
    """True when ``#include <bits/stdc++.h>`` is the first non-comment token.

    GCC ignores a PCH (or warns with ``-Winvalid-pch``) if any code or other
    directive appears before the include, so we simply skip PCH in that case.
    """
    data = _normalized_source_bytes(data)
    match = _PCH_INCLUDE_RE.search(data)
    if match is None:
        return False
    prefix = data[: match.start()]
    prefix = re.sub(rb"/\*.*?\*/", b"", prefix, flags=re.DOTALL)
    lines = []
    for line in prefix.splitlines():
        index = line.find(b"//")
        if index != -1:
            line = line[:index]
        lines.append(line)
    return not b"".join(lines).strip()


def source_uses_heavy_headers(data: bytes) -> bool:
    """Heuristic scan: does the source likely need the full bits PCH?"""
    return bool(_HEAVY_IDENT_RE.search(data))


def _slim_error_suspected(stderr: str) -> bool:
    return bool(_HEAVY_IDENT_STR_RE.search(stderr))


def pch_paths(
    compiler: str,
    flags: tuple[str, ...],
    pch_dir: Path,
    *,
    slim: bool = False,
) -> tuple[Path, Path, str]:
    """Return (include_dir, precompiled_header, resolved compiler).

    The PCH lives at ``<include_dir>/bits/stdc++.h.gch`` (or ``.pch`` for
    Clang) so passing ``-I <include_dir>`` makes the compiler pick it up
    directly when the source includes ``<bits/stdc++.h>``. This avoids
    re-opening the ~130 included headers on every compile.
    """
    pch_dir = Path(pch_dir)
    resolved = shutil.which(compiler) or compiler
    try:
        compiler_mtime = Path(resolved).stat().st_mtime_ns
    except OSError:
        compiler_mtime = 0
    family = compiler_family(compiler)
    normalized = pch_flags(flags)
    key = hashlib.sha256(
        (
            f"{PCH_VERSION}|{resolved}|{compiler_mtime}|{family}|"
            f"{'slim' if slim else 'full'}|{chr(31).join(normalized)}"
        ).encode("utf-8")
    ).hexdigest()[:20]
    name = f"stdcxx-{key}" + ("-slim" if slim else "")
    include_dir = pch_dir / name
    extension = "pch" if family == "clang" else "gch"
    gch = include_dir / "bits" / f"stdc++.h.{extension}"
    return include_dir, gch, resolved


def pch_ready(
    compiler: str,
    flags: tuple[str, ...],
    pch_dir: Path,
    *,
    slim: bool = False,
) -> bool:
    _include_dir, gch, _resolved = pch_paths(compiler, flags, pch_dir, slim=slim)
    try:
        return gch.is_file() and gch.stat().st_size > 0
    except OSError:
        return False


def _system_bits_header(
    resolved: str,
    normalized: tuple[str, ...],
    cwd: Path,
    cancel: threading.Event,
) -> Path | None:
    outcome = run_process(
        [resolved, *normalized, "-M", "-x", "c++", "-"],
        cwd=cwd,
        timeout_s=60.0,
        cancel=cancel,
        stdin_bytes=b"#include <bits/stdc++.h>\n",
        max_output=1024 * 1024,
    )
    if (
        outcome.error
        or outcome.cancelled
        or outcome.timed_out
        or outcome.returncode != 0
    ):
        return None
    text = decode_output(outcome.stdout)
    match = re.search(r"(\S*bits[/\\]stdc\+\+\.h)\b", text)
    if match is None:
        return None
    raw = match.group(1).replace("\\ ", " ")
    path = Path(raw)
    if not path.is_absolute():
        path = cwd / path
    try:
        return path if path.is_file() else None
    except OSError:
        return None


_SLIM_INCLUDE_LINE_RE = re.compile(
    r"^\s*#\s*include\s*<\s*([^>]+?)\s*>\s*$"
)


def _slim_header_source(
    resolved: str,
    normalized: tuple[str, ...],
    cwd: Path,
    cancel: threading.Event,
) -> str:
    bits = _system_bits_header(resolved, normalized, cwd, cancel)
    if bits is None:
        return _SLIM_FALLBACK_HEADER
    try:
        text = bits.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return _SLIM_FALLBACK_HEADER
    lines: list[str] = []
    removed = False
    for line in text.splitlines(keepends=True):
        match = _SLIM_INCLUDE_LINE_RE.match(line)
        if match and match.group(1) in HEAVY_PCH_HEADERS:
            removed = True
            lines.append("// removed for slim PCH: " + line.lstrip())
            continue
        lines.append(line)
    if not removed:
        # Unknown/unexpected bits/stdc++.h format: fall back to the curated list.
        return _SLIM_FALLBACK_HEADER
    return "".join(lines)


def prune_pch_cache(
    pch_dir: Path, keep: int = PCH_KEEP, keep_dir: Path | None = None
) -> None:
    pch_dir = Path(pch_dir)
    if not pch_dir.is_dir():
        return
    entries: list[tuple[int, Path]] = []
    try:
        children = list(pch_dir.iterdir())
    except OSError:
        return
    for entry in children:
        if entry.is_dir() and entry.name.startswith("stdcxx-"):
            try:
                mtimes = [
                    item.stat().st_mtime_ns
                    for item in entry.rglob("*")
                    if item.is_file()
                ]
                stamp = max(mtimes) if mtimes else entry.stat().st_mtime_ns
            except OSError:
                stamp = 0
            entries.append((stamp, entry))
        elif entry.is_file() and entry.name.startswith("stdcxx-"):
            # Legacy flat layout from v1.5/1.6.
            try:
                entry.unlink()
            except OSError:
                pass
    entries.sort(key=lambda item: item[0], reverse=True)
    keep_name = keep_dir.name if keep_dir is not None else None
    kept = 0
    for _stamp, entry in entries:
        if keep_name is not None and entry.name == keep_name:
            kept += 1
            continue
        if kept < keep:
            kept += 1
            continue
        shutil.rmtree(entry, ignore_errors=True)


def ensure_pch(
    compiler: str,
    flags: tuple[str, ...],
    pch_dir: Path,
    cancel: threading.Event,
    *,
    slim: bool = False,
) -> Path | None:
    """Build/reuse a PCH for bits/stdc++.h. Returns its include directory."""
    pch_dir = Path(pch_dir)
    include_dir, gch, resolved = pch_paths(compiler, flags, pch_dir, slim=slim)

    try:
        if gch.is_file() and gch.stat().st_size > 0:
            return include_dir
    except OSError:
        pass

    normalized = pch_flags(flags)
    try:
        pch_dir.mkdir(parents=True, exist_ok=True)
        include_dir.mkdir(parents=True, exist_ok=True)
        gch.parent.mkdir(parents=True, exist_ok=True)
        build_header = include_dir / "stdcxx.hpp"
        if slim:
            source = _slim_header_source(resolved, normalized, include_dir, cancel)
            if cancel.is_set():
                return None
        else:
            source = "#include <bits/stdc++.h>\n"
        build_header.write_text(source, encoding="utf-8")
    except OSError as exc:
        log.debug("could not prepare PCH header: %s", exc)
        return None

    temporary = Path(str(gch) + ".tmp")
    try:
        temporary.unlink()
    except OSError:
        pass

    build_flags = list(normalized)
    if compiler_family(compiler) == "clang":
        build_flags.append("-fpch-instantiate-templates")

    outcome = run_process(
        [
            resolved,
            *build_flags,
            "-x",
            "c++-header",
            str(build_header),
            "-o",
            str(temporary),
        ],
        cwd=include_dir,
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
    prune_pch_cache(pch_dir, keep=PCH_KEEP, keep_dir=include_dir)
    return include_dir


# ---------------------------------------------------------------------------
# Compiled-binary cache (proposal 1)
# ---------------------------------------------------------------------------


def _binary_suffix() -> str:
    return ".exe" if os.name == "nt" else ""


def cache_binary_path(cache_dir: Path, key: str) -> Path:
    return Path(cache_dir) / f"{key}{_binary_suffix()}"


def _cache_key(
    source_bytes: bytes,
    compiler: str,
    flags: tuple[str, ...],
    source: Path,
    workdir: Path,
) -> str:
    resolved = shutil.which(compiler) or compiler
    try:
        stat = Path(resolved).stat()
        compiler_stamp = f"{stat.st_mtime_ns}:{stat.st_size}"
    except OSError:
        compiler_stamp = "0:0"
    digest = hashlib.sha256()
    digest.update(f"cache-v{CACHE_VERSION}|{os.name}|".encode("utf-8"))
    for part in (
        resolved,
        compiler_stamp,
        str(Path(source).resolve()),
        str(Path(workdir).resolve()),
        *flags,
    ):
        digest.update(part.encode("utf-8", "surrogatepass"))
        digest.update(b"\x1f")
    digest.update(b"\x1e")
    digest.update(source_bytes)
    return digest.hexdigest()[:32]


def parse_depfile(text: str) -> list[str]:
    """Parse GCC/Clang ``-MMD -MF`` output into prerequisite path strings."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\\\n", " ")
    match = re.search(r":(?=\s|$)", text)
    if match is None:
        return []
    body = text[match.end():]
    tokens: list[str] = []
    buffer: list[str] = []
    index = 0
    length = len(body)
    while index < length:
        char = body[index]
        if char == "\\" and index + 1 < length and body[index + 1] in " \t\\#:":
            buffer.append(body[index + 1])
            index += 2
            continue
        if char.isspace():
            if buffer:
                tokens.append("".join(buffer))
                buffer = []
            index += 1
            continue
        buffer.append(char)
        index += 1
    if buffer:
        tokens.append("".join(buffer))
    return tokens


def _dependency_stamps(
    depfile: Path, workdir: Path
) -> list[list[object]] | None:
    try:
        text = Path(depfile).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    stamps: list[list[object]] = []
    seen: set[str] = set()
    for token in parse_depfile(text):
        path = Path(token)
        if not path.is_absolute():
            path = Path(workdir) / path
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        try:
            stat = path.stat()
        except OSError:
            return None
        stamps.append([key, stat.st_mtime_ns, stat.st_size])
    return stamps


def cache_lookup(cache_dir: Path, key: str) -> Path | None:
    cache_dir = Path(cache_dir)
    binary = cache_binary_path(cache_dir, key)
    meta = cache_dir / f"{key}.json"
    try:
        if not binary.is_file() or binary.stat().st_size == 0:
            return None
        payload = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("version") != CACHE_VERSION:
        return None
    deps = payload.get("deps")
    if not isinstance(deps, list):
        return None
    for entry in deps:
        if not isinstance(entry, list) or len(entry) != 3:
            return None
        path_text, mtime_ns, size = entry
        if not isinstance(path_text, str):
            return None
        try:
            stat = Path(path_text).stat()
        except OSError:
            return None
        if stat.st_mtime_ns != mtime_ns or stat.st_size != size:
            return None
    try:
        os.utime(binary, None)
    except OSError:
        pass
    return binary


def prune_binary_cache(
    cache_dir: Path, keep: int = CACHE_KEEP, keep_key: str | None = None
) -> None:
    cache_dir = Path(cache_dir)
    if not cache_dir.is_dir():
        return
    stems: dict[str, int] = {}
    try:
        metas = list(cache_dir.glob("*.json"))
    except OSError:
        return
    for meta in metas:
        if meta.name.startswith("."):
            continue
        key = meta.stem
        try:
            binary = cache_binary_path(cache_dir, key)
            binary_mtime = (
                binary.stat().st_mtime_ns if binary.is_file() else 0
            )
            meta_mtime = meta.stat().st_mtime_ns
            stems[key] = max(binary_mtime, meta_mtime)
        except OSError:
            stems[key] = 0
    ordered = sorted(stems, key=lambda item: stems[item], reverse=True)
    kept: set[str] = set()
    if keep_key is not None and keep_key in stems:
        kept.add(keep_key)
    for key in ordered:
        if len(kept) >= keep:
            break
        kept.add(key)
    for key in stems:
        if key in kept:
            continue
        for path in (
            cache_binary_path(cache_dir, key),
            cache_dir / f"{key}.json",
        ):
            try:
                path.unlink()
            except OSError:
                pass


def cache_store(
    cache_dir: Path,
    key: str,
    binary: Path,
    depfile: Path,
    workdir: Path,
) -> bool:
    cache_dir = Path(cache_dir)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log.debug("could not create cache directory: %s", exc)
        return False
    stamps = _dependency_stamps(depfile, workdir)
    if stamps is None:
        log.debug("could not read dependency file for cache: %s", depfile)
        return False
    target_binary = cache_binary_path(cache_dir, key)
    target_meta = cache_dir / f"{key}.json"
    tmp_binary: str | None = None
    try:
        fd, tmp_binary = tempfile.mkstemp(
            prefix=f".{key}.", suffix=".tmp", dir=str(cache_dir)
        )
        os.close(fd)
        shutil.copy2(binary, tmp_binary)
        os.replace(tmp_binary, target_binary)
    except OSError as exc:
        log.debug("could not store cached binary: %s", exc)
        if tmp_binary is not None:
            _try_unlink(Path(tmp_binary))
        return False
    payload = json.dumps(
        {"version": CACHE_VERSION, "key": key, "deps": stamps},
        ensure_ascii=False,
    )
    tmp_meta: str | None = None
    try:
        fd, tmp_meta = tempfile.mkstemp(
            prefix=f".{key}.", suffix=".json.tmp", dir=str(cache_dir)
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
        os.replace(tmp_meta, target_meta)
    except OSError as exc:
        log.debug("could not store cache metadata: %s", exc)
        if tmp_meta is not None:
            _try_unlink(Path(tmp_meta))
        return False
    _try_unlink(depfile)
    prune_binary_cache(cache_dir, keep=CACHE_KEEP, keep_key=key)
    return True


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

    source_bytes = b""
    source_ok = False
    try:
        source_bytes = Path(request.source).read_bytes()
        source_ok = True
    except OSError:
        pass

    cache_dir = Path(request.cache_dir) if request.cache_dir is not None else None
    cache_key: str | None = None
    cache_hit = False
    binary_to_run = request.binary
    compile_ms = 0
    if cache_dir is not None and source_ok:
        cache_key = _cache_key(
            source_bytes,
            request.compiler,
            request.flags,
            request.source,
            request.workdir,
        )
        cached = cache_lookup(cache_dir, cache_key)
        if cached is not None:
            cache_hit = True
            binary_to_run = cached

    if cache_dir is not None and not cache_hit:
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log.debug("could not create cache directory: %s", exc)
            cache_dir = None
            cache_key = None

    if not cache_hit:
        _try_unlink(request.binary)

        # ---- optional precompiled header -------------------------------
        pch_include: Path | None = None
        pch_slim_used = False
        if (
            request.pch_dir is not None
            and source_ok
            and source_bytes_uses_bits_header(source_bytes)
            and source_supports_pch(source_bytes)
        ):
            stage("pch")
            want_slim = bool(
                request.slim_pch and not source_uses_heavy_headers(source_bytes)
            )
            pch_include = ensure_pch(
                request.compiler,
                request.flags,
                request.pch_dir,
                cancel,
                slim=want_slim,
            )
            if cancel.is_set():
                return RunResult(
                    STATUS_CANCELLED, message="PCH の準備をキャンセルしました"
                )
            if pch_include is not None:
                pch_slim_used = want_slim
            elif want_slim:
                pch_include = ensure_pch(
                    request.compiler,
                    request.flags,
                    request.pch_dir,
                    cancel,
                    slim=False,
                )
                if cancel.is_set():
                    return RunResult(
                        STATUS_CANCELLED, message="PCH の準備をキャンセルしました"
                    )

        # ---- compile ---------------------------------------------------
        stage("compile")
        depfile = (
            cache_dir / f"{cache_key}.d"
            if cache_dir is not None and cache_key is not None
            else None
        )

        def _compile_command(include_dir: Path | None) -> list[str]:
            command = [request.compiler]
            if include_dir is not None:
                command.extend(["-I", str(include_dir)])
            command.extend(request.flags)
            if depfile is not None:
                command.extend(["-MMD", "-MF", str(depfile)])
            command.extend([str(request.source), "-o", str(request.binary)])
            return command

        def _run_compile(include_dir: Path | None) -> tuple[_Outcome, int]:
            started_at = time.perf_counter()
            proc = run_process(
                _compile_command(include_dir),
                cwd=request.workdir,
                timeout_s=COMPILE_TIMEOUT_S,
                cancel=cancel,
                stdin_bytes=b"",
            )
            duration = int(round((time.perf_counter() - started_at) * 1000))
            return proc, duration

        if cancel.is_set():
            return RunResult(
                STATUS_CANCELLED, message="コンパイル前にキャンセルされました"
            )

        compiled, compile_ms = _run_compile(pch_include)
        out = decode_output(compiled.stdout)
        err = decode_output(compiled.stderr)

        # If the slim PCH was missing something the source relied on, retry
        # with the full PCH (if ready) or without PCH at all.
        if (
            pch_slim_used
            and compiled.error is None
            and not compiled.cancelled
            and not compiled.timed_out
            and compiled.returncode is not None
            and compiled.returncode != 0
            and _slim_error_suspected(err)
        ):
            full_include: Path | None = None
            if request.pch_dir is not None and pch_ready(
                request.compiler, request.flags, request.pch_dir, slim=False
            ):
                full_include = pch_paths(
                    request.compiler, request.flags, request.pch_dir, slim=False
                )[0]
            compiled, extra_ms = _run_compile(full_include)
            compile_ms += extra_ms
            out = decode_output(compiled.stdout)
            err = decode_output(compiled.stderr)

        if compiled.error:
            if depfile is not None:
                _try_unlink(depfile)
            return RunResult(
                STATUS_ERROR,
                compile_ms=compile_ms,
                stdout=out,
                stderr=err or compiled.error,
                message=compiled.error,
            )
        if compiled.cancelled:
            if depfile is not None:
                _try_unlink(depfile)
            return RunResult(
                STATUS_CANCELLED, compile_ms=compile_ms, stdout=out, stderr=err,
                message="コンパイルをキャンセルしました",
            )
        if compiled.timed_out:
            if depfile is not None:
                _try_unlink(depfile)
            return RunResult(
                STATUS_ERROR, compile_ms=compile_ms, stdout=out, stderr=err,
                message="コンパイルがタイムアウトしました",
            )
        if compiled.returncode != 0:
            if depfile is not None:
                _try_unlink(depfile)
            return RunResult(
                STATUS_CE,
                exit_code=compiled.returncode,
                compile_ms=compile_ms,
                stdout=out,
                stderr=err,
                message="コンパイルに失敗しました",
            )
        if not request.binary.is_file():
            if depfile is not None:
                _try_unlink(depfile)
            return RunResult(
                STATUS_ERROR, compile_ms=compile_ms, stdout=out, stderr=err,
                message="コンパイルは成功しましたが実行ファイルが見つかりません",
            )

        binary_to_run = request.binary
        if depfile is not None and cache_dir is not None and cache_key is not None:
            if not cache_store(
                cache_dir,
                cache_key,
                binary_to_run,
                depfile,
                request.workdir,
            ):
                _try_unlink(depfile)

    # ---- run -----------------------------------------------------------
    stage("run")
    if cancel.is_set():
        return RunResult(
            STATUS_CANCELLED,
            compile_ms=compile_ms,
            message="実行前にキャンセルされました",
            cache_hit=cache_hit,
        )

    started = time.perf_counter()
    ran = run_process(
        [str(binary_to_run)],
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
            cache_hit=cache_hit,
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
            cache_hit=cache_hit,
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
            cache_hit=cache_hit,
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
            cache_hit=cache_hit,
        )
    if ran.returncode != 0:
        return RunResult(
            STATUS_RE,
            exit_code=ran.returncode,
            elapsed_ms=elapsed_ms,
            compile_ms=compile_ms,
            stdout=out,
            stderr=err,
            cache_hit=cache_hit,
        )
    return RunResult(
        STATUS_OK,
        exit_code=0,
        elapsed_ms=elapsed_ms,
        compile_ms=compile_ms,
        stdout=out,
        stderr=err,
        cache_hit=cache_hit,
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
        *,
        slim: bool = False,
    ) -> None:
        super().__init__(parent)
        self.compiler = compiler
        self.flags = flags
        self.pch_dir = pch_dir
        self.slim = slim
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            include_dir = ensure_pch(
                self.compiler,
                self.flags,
                self.pch_dir,
                self._cancel,
                slim=self.slim,
            )
        except Exception:  # pragma: no cover - defensive
            include_dir = None
        self.completed.emit(include_dir is not None)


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
