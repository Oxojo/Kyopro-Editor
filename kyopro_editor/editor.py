"""Editor widget: line numbers, current-line highlight, auto-indent, pairs."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QPainter,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QToolTip, QWidget

from .diagnostics import Diagnostic
from .theme import get_theme

OPEN_TO_CLOSE = {
    "(": ")",
    "[": "]",
    "{": "}",
    '"': '"',
    "'": "'",
}
CLOSERS = {closer: opener for opener, closer in OPEN_TO_CLOSE.items()}
SOURCE_SUFFIXES = {
    ".cpp", ".cc", ".cxx", ".c++", ".c",
    ".hpp", ".hh", ".hxx", ".h", ".inl",
}


def monospace_font(family: str, size: int, ligatures: bool = True) -> QFont:
    available = set(QFontDatabase.families())
    if family not in available:
        family = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    font = QFont(family)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setFixedPitch(True)
    font.setPointSize(max(6, int(size)))
    if hasattr(font, "setFeature") and hasattr(QFont, "Tag"):
        try:
            value = 1 if ligatures else 0
            for feature in ("calt", "liga", "clig"):
                font.setFeature(QFont.Tag.fromString(feature), value)
        except Exception:
            pass
    return font


class LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor") -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    file_dropped = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("codeEditor")
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabChangesFocus(False)
        self.setCursorWidth(2)
        self.setAcceptDrops(True)
        self.document().setDocumentMargin(8)

        self._diagnostic_lookup = None
        self._snippet_expander = None

        self._tab_width = 4
        self._indent_with_tabs = True
        self._line_number_area = LineNumberArea(self)
        self._gutter_bg = QColor("#282c34")
        self._gutter_border = QColor("#181a1f")
        self._gutter_text = QColor("#4b5263")
        self._gutter_text_current = QColor("#abb2bf")
        self._current_line_bg = QColor("#2c313a")

        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._on_update_request)
        self.cursorPositionChanged.connect(self._on_cursor_moved)
        self.textChanged.connect(self.reset_diagnostic_tooltip)

        self.set_theme("dark")
        self.set_editor_font("Consolas", 14, 4)
        self._update_gutter_width()
        self._on_cursor_moved()

    # -- configuration -----------------------------------------------------
    def set_theme(self, name: str) -> None:
        colors = get_theme(name)
        self._gutter_bg = QColor(colors["gutter_bg"])
        self._gutter_border = QColor(colors["border"])
        self._gutter_text = QColor(colors["gutter_text"])
        self._gutter_text_current = QColor(colors["gutter_text_current"])
        self._current_line_bg = QColor(colors["current_line"])
        self.setStyleSheet(
            "QPlainTextEdit#codeEditor {"
            f" background: {colors['editor_bg']};"
            f" color: {colors['editor_text']};"
            f" border: 1px solid {colors['border']};"
            f" selection-background-color: {colors['selection']};"
            f" selection-color: {colors['selection_text']};"
            "}"
        )
        self._line_number_area.update()
        self._on_cursor_moved()

    def set_editor_font(
        self, family: str, size: int, tab_width: int, ligatures: bool = True
    ) -> None:
        self._tab_width = max(1, int(tab_width))
        font = monospace_font(family, size, ligatures=ligatures)
        self.setFont(font)
        self.document().setDefaultFont(font)
        self._line_number_area.setFont(font)
        self.setTabStopDistance(
            QFontMetricsF(font).horizontalAdvance(" ") * self._tab_width
        )
        self._update_gutter_width()
        self._on_cursor_moved()

    @property
    def tab_width(self) -> int:
        return self._tab_width

    def set_indent_with_tabs(self, enabled: bool) -> None:
        """Use hard tabs for indentation (default) instead of spaces."""
        self._indent_with_tabs = bool(enabled)

    @property
    def indent_with_tabs(self) -> bool:
        return self._indent_with_tabs

    # -- diagnostics -------------------------------------------------------
    def set_diagnostic_lookup(self, lookup) -> None:
        """Register a callable ``(block, column, text) -> Diagnostic | None``."""
        self._diagnostic_lookup = lookup

    def diagnostic_at(self, position: QPoint) -> Diagnostic | None:
        if self._diagnostic_lookup is None:
            return None
        cursor = self.cursorForPosition(position)
        block = cursor.block()
        return self._diagnostic_lookup(
            block.blockNumber(), cursor.positionInBlock(), block.text()
        )

    def reset_diagnostic_tooltip(self) -> None:
        QToolTip.hideText()

    # -- snippets ----------------------------------------------------------
    def set_snippet_expander(self, expander) -> None:
        """Register a callable that expands the word before the cursor on Tab."""
        self._snippet_expander = expander

    # -- line number gutter -------------------------------------------------
    def line_number_area_width(self) -> int:
        digits = max(3, len(str(max(1, self.blockCount()))))
        return 16 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_width(self) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _on_update_request(self, rect: QRect, dy: int) -> None:
        if dy:
            self._line_number_area.scroll(0, dy)
        else:
            self._line_number_area.update(
                0, rect.y(), self._line_number_area.width(), rect.height()
            )
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        contents = self.contentsRect()
        self._line_number_area.setGeometry(
            QRect(contents.left(), contents.top(), self.line_number_area_width(), contents.height())
        )

    def paint_line_numbers(self, event) -> None:
        painter = QPainter(self._line_number_area)
        painter.fillRect(event.rect(), self._gutter_bg)

        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        bottom = top + self.blockBoundingRect(block).height()
        line_height = self.fontMetrics().height()
        width = self._line_number_area.width()
        current = self.textCursor().blockNumber()

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                if number == current:
                    painter.fillRect(
                        QRectF(0, top, width, line_height), self._current_line_bg
                    )
                painter.setPen(
                    self._gutter_text_current if number == current else self._gutter_text
                )
                painter.drawText(
                    0,
                    int(top),
                    width - 10,
                    line_height,
                    Qt.AlignmentFlag.AlignRight,
                    str(number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + self.blockBoundingRect(block).height()
            number += 1

        painter.setPen(self._gutter_border)
        painter.drawLine(width - 1, event.rect().top(), width - 1, event.rect().bottom())

    def _on_cursor_moved(self) -> None:
        selection = QTextEdit.ExtraSelection()
        selection.format.setBackground(self._current_line_bg)
        selection.format.setProperty(
            QTextFormat.Property.FullWidthSelection, True
        )
        selection.cursor = self.textCursor()
        selection.cursor.clearSelection()
        self.setExtraSelections([selection])
        self._line_number_area.update()

    # -- editing helpers ----------------------------------------------------
    def _char_at(self, position: int) -> str:
        return self.document().characterAt(position)

    def _selected_blocks(self):
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return [cursor.block()]
        document = self.document()
        first = document.findBlock(cursor.selectionStart())
        last = document.findBlock(cursor.selectionEnd())
        if last != first and cursor.selectionEnd() == last.position():
            last = last.previous()
        blocks = []
        block = first
        while block.isValid():
            blocks.append(block)
            if block == last:
                break
            block = block.next()
        return blocks

    def _select_blocks(self, blocks) -> None:
        if not blocks:
            return
        document = self.document()
        first = document.findBlockByNumber(blocks[0].blockNumber())
        last = document.findBlockByNumber(blocks[-1].blockNumber())
        if not first.isValid() or not last.isValid():
            return
        cursor = QTextCursor(document)
        cursor.setPosition(first.position())
        cursor.setPosition(last.position() + last.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)

    def _indent_selection(self, unindent: bool = False) -> bool:
        cursor = self.textCursor()
        had_selection = cursor.hasSelection()
        if not had_selection and not unindent:
            return False
        blocks = self._selected_blocks()
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        for block in blocks:
            text = block.text()
            if unindent:
                remove = 0
                for char in text[: self._tab_width]:
                    if char == " ":
                        remove += 1
                    elif char == "\t":
                        remove += 1
                        break
                    else:
                        break
                if remove:
                    cutter = QTextCursor(block)
                    cutter.setPosition(block.position())
                    cutter.setPosition(
                        block.position() + remove, QTextCursor.MoveMode.KeepAnchor
                    )
                    cutter.removeSelectedText()
            else:
                inserter = QTextCursor(block)
                inserter.setPosition(block.position())
                inserter.insertText(
                    "\t" if self._indent_with_tabs else " " * self._tab_width
                )
        edit.endEditBlock()
        if had_selection:
            self._select_blocks(blocks)
        return True

    def _insert_tab(self) -> None:
        cursor = self.textCursor()
        if cursor.hasSelection():
            self._indent_selection(False)
            return
        if self._indent_with_tabs:
            cursor.insertText("\t")
            return
        column = cursor.positionInBlock()
        spaces = self._tab_width - (column % self._tab_width)
        cursor.insertText(" " * spaces)

    def _insert_newline(self) -> None:
        cursor = self.textCursor()
        if cursor.hasSelection():
            cursor.removeSelectedText()

        block = cursor.block()
        text = block.text()
        position = cursor.positionInBlock()
        before = text[:position]
        after = text[position:]
        indent = before[: len(before) - len(before.lstrip(" \t"))]

        stripped = before.rstrip(" \t")
        opener = stripped[-1:] if stripped else ""
        unit = "\t" if self._indent_with_tabs else " " * self._tab_width
        extra = unit if opener in ("{", "(", "[") else ""
        closer = OPEN_TO_CLOSE.get(opener, "")

        cursor.beginEditBlock()
        cursor.insertText("\n" + indent + extra)
        if extra and closer and after.lstrip().startswith(closer):
            cursor.insertText("\n" + indent)
            cursor.movePosition(QTextCursor.MoveOperation.PreviousBlock)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        cursor.endEditBlock()
        self.setTextCursor(cursor)

    def _handle_pair_typing(self, text: str) -> bool:
        cursor = self.textCursor()

        # Typing a closing character right before the same character "steps over" it.
        if (
            text in CLOSERS
            and not cursor.hasSelection()
            and self._char_at(cursor.position()) == text
        ):
            cursor.movePosition(QTextCursor.MoveOperation.Right)
            self.setTextCursor(cursor)
            return True

        if text in OPEN_TO_CLOSE:
            closer = OPEN_TO_CLOSE[text]
            if cursor.hasSelection():
                selected = cursor.selectedText()
                cursor.beginEditBlock()
                cursor.insertText(text + selected + closer)
                cursor.endEditBlock()
                start = cursor.position() - len(selected) - len(closer)
                selection = QTextCursor(self.document())
                selection.setPosition(start)
                selection.setPosition(start + len(selected), QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(selection)
                return True

            previous = self._char_at(cursor.position() - 1)
            if text in ('"', "'") and previous and (previous.isalnum() or previous == "_"):
                return False

            following = self._char_at(cursor.position())
            if following and not (following.isspace() or following in ")]},;<"):
                return False

            cursor.beginEditBlock()
            cursor.insertText(text + closer)
            cursor.endEditBlock()
            cursor.movePosition(QTextCursor.MoveOperation.Left)
            self.setTextCursor(cursor)
            return True
        return False

    def _handle_backspace(self) -> bool:
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        position = cursor.position()
        if position <= 0:
            return False
        before = self._char_at(position - 1)
        after = self._char_at(position)
        if OPEN_TO_CLOSE.get(before) == after:
            cutter = QTextCursor(self.document())
            cutter.setPosition(position - 1)
            cutter.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
            cutter.removeSelectedText()
            return True
        return False

    def toggle_comment(self) -> None:
        blocks = self._selected_blocks()
        if not blocks:
            return
        non_empty = [block.text() for block in blocks if block.text().strip()]
        all_commented = bool(non_empty) and all(
            line.lstrip().startswith("//") for line in non_empty
        )

        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        for block in blocks:
            text = block.text()
            stripped = text.lstrip(" \t")
            if not stripped:
                continue
            indent = len(text) - len(stripped)
            if all_commented:
                remove = 3 if stripped.startswith("// ") else 2
                cutter = QTextCursor(block)
                cutter.setPosition(block.position() + indent)
                cutter.setPosition(
                    block.position() + indent + remove,
                    QTextCursor.MoveMode.KeepAnchor,
                )
                cutter.removeSelectedText()
            else:
                inserter = QTextCursor(block)
                inserter.setPosition(block.position() + indent)
                inserter.insertText("// ")
        edit.endEditBlock()
        self._select_blocks(blocks)

    # -- events -------------------------------------------------------------
    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.reset_diagnostic_tooltip()
        key = event.key()
        modifiers = event.modifiers()
        cursor = self.textCursor()

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._insert_newline()
            return
        if key == Qt.Key.Key_Tab and modifiers == Qt.KeyboardModifier.NoModifier:
            if (
                not cursor.hasSelection()
                and self._snippet_expander is not None
                and self._snippet_expander(self)
            ):
                return
            self._insert_tab()
            return
        if key == Qt.Key.Key_Backtab:
            self._indent_selection(True)
            return
        if key == Qt.Key.Key_Backspace and modifiers == Qt.KeyboardModifier.NoModifier:
            if self._handle_backspace():
                return
        if key == Qt.Key.Key_Slash and modifiers == Qt.KeyboardModifier.ControlModifier:
            self.toggle_comment()
            return
        if key == Qt.Key.Key_Home and modifiers == Qt.KeyboardModifier.NoModifier:
            # Smart home: jump to first non-space character, then to column 0.
            text = cursor.block().text()
            first = len(text) - len(text.lstrip(" \t"))
            if cursor.positionInBlock() != first:
                cursor.setPosition(cursor.block().position() + first)
                self.setTextCursor(cursor)
                return
        if key == Qt.Key.Key_Escape and modifiers == Qt.KeyboardModifier.ControlModifier:
            return

        text = event.text()
        if text and len(text) == 1 and self._handle_pair_typing(text):
            return

        super().keyPressEvent(event)

    def viewportEvent(self, event) -> bool:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.ToolTip:
            diagnostic = self.diagnostic_at(event.pos())
            if diagnostic is None:
                QToolTip.hideText()
                return False
            label = "エラー" if diagnostic.is_error else "警告"
            QToolTip.showText(
                event.globalPos(),
                f"{label} ({diagnostic.line}:{diagnostic.column})\n{diagnostic.message}",
                self,
            )
            return True
        if event.type() == QEvent.Type.Leave:
            self.reset_diagnostic_tooltip()
        return super().viewportEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.reset_diagnostic_tooltip()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.reset_diagnostic_tooltip()
        modifiers = event.modifiers()
        delta = event.angleDelta()
        pixels = event.pixelDelta()

        if not (modifiers & Qt.KeyboardModifier.ControlModifier):
            horizontal = self.horizontalScrollBar()
            if horizontal is not None:
                step = max(20, self.fontMetrics().lineSpacing() * 3)

                # Native horizontal wheel / touchpad tilt.
                if delta.x() != 0 or pixels.x() != 0:
                    if pixels.x() != 0:
                        amount = pixels.x()
                    else:
                        amount = int(round(delta.x() / 120.0 * step))
                        if amount == 0 and delta.x() != 0:
                            amount = 1 if delta.x() > 0 else -1
                    horizontal.setValue(horizontal.value() + amount)
                    event.accept()
                    return

                # Shift + vertical wheel -> horizontal scroll.
                if (
                    (modifiers & Qt.KeyboardModifier.ShiftModifier)
                    and (delta.y() != 0 or pixels.y() != 0)
                ):
                    if pixels.y() != 0:
                        amount = pixels.y()
                    else:
                        amount = int(round(delta.y() / 120.0 * step))
                        if amount == 0 and delta.y() != 0:
                            amount = 1 if delta.y() > 0 else -1
                    horizontal.setValue(horizontal.value() - amount)
                    event.accept()
                    return

        super().wheelEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._dropped_path(event) is not None:
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._dropped_path(event) is not None:
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API
        path = self._dropped_path(event)
        if path is not None:
            event.acceptProposedAction()
            self.file_dropped.emit(str(path))
            return
        super().dropEvent(event)

    @staticmethod
    def _dropped_path(event) -> Path | None:
        mime = event.mimeData()
        if not mime.hasUrls():
            return None
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() in SOURCE_SUFFIXES:
                return path
        return None
