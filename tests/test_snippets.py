from __future__ import annotations

import json

import pytest
from PySide6.QtGui import QTextCursor

from kyopro_editor.config import Config
from kyopro_editor.editor import CodeEditor
from kyopro_editor.main_window import MainWindow
from kyopro_editor.paths import AppPaths
from kyopro_editor.snippets import (
    BUILTIN_SNIPPETS,
    Snippet,
    SnippetPalette,
    ensure_snippets_file,
    insert_snippet,
    load_snippets,
    load_user_snippets,
    render_body,
)


def dispose_window(window) -> None:
    window._autosave_timer.stop()
    window._stdin_timer.stop()
    window._lint_timer.stop()
    window._pch_timer.stop()
    pch_worker = window._pch_worker
    if pch_worker is not None and pch_worker.isRunning():
        pch_worker.request_cancel()
        pch_worker.wait(3000)
    lint_worker = window._lint_worker
    if lint_worker is not None and lint_worker.isRunning():
        lint_worker.request_cancel()
        lint_worker.wait(3000)
    window.deleteLater()


def test_render_placeholders_and_final_cursor():
    rendered = render_body("for (${1:i}; ${2:n}) {\n\t$0\n}")
    assert rendered.text == "for (i; n) {\n\t\n}"
    assert rendered.placeholders[1] == (5, 6)
    assert rendered.placeholders[2] == (8, 9)
    assert rendered.final_offset == 14

    simple = render_body("abc$0def")
    assert simple.text == "abcdef"
    assert simple.final_offset == 3


def test_render_indents_continuation_lines():
    rendered = render_body("if (x) {\n\t$0\n}", "    ")
    assert rendered.text == "if (x) {\n    \t\n    }"


def test_render_uses_first_occurrence_of_repeated_placeholders():
    rendered = render_body("${1:a} + ${1:a}")
    assert rendered.text == "a + a"
    assert rendered.placeholders[1] == (0, 1)


def test_ensure_and_load_user_snippets(tmp_path):
    path = tmp_path / "snippets.json"
    ensure_snippets_file(path)
    assert path.read_text(encoding="utf-8") == "[]\n"

    path.write_text(
        json.dumps(
            [
                {
                    "prefix": "rep",
                    "name": "custom rep",
                    "description": "my loop",
                    "body": "// custom $0",
                },
                {
                    "prefix": "mything",
                    "name": "something",
                    "body": "int x;",
                },
                {"prefix": "bad prefix", "body": "x"},
                {"prefix": "empty", "body": "   "},
            ]
        ),
        encoding="utf-8",
    )

    user = load_user_snippets(path)
    assert {snippet.prefix for snippet in user} == {"rep", "mything"}

    merged = {snippet.prefix: snippet for snippet in load_snippets(path)}
    assert merged["rep"].body == "// custom $0"
    assert merged["rep"].builtin is False
    assert merged["mything"].name == "something"
    assert "bad prefix" not in merged
    assert "empty" not in merged
    # A built-in that the user did not override is still available.
    assert merged["modpow"].builtin is True


def test_broken_snippets_file_falls_back_to_builtins(tmp_path):
    path = tmp_path / "snippets.json"
    path.write_text("{broken", encoding="utf-8")
    snippets = load_snippets(path)
    assert {snippet.prefix for snippet in snippets} == {
        snippet.prefix for snippet in BUILTIN_SNIPPETS
    }


def test_insert_snippet_respects_indent_and_selects_placeholder(qapp):
    editor = CodeEditor()
    try:
        editor.setPlainText("\t\t")
        cursor = editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        editor.setTextCursor(cursor)

        snippet = Snippet(
            prefix="rep",
            name="loop",
            description="",
            body="for (int i = 0; i < ${1:n}; ++i) {\n\t$0\n}",
        )
        insert_snippet(editor, snippet)

        text = editor.toPlainText()
        assert "for (int i = 0; i < n; ++i) {" in text
        assert "\n\t\t\t\n" in text
        cursor = editor.textCursor()
        assert cursor.hasSelection()
        assert cursor.selectedText() == "n"
    finally:
        editor.deleteLater()


def test_palette_filters_and_previews(qapp, tmp_path):
    snippets = load_snippets(tmp_path / "missing.json")
    dialog = SnippetPalette(snippets)
    try:
        assert dialog.list_widget.count() == len(snippets)
        assert dialog.selected_snippet() is not None

        dialog.search_edit.setText("rep")
        assert dialog.list_widget.count() >= 1
        selected = dialog.selected_snippet()
        assert selected is not None and selected.prefix == "rep"
        assert "for (int i = 0" in dialog.preview.toPlainText()

        dialog.search_edit.setText("zzz-no-match")
        assert dialog.list_widget.count() == 0
        assert dialog.selected_snippet() is None
    finally:
        dialog.deleteLater()


def test_snippet_path_on_app_paths(tmp_path):
    paths = AppPaths(tmp_path / "home")
    assert paths.snippets_file == tmp_path / "home" / "snippets.json"


def test_prefix_expansion_in_editor(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    window = MainWindow(paths, Config(paths))
    try:
        window.new_file()
        cursor = window.editor.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        window.editor.setTextCursor(cursor)
        window.editor.insertPlainText("rep")
        cursor = window.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        window.editor.setTextCursor(cursor)

        assert window._expand_snippet_prefix(window.editor) is True
        text = window.editor.toPlainText()
        assert "for (int i = 0; i < n; ++i) {" in text
        assert window.editor.textCursor().hasSelection()
        assert window.editor.textCursor().selectedText() == "n"
    finally:
        dispose_window(window)


def test_unknown_prefix_is_not_expanded(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    window = MainWindow(paths, Config(paths))
    try:
        window.new_file()
        cursor = window.editor.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        window.editor.setTextCursor(cursor)
        window.editor.insertPlainText("xyz")
        cursor = window.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        window.editor.setTextCursor(cursor)

        assert window._expand_snippet_prefix(window.editor) is False
        assert window.editor.toPlainText() == "xyz"
    finally:
        dispose_window(window)
