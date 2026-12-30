from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QFont, QTextCursor, QWheelEvent
from PySide6.QtWidgets import QApplication

from kyopro_editor.editor import CodeEditor, monospace_font


@pytest.fixture()
def editor(qapp):
    widget = CodeEditor()
    widget.set_editor_font("Consolas", 12, 4)
    yield widget
    widget.deleteLater()


def put_cursor(editor: CodeEditor, position: int, *, anchor: int | None = None) -> None:
    cursor = editor.textCursor()
    cursor.setPosition(position)
    if anchor is not None:
        cursor.setPosition(anchor, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)


def test_quote_auto_close_and_skip(editor):
    editor.setPlainText("")
    put_cursor(editor, 0)

    assert editor._handle_pair_typing('"') is True
    assert editor.toPlainText() == '""'
    assert editor.textCursor().position() == 1

    # The second quote steps over the auto-inserted closer.
    assert editor._handle_pair_typing('"') is True
    assert editor.toPlainText() == '""'
    assert editor.textCursor().position() == 2


def test_bracket_auto_close_and_skip(editor):
    editor.setPlainText("")
    put_cursor(editor, 0)

    assert editor._handle_pair_typing("{") is True
    assert editor.toPlainText() == "{}"
    assert editor.textCursor().position() == 1

    assert editor._handle_pair_typing("}") is True
    assert editor.toPlainText() == "{}"
    assert editor.textCursor().position() == 2


def test_apostrophe_after_word_is_not_auto_closed(editor):
    editor.setPlainText("don")
    put_cursor(editor, 3)
    assert editor._handle_pair_typing("'") is False
    assert editor.toPlainText() == "don"


def test_typing_newline_inside_braces_keeps_indent(editor):
    editor.setPlainText("{}")
    put_cursor(editor, 1)

    editor._insert_newline()
    assert editor.toPlainText() == "{\n\t\n}"
    cursor = editor.textCursor()
    assert cursor.blockNumber() == 1
    assert cursor.positionInBlock() == 1


def test_newline_preserves_existing_indentation(editor):
    editor.setPlainText("    int x;")
    put_cursor(editor, len("    int x;"))
    editor._insert_newline()
    assert editor.toPlainText() == "    int x;\n    "


def test_newline_preserves_tab_indentation(editor):
    editor.setPlainText("\tint x;")
    put_cursor(editor, len("\tint x;"))
    editor._insert_newline()
    assert editor.toPlainText() == "\tint x;\n\t"


def test_tab_inserts_a_tab_character(editor):
    editor.setPlainText("ab")
    put_cursor(editor, 0)
    editor._insert_tab()
    assert editor.toPlainText() == "\tab"
    assert editor.indent_with_tabs is True


def test_tab_inserts_spaces_when_configured(editor):
    editor.set_indent_with_tabs(False)
    editor.setPlainText("ab")
    put_cursor(editor, 0)
    editor._insert_tab()
    assert editor.toPlainText() == "    ab"


def test_indent_and_unindent_selection(editor):
    editor.setPlainText("a\nb\n")
    put_cursor(editor, 0, anchor=3)

    assert editor._indent_selection(False) is True
    assert editor.toPlainText() == "\ta\n\tb\n"

    assert editor._indent_selection(True) is True
    assert editor.toPlainText() == "a\nb\n"


def test_toggle_comment_roundtrip(editor):
    editor.setPlainText("int main() {\n    return 0;\n}\n")
    cursor = editor.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    editor.setTextCursor(cursor)

    editor.toggle_comment()
    text = editor.toPlainText()
    assert text.startswith("// int main() {")
    assert "\n    // return 0;" in text

    editor.toggle_comment()
    assert "//" not in editor.toPlainText()


def test_line_number_area_grows_with_line_count(editor):
    editor.setPlainText("x\n" * 5)
    narrow = editor.line_number_area_width()
    editor.setPlainText("x\n" * 2000)
    assert editor.line_number_area_width() >= narrow


def _wheel_event(editor: CodeEditor, *, dy: int = 0, dx: int = 0, modifiers=Qt.KeyboardModifier.NoModifier):
    local = QPointF(100, 50)
    global_pos = QPointF(editor.mapToGlobal(QPoint(100, 50)))
    return QWheelEvent(
        local,
        global_pos,
        QPoint(0, 0),
        QPoint(dx, dy),
        Qt.MouseButton.NoButton,
        modifiers,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def test_shift_wheel_scrolls_horizontally(editor):
    editor.resize(400, 200)
    editor.show()
    editor.setPlainText("x" * 4000)
    QApplication.processEvents()
    horizontal = editor.horizontalScrollBar()
    assert horizontal.maximum() > 0

    horizontal.setValue(0)
    QApplication.sendEvent(
        editor.viewport(),
        _wheel_event(editor, dy=-120, modifiers=Qt.KeyboardModifier.ShiftModifier),
    )
    assert horizontal.value() > 0
    scrolled = horizontal.value()

    QApplication.sendEvent(
        editor.viewport(),
        _wheel_event(editor, dy=120, modifiers=Qt.KeyboardModifier.ShiftModifier),
    )
    assert horizontal.value() < scrolled

    # Ctrl + wheel is zoom, so it must not take the horizontal path.
    horizontal.setValue(0)
    QApplication.sendEvent(
        editor.viewport(),
        _wheel_event(editor, dy=-120, modifiers=Qt.KeyboardModifier.ControlModifier),
    )
    assert horizontal.value() == 0


def test_native_horizontal_wheel_scrolls(editor):
    editor.resize(400, 200)
    editor.show()
    editor.setPlainText("x" * 4000)
    QApplication.processEvents()
    horizontal = editor.horizontalScrollBar()
    horizontal.setValue(0)
    QApplication.sendEvent(editor.viewport(), _wheel_event(editor, dx=120))
    assert horizontal.value() > 0


def test_ligature_features_can_be_toggled(editor):
    calt = QFont.Tag.fromString("calt")
    liga = QFont.Tag.fromString("liga")

    enabled = monospace_font("Cascadia Code", 14, ligatures=True)
    assert enabled.featureValue(calt) == 1
    assert enabled.featureValue(liga) == 1

    disabled = monospace_font("Cascadia Code", 14, ligatures=False)
    assert disabled.featureValue(calt) == 0
    assert disabled.featureValue(liga) == 0


def test_editor_font_applies_ligature_setting(editor):
    calt = QFont.Tag.fromString("calt")
    editor.set_editor_font("Cascadia Code", 14, 4, ligatures=True)
    assert editor.font().featureValue(calt) == 1
    editor.set_editor_font("Cascadia Code", 14, 4, ligatures=False)
    assert editor.font().featureValue(calt) == 0
