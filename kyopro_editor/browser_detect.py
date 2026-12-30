"""Detect the AtCoder / Codeforces problem shown in the foreground browser.

Without a browser extension we can still guess the current problem URL on
Windows by combining two local signals:

* the foreground browser window title (contains the page title), and
* the browser's local history database (maps that title to the URL).

Only AtCoder / Codeforces problem URLs are inspected, and the history file is
copied to a temporary directory (or opened read-only/immutable when copying
is blocked) so the browser's own database is never modified.
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path

from .problems import canonical_problem_url

# Process executable name -> browser family.
BROWSER_PROCESSES: dict[str, str] = {
    "chrome.exe": "chrome",
    "msedge.exe": "edge",
    "firefox.exe": "firefox",
    "brave.exe": "brave",
    "vivaldi.exe": "vivaldi",
    "opera.exe": "opera",
    "chromium.exe": "chromium",
}

_BROWSER_SUFFIX_RE = re.compile(
    r"\s+-\s+(?:Google Chrome|Microsoft\s+Edge|Mozilla Firefox|Brave|Vivaldi|Opera|Chromium)\s*$",
    re.IGNORECASE,
)


def _normalize_title(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def browser_kind_for_process(executable: str) -> str | None:
    return BROWSER_PROCESSES.get(Path(executable).name.lower())


def strip_browser_suffix(window_title: str, kind: str | None = None) -> str:
    """Remove the trailing browser/profile suffix from a window title."""
    cleaned = _BROWSER_SUFFIX_RE.sub("", window_title)
    # Extra fallback for simple suffixes and unusual profile formats.
    for suffix in (
        " - Google Chrome",
        " - Microsoft Edge",
        " - Mozilla Firefox",
        " - Brave",
        " - Vivaldi",
        " - Opera",
        " - Chromium",
    ):
        if cleaned.casefold().endswith(suffix.casefold()):
            cleaned = cleaned[: -len(suffix)]
            break
    return cleaned.strip()


def foreground_window_info() -> tuple[str, str] | None:
    """Return ``(executable_name, window_title)`` for the foreground window."""
    if os.name != "nt":
        return None
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

        user32.GetForegroundWindow.restype = wintypes.HWND
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        length = user32.GetWindowTextLengthW(hwnd)
        title_buffer = ctypes.create_unicode_buffer(max(1, length + 1))
        user32.GetWindowTextW(hwnd, title_buffer, max(1, length + 1))
        title = title_buffer.value

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return None
        try:
            size = wintypes.DWORD(32768)
            path_buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel32.QueryFullProcessImageNameW(
                handle,
                0,
                ctypes.cast(path_buffer, wintypes.LPWSTR),
                ctypes.byref(size),
            ):
                return None
            executable = Path(path_buffer.value).name
        finally:
            kernel32.CloseHandle(handle)
        return executable, title
    except Exception:  # pragma: no cover - OS/ctypes failure must not crash the UI
        return None


# ---------------------------------------------------------------------------
# Browser history lookup
# ---------------------------------------------------------------------------


def _candidate_profile_dirs(kind: str) -> list[Path]:
    if os.name != "nt":
        return []
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    roaming = Path(os.environ.get("APPDATA", ""))
    if kind == "chrome":
        roots = [local / "Google" / "Chrome" / "User Data"]
        filename = "History"
    elif kind == "edge":
        roots = [local / "Microsoft" / "Edge" / "User Data"]
        filename = "History"
    elif kind == "brave":
        roots = [local / "BraveSoftware" / "Brave-Browser" / "User Data"]
        filename = "History"
    elif kind == "vivaldi":
        roots = [local / "Vivaldi" / "User Data"]
        filename = "History"
    elif kind == "chromium":
        roots = [local / "Chromium" / "User Data"]
        filename = "History"
    elif kind == "opera":
        roots = [roaming / "Opera Software" / "Opera Stable"]
        filename = "History"
    elif kind == "firefox":
        profiles = roaming / "Mozilla" / "Firefox" / "Profiles"
        if not profiles.is_dir():
            return []
        return [entry / "places.sqlite" for entry in profiles.iterdir() if entry.is_dir()]
    else:
        return []

    paths: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for profile in root.iterdir():
            if not profile.is_dir():
                continue
            if profile.name == "Default" or profile.name.startswith("Profile "):
                candidate = profile / filename
                if candidate.is_file():
                    paths.append(candidate)
    return paths


def _read_history_rows(db_path: Path, query: str) -> list[tuple]:
    db_path = Path(db_path)
    temp_dir = Path(tempfile.mkdtemp(prefix="kyopro-history-"))
    copied = False
    try:
        for suffix in ("", "-wal", "-shm"):
            source = Path(str(db_path) + suffix)
            if source.is_file():
                try:
                    shutil.copy2(source, temp_dir / (db_path.name + suffix))
                    copied = True
                except OSError:
                    pass
        if copied:
            target = temp_dir / db_path.name
            uri = f"{target.as_uri()}?mode=ro"
        else:
            uri = f"{db_path.as_uri()}?mode=ro&immutable=1"
        connection = sqlite3.connect(uri, uri=True, timeout=0.5)
        try:
            return list(connection.execute(query).fetchall())
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return []
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


_CHROMIUM_HISTORY_QUERY = (
    "SELECT url, title FROM urls "
    "WHERE url IS NOT NULL ORDER BY last_visit_time DESC LIMIT 400"
)
_FIREFOX_HISTORY_QUERY = (
    "SELECT url, title FROM moz_places "
    "WHERE url IS NOT NULL ORDER BY last_visit_date DESC LIMIT 400"
)


def find_problem_url_in_history(
    kind: str,
    window_title: str,
    *,
    history_paths: list[Path] | None = None,
) -> str | None:
    """Find the most recent AtCoder / Codeforces URL matching the window title."""
    page_title = _normalize_title(strip_browser_suffix(window_title, kind))
    if not page_title:
        return None
    paths = list(history_paths) if history_paths is not None else _candidate_profile_dirs(kind)
    query = _FIREFOX_HISTORY_QUERY if kind == "firefox" else _CHROMIUM_HISTORY_QUERY
    rows: list[tuple[str, str]] = []
    for db_path in paths:
        if not Path(db_path).is_file():
            continue
        for url, title in _read_history_rows(Path(db_path), query):
            if isinstance(url, str) and isinstance(title, str):
                rows.append((url, title))

    # Exact match first (most recent first within each profile).
    for url, title in rows:
        if _normalize_title(title) != page_title:
            continue
        canonical = canonical_problem_url(url)
        if canonical is not None:
            return canonical

    # Chromium may append a profile name between the page title and browser
    # name (e.g. "Page - Profile 1 - Microsoft Edge").
    for url, title in rows:
        normalized = _normalize_title(title)
        if not normalized or not page_title.startswith(normalized + " - "):
            continue
        canonical = canonical_problem_url(url)
        if canonical is not None:
            return canonical
    return None


def detect_current_problem_url() -> str | None:
    """One-shot check using the current foreground browser window."""
    info = foreground_window_info()
    if info is None:
        return None
    executable, title = info
    kind = browser_kind_for_process(executable)
    if kind is None:
        return None
    return find_problem_url_in_history(kind, title)
