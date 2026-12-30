from __future__ import annotations

import shutil

import pytest

from kyopro_editor.diagnostics import Diagnostic
from kyopro_editor.linter import LintRequest, lint_argv, lint_source, parse_diagnostics
from kyopro_editor.runner import ensure_pch, pch_paths

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ is required")


def test_parse_diagnostics_filters_and_maps_positions():
    output = """
<stdin>: In function 'int main()':
<stdin>:3:5: error: expected ';' before '}' token
<stdin>:4:9: warning: unused variable 'x' [-Wunused-variable]
C:/work/header.hpp:10:2: error: unknown type name 'foo'
<stdin>:5:1: note: some note
<stdin>:6: error: error without a column
"""
    diagnostics = parse_diagnostics(output)
    assert [(d.line, d.column, d.severity) for d in diagnostics] == [
        (3, 5, "error"),
        (4, 9, "warning"),
        (6, 1, "error"),
    ]
    assert diagnostics[0].is_error is True
    assert diagnostics[1].is_error is False
    assert "expected" in diagnostics[0].message


def test_parse_diagnostics_handles_ansi_and_duplicates():
    output = (
        "\x1b[01m\x1b[K<stdin>:2:3:\x1b[m\x1b[K "
        "\x1b[01;31m\x1b[Kerror: \x1b[m\x1b[Kbad;\n"
        "<stdin>:2:3: error: bad;\n"
    )
    diagnostics = parse_diagnostics(output)
    assert len(diagnostics) == 1
    assert diagnostics[0].line == 2


def make_request(tmp_path, text: str) -> LintRequest:
    return LintRequest(
        compiler="g++",
        flags=("-std=c++20", "-Wall", "-Wextra"),
        text=text,
        cwd=tmp_path,
    )


def test_lint_valid_source_has_no_diagnostics(tmp_path):
    result = lint_source(make_request(tmp_path, "int main() { return 0; }\n"))
    assert result.error is None
    assert result.cancelled is False
    assert result.diagnostics == []


def test_lint_finds_syntax_error(tmp_path):
    result = lint_source(make_request(tmp_path, "int main() { int x = ; }\n"))
    assert result.error is None
    assert result.diagnostics
    assert any(diagnostic.is_error for diagnostic in result.diagnostics)
    assert any(diagnostic.line == 1 for diagnostic in result.diagnostics)


def test_lint_uses_cwd_for_quoted_includes(tmp_path):
    (tmp_path / "local.hpp").write_text(
        "inline int answer() { return 42; }\n", encoding="utf-8"
    )
    text = '#include "local.hpp"\nint main() { return answer(); }\n'
    result = lint_source(make_request(tmp_path, text))
    assert result.error is None
    assert result.diagnostics == []


def test_lint_warning_is_reported(tmp_path):
    text = "int main() { int unused = 1; return 0; }\n"
    result = lint_source(make_request(tmp_path, text))
    assert result.diagnostics
    assert all(not d.is_error for d in result.diagnostics)
    assert any("unused" in d.message for d in result.diagnostics)


def test_lint_argv_adds_pch_include_dir(tmp_path):
    request = LintRequest(
        compiler="g++",
        flags=("-std=c++20", "-Wall"),
        text="int main() {}\n",
        cwd=tmp_path,
        pch_include_dir=tmp_path / "pchdir",
    )
    argv = lint_argv(request)
    assert argv[:3] == ["g++", "-I", str(tmp_path / "pchdir")]
    assert "-fsyntax-only" in argv


def test_lint_uses_pch_include_dir(tmp_path):
    import threading

    flags = ("-std=c++20", "-O2", "-Wall", "-Wextra")
    pch_root = tmp_path / "pch"
    include_dir = ensure_pch("g++", flags, pch_root, threading.Event(), slim=True)
    assert include_dir is not None
    _dir, gch, _resolved = pch_paths("g++", flags, pch_root, slim=True)
    assert gch.is_file()

    request = LintRequest(
        compiler="g++",
        flags=flags,
        text="#include <bits/stdc++.h>\nint main() { return 0; }\n",
        cwd=tmp_path,
        pch_include_dir=include_dir,
    )
    result = lint_source(request)
    assert result.error is None
    assert result.cancelled is False
    assert result.diagnostics == []


def test_diagnostic_reports_error_flag():
    assert Diagnostic(1, 2, "error", "x").is_error is True
    assert Diagnostic(1, 2, "warning", "x").is_error is False


def test_highlighter_lookup_maps_hovered_columns(qapp):
    from PySide6.QtGui import QTextDocument

    from kyopro_editor.highlighter import CppHighlighter

    document = QTextDocument()
    document.setPlainText("abc def ghi\n")
    highlighter = CppHighlighter(document, "dark")
    highlighter.set_diagnostics([Diagnostic(1, 5, "error", "boom")])

    text = "abc def ghi"
    assert highlighter.diagnostic_at(0, 4, text).message == "boom"
    assert highlighter.diagnostic_at(0, 6, text).message == "boom"
    assert highlighter.diagnostic_at(0, 2, text) is None
    assert highlighter.diagnostic_at(1, 4, text) is None


def test_diagnostics_do_not_remove_syntax_colours(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextCharFormat, QTextDocument

    from kyopro_editor.highlighter import CppHighlighter

    document = QTextDocument()
    document.setPlainText("int main() { return 0; }\n")
    highlighter = CppHighlighter(document, "dark")
    highlighter.set_diagnostics([Diagnostic(1, 1, "error", "boom")])

    formats = list(document.firstBlock().layout().formats())
    assert formats
    # The wavy underline is present ...
    assert any(
        item.format.underlineStyle()
        == QTextCharFormat.UnderlineStyle.WaveUnderline
        for item in formats
    )
    # ... and syntax colours are still applied to the rest of the line.
    assert any(
        item.format.foreground().style() != Qt.BrushStyle.NoBrush
        for item in formats
    )
