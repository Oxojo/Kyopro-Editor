from __future__ import annotations

import sqlite3
from pathlib import Path

from kyopro_editor.browser_detect import (
    browser_kind_for_process,
    find_problem_url_in_history,
    foreground_window_info,
    strip_browser_suffix,
)


def test_browser_kind_and_suffix_stripping():
    assert browser_kind_for_process(r"C:\Program Files\Google\Chrome\chrome.exe") == "chrome"
    assert browser_kind_for_process("msedge.exe") == "edge"
    assert browser_kind_for_process("firefox.exe") == "firefox"
    assert browser_kind_for_process("notepad.exe") is None
    assert strip_browser_suffix("A - Sum - AtCoder - Google Chrome") == "A - Sum - AtCoder"
    assert (
        strip_browser_suffix("A - Sum - AtCoder - Profile 1 - Microsoft Edge")
        == "A - Sum - AtCoder - Profile 1"
    )
    assert (
        strip_browser_suffix("Problem - 1234A - Codeforces - Mozilla Firefox")
        == "Problem - 1234A - Codeforces"
    )


def _make_chromium_history(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE urls (url TEXT, title TEXT, last_visit_time INTEGER)"
    )
    connection.executemany(
        "INSERT INTO urls VALUES (?, ?, ?)",
        [
            (
                "https://atcoder.jp/contests/abc999/tasks/abc999_b",
                "B - Other - AtCoder",
                100,
            ),
            (
                "https://atcoder.jp/contests/abc123/tasks/abc123_a?lang=ja",
                "A - Sum - AtCoder",
                300,
            ),
            (
                "https://codeforces.com/contest/1234/problem/A",
                "Problem - 1234A - Codeforces",
                200,
            ),
            (
                "https://example.com/contests/abc123/tasks/abc123_a",
                "Not a problem - AtCoder",
                400,
            ),
        ],
    )
    connection.commit()
    connection.close()


def test_chromium_history_lookup_matches_title(tmp_path):
    db = tmp_path / "History"
    _make_chromium_history(db)
    assert (
        find_problem_url_in_history(
            "chrome",
            "A - Sum - AtCoder - Profile 2 - Google Chrome",
            history_paths=[db],
        )
        == "https://atcoder.jp/contests/abc123/tasks/abc123_a"
    )
    assert (
        find_problem_url_in_history(
            "edge",
            "Problem - 1234A - Codeforces - Microsoft Edge",
            history_paths=[db],
        )
        == "https://codeforces.com/problemset/problem/1234/A"
    )
    assert (
        find_problem_url_in_history(
            "chrome", "Unrelated page - Google Chrome", history_paths=[db]
        )
        is None
    )
    assert (
        find_problem_url_in_history(
            "chrome",
            "Not a problem - AtCoder - Google Chrome",
            history_paths=[db],
        )
        is None
    )


def test_firefox_history_lookup_matches_title(tmp_path):
    db = tmp_path / "places.sqlite"
    connection = sqlite3.connect(db)
    connection.execute(
        "CREATE TABLE moz_places (url TEXT, title TEXT, last_visit_date INTEGER)"
    )
    connection.execute(
        "INSERT INTO moz_places VALUES (?, ?, ?)",
        (
            "https://atcoder.jp/contests/abc123/tasks/abc123_a",
            "A - Sum - AtCoder",
            123456,
        ),
    )
    connection.commit()
    connection.close()
    assert (
        find_problem_url_in_history(
            "firefox",
            "A - Sum - AtCoder - Mozilla Firefox",
            history_paths=[db],
        )
        == "https://atcoder.jp/contests/abc123/tasks/abc123_a"
    )


def test_foreground_window_info_smoke():
    info = foreground_window_info()
    assert info is None or (
        isinstance(info, tuple)
        and len(info) == 2
        and isinstance(info[0], str)
        and isinstance(info[1], str)
    )
