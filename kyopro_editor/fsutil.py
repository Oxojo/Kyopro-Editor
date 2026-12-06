"""Small file-system helpers (atomic writes, encoding detection, mtime stamps)."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path

FileStamp = tuple[int, int]  # (st_mtime_ns, st_size)


def read_source(path: Path) -> str:
    """Read a source file, tolerating UTF-8 (with/without BOM) and CP932."""
    data = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


MAX_VIEW_BYTES = 4 * 1024 * 1024


class BinaryFileError(Exception):
    """Raised when a file looks binary and should not be opened in the editor."""


class FileTooLargeError(Exception):
    """Raised when a file is too large to open comfortably."""


def read_viewable_text(path: Path, max_bytes: int = MAX_VIEW_BYTES) -> str:
    """Read a text file for viewing/editing, rejecting binaries and huge files."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError:
        raise
    if size > max_bytes:
        raise FileTooLargeError(
            f"ファイルが大きすぎます ({size / (1024 * 1024):.1f} MiB)。"
            f"上限は {max_bytes // (1024 * 1024)} MiB です。"
        )
    data = path.read_bytes()
    if b"\x00" in data[:8192]:
        raise BinaryFileError("バイナリファイルは表示できません。")
    return read_source(path)


def read_text(path: Path, default: str = "") -> str:
    try:
        return Path(path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return default


def write_text_atomic(path: Path, text: str) -> None:
    """Write UTF-8 text with LF newlines, replacing the target atomically."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_source(path: Path, text: str) -> None:
    write_text_atomic(path, text)


def file_stamp(path: Path) -> FileStamp | None:
    """Return a (mtime_ns, size) fingerprint, or None when the file is gone."""
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def stamp_time(stamp: FileStamp | None) -> str:
    """Format the mtime part of a stamp as HH:MM:SS."""
    if stamp is None:
        return "--:--:--"
    return datetime.fromtimestamp(stamp[0] / 1_000_000_000).strftime("%H:%M:%S")
