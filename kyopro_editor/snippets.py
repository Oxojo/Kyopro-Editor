"""Snippets: built-in snippets, user snippets, rendering and the insert palette."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
)

log = logging.getLogger(__name__)

PREFIX_RE = re.compile(r"^[A-Za-z0-9_]+$")
_PLACEHOLDER_RE = re.compile(r"\$\{(\d+):([^}]*)\}|\$(\d+)")


@dataclass(frozen=True)
class Snippet:
    prefix: str
    name: str
    description: str
    body: str
    builtin: bool = False


BUILTIN_SNIPPETS: list[Snippet] = [
    Snippet(
        prefix="all",
        name="all マクロ",
        description="sort(all(a)) などで使う範囲マクロ",
        body="#define all(x) (x).begin(), (x).end()",
        builtin=True,
    ),
    Snippet(
        prefix="chmax",
        name="chmax 関数",
        description="a を b で最大化するユーティリティ",
        body=(
            "template <class T> bool chmax(T& a, const T& b) {\n"
            "\tif (a < b) { a = b; return true; }\n"
            "\treturn false;\n"
            "}"
        ),
        builtin=True,
    ),
    Snippet(
        prefix="chmin",
        name="chmin 関数",
        description="a を b で最小化するユーティリティ",
        body=(
            "template <class T> bool chmin(T& a, const T& b) {\n"
            "\tif (b < a) { a = b; return true; }\n"
            "\treturn false;\n"
            "}"
        ),
        builtin=True,
    ),
    Snippet(
        prefix="io",
        name="入出力高速化",
        description="sync_with_stdio と cin.tie の定型",
        body="ios::sync_with_stdio(false);\ncin.tie(nullptr);",
        builtin=True,
    ),
    Snippet(
        prefix="modpow",
        name="modpow 関数",
        description="繰り返し二乗法による a^e mod m",
        body=(
            "long long modpow(long long a, long long e, long long mod) {\n"
            "\tlong long r = 1;\n"
            "\ta %= mod;\n"
            "\twhile (e > 0) {\n"
            "\t\tif (e & 1) r = r * a % mod;\n"
            "\t\ta = a * a % mod;\n"
            "\t\te >>= 1;\n"
            "\t}\n"
            "\treturn r;\n"
            "}"
        ),
        builtin=True,
    ),
    Snippet(
        prefix="printv",
        name="配列を空白区切りで出力",
        description="vector などを 1 行で出力",
        body="for (auto &x : ${1:a}) cout << x << ' '; cout << '\\n';",
        builtin=True,
    ),
    Snippet(
        prefix="rep",
        name="for i = 0..n-1",
        description="0 から n-1 までのループ",
        body="for (int i = 0; i < ${1:n}; ++i) {\n\t$0\n}",
        builtin=True,
    ),
    Snippet(
        prefix="repi",
        name="for i = n-1..0",
        description="n-1 から 0 までの逆順ループ",
        body="for (int i = ${1:n} - 1; i >= 0; --i) {\n\t$0\n}",
        builtin=True,
    ),
    Snippet(
        prefix="yesno",
        name="Yes / No 出力",
        description="条件に応じて Yes か No を出力",
        body="cout << (${1:cond} ? \"Yes\" : \"No\") << '\\n';",
        builtin=True,
    ),
]


@dataclass(frozen=True)
class RenderedSnippet:
    text: str
    placeholders: dict[int, tuple[int, int]]
    final_offset: int | None


def load_user_snippets(path: Path) -> list[Snippet]:
    """Load user snippets from JSON; malformed entries are ignored."""
    path = Path(path)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("could not read snippets: %s", exc)
        return []

    if isinstance(raw, dict):
        raw = raw.get("snippets", [])
    if not isinstance(raw, list):
        return []

    snippets: list[Snippet] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        prefix = str(entry.get("prefix", "")).strip()
        body = entry.get("body")
        if not prefix or not PREFIX_RE.match(prefix):
            continue
        if not isinstance(body, str) or not body.strip():
            continue
        name = str(entry.get("name") or prefix).strip()
        description = str(entry.get("description") or "").strip()
        snippets.append(
            Snippet(
                prefix=prefix,
                name=name,
                description=description,
                body=body,
                builtin=False,
            )
        )
    return snippets


def load_snippets(path: Path) -> list[Snippet]:
    """Built-ins merged with user snippets (same prefix is overridden)."""
    merged = {snippet.prefix: snippet for snippet in BUILTIN_SNIPPETS}
    for snippet in load_user_snippets(path):
        merged[snippet.prefix] = snippet
    return sorted(merged.values(), key=lambda snippet: snippet.prefix.lower())


def ensure_snippets_file(path: Path) -> None:
    path = Path(path)
    if path.is_file():
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[]\n", encoding="utf-8")
    except OSError as exc:
        log.warning("could not create snippets file: %s", exc)


def render_body(body: str, indent: str = "") -> RenderedSnippet:
    """Expand ``${1:default}`` / ``$1`` / ``$0`` and indent continuation lines."""
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    if indent:
        body = body.replace("\n", "\n" + indent)

    pieces: list[str] = []
    placeholders: dict[int, tuple[int, int]] = {}
    final_offset: int | None = None
    offset = 0
    last = 0

    for match in _PLACEHOLDER_RE.finditer(body):
        chunk = body[last : match.start()]
        pieces.append(chunk)
        offset += len(chunk)

        if match.group(1) is not None:
            number = int(match.group(1))
            default = match.group(2)
        else:
            number = int(match.group(3))
            default = ""

        if number == 0:
            if final_offset is None:
                final_offset = offset
        else:
            if number not in placeholders:
                placeholders[number] = (offset, offset + len(default))
            pieces.append(default)
            offset += len(default)
        last = match.end()

    pieces.append(body[last:])
    return RenderedSnippet("".join(pieces), placeholders, final_offset)


def insert_snippet(editor, snippet: Snippet) -> None:
    """Insert ``snippet`` at the current cursor, aligned with the line's indent."""
    cursor = editor.textCursor()
    if cursor.hasSelection():
        cursor.removeSelectedText()

    block_text = cursor.block().text()
    position = cursor.positionInBlock()
    prefix = block_text[:position]
    indent = prefix[: len(prefix) - len(prefix.lstrip(" \t"))]

    rendered = render_body(snippet.body, indent)
    start = cursor.position()
    cursor.beginEditBlock()
    cursor.insertText(rendered.text)
    cursor.endEditBlock()

    document = editor.document()
    if rendered.placeholders:
        number = min(rendered.placeholders)
        begin, end = rendered.placeholders[number]
        selection = QTextCursor(document)
        selection.setPosition(start + begin)
        selection.setPosition(start + end, QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(selection)
    else:
        offset = (
            rendered.final_offset
            if rendered.final_offset is not None
            else len(rendered.text)
        )
        caret = QTextCursor(document)
        caret.setPosition(start + offset)
        editor.setTextCursor(caret)

    editor.ensureCursorVisible()
    editor.setFocus()


class _SearchEdit(QLineEdit):
    moveUp = Signal()
    moveDown = Signal()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() == Qt.Key.Key_Down:
            self.moveDown.emit()
            return
        if event.key() == Qt.Key.Key_Up:
            self.moveUp.emit()
            return
        super().keyPressEvent(event)


class SnippetPalette(QDialog):
    """Searchable snippet picker."""

    def __init__(self, snippets: list[Snippet], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("スニペットを挿入")
        self.setMinimumSize(640, 480)
        self._snippets = list(snippets)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.search_edit = _SearchEdit(self)
        self.search_edit.setPlaceholderText(
            "スニペットを検索（prefix / 名前 / 説明）"
        )
        self.search_edit.setClearButtonEnabled(True)
        layout.addWidget(self.search_edit)

        self.list_widget = QListWidget(self)
        self.list_widget.setObjectName("snippetList")
        layout.addWidget(self.list_widget, 1)

        self.description_label = QLabel("", self)
        self.description_label.setObjectName("caption")
        layout.addWidget(self.description_label)

        self.preview = QPlainTextEdit(self)
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(150)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(10)
        self.preview.setFont(font)
        layout.addWidget(self.preview)

        hint = QLabel(
            "プレフィックスを入力して Tab でも展開できます。"
            "ユーザー定義は「編集 > スニペット設定を開く」から追加できます。",
            self,
        )
        hint.setObjectName("caption")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("挿入")
        self._ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self._accept_selected)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.search_edit.textChanged.connect(self._filter)
        self.search_edit.returnPressed.connect(self._accept_selected)
        self.search_edit.moveUp.connect(lambda: self._move(-1))
        self.search_edit.moveDown.connect(lambda: self._move(1))
        self.list_widget.itemDoubleClicked.connect(
            lambda _item: self._accept_selected()
        )
        self.list_widget.currentRowChanged.connect(self._update_preview)

        self._filter("")
        self.search_edit.setFocus()

    # ------------------------------------------------------------------
    def selected_snippet(self) -> Snippet | None:
        item = self.list_widget.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _filter(self, text: str) -> None:
        query = text.strip().lower()
        self.list_widget.clear()
        for snippet in self._snippets:
            haystack = f"{snippet.prefix} {snippet.name} {snippet.description}".lower()
            if query and query not in haystack:
                continue
            item = QListWidgetItem(f"{snippet.prefix}  —  {snippet.name}")
            item.setData(Qt.ItemDataRole.UserRole, snippet)
            if snippet.description:
                item.setToolTip(snippet.description)
            self.list_widget.addItem(item)
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)
        self._update_preview()
        self._ok_button.setEnabled(self.list_widget.count() > 0)

    def _move(self, delta: int) -> None:
        count = self.list_widget.count()
        if count == 0:
            return
        row = max(0, min(count - 1, self.list_widget.currentRow() + delta))
        self.list_widget.setCurrentRow(row)

    def _update_preview(self) -> None:
        snippet = self.selected_snippet()
        if snippet is None:
            self.preview.clear()
            self.description_label.setText("")
            return
        self.description_label.setText(
            snippet.description or "（説明なし）"
        )
        self.preview.setPlainText(snippet.body)

    def _accept_selected(self) -> None:
        if self.selected_snippet() is not None:
            self.accept()
