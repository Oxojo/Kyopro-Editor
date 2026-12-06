"""C++ syntax highlighting, including diagnostic wavy underlines.

Everything lives in a single ``QSyntaxHighlighter`` per document: a second
highlighter repainting the same blocks would wipe the syntax colours.
"""

from __future__ import annotations

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from .diagnostics import TOKEN_STOP_CHARS, Diagnostic, diagnostic_range
from .theme import get_theme, syntax_colors


def _format(
    color: str,
    *,
    bold: bool = False,
    italic: bool = False,
) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(color))
    if bold:
        fmt.setFontWeight(QFont.Weight.Bold)
    if italic:
        fmt.setFontItalic(True)
    return fmt


def _wave_format(color: str) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
    fmt.setUnderlineColor(QColor(color))
    return fmt


KEYWORDS = """
alignas alignof and and_eq asm auto bitand bitor break case catch class compl
concept const consteval constexpr constinit const_cast continue co_await co_return
co_yield decltype default delete do dynamic_cast else enum explicit export extern
false final friend goto if inline mutable namespace new noexcept not not_eq
nullptr operator or or_eq override private protected public register
reinterpret_cast requires return static static_assert static_cast struct switch
template this thread_local throw true try typedef typeid typename union using
virtual volatile while xor xor_eq
"""

TYPES = """
bool char char8_t char16_t char32_t double float int long short signed size_t
ssize_t unsigned void wchar_t ptrdiff_t int8_t int16_t int32_t int64_t uint8_t
uint16_t uint32_t uint64_t string wstring vector map multimap set multiset
unordered_map unordered_set pair tuple array deque queue stack priority_queue
bitset valarray complex optional variant function shared_ptr unique_ptr
weak_ptr make_pair make_tuple
"""


class CppHighlighter(QSyntaxHighlighter):
    """A lightweight C++ highlighter with error/warning squiggles."""

    def __init__(self, document=None, theme: str = "dark") -> None:
        super().__init__(document)
        self._string_format = _format("#0a3069")
        self._comment_format = _format("#6e7781", italic=True)
        self._preprocessor_format = _format("#8250df", bold=True)
        self._diagnostic_error = _wave_format("#ff7b86")
        self._diagnostic_warning = _wave_format("#e5c07b")
        self._diagnostics: dict[int, list[Diagnostic]] = {}
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self.set_theme(theme)

    def set_theme(self, name: str) -> None:
        colors = syntax_colors(name)
        theme = get_theme(name)
        self._string_format = _format(colors["string"])
        self._comment_format = _format(colors["comment"], italic=True)
        self._preprocessor_format = _format(colors["preprocessor"], bold=True)
        self._diagnostic_error = _wave_format(theme["diag_error"])
        self._diagnostic_warning = _wave_format(theme["diag_warning"])

        self._rules = []

        def add(pattern: str, fmt: QTextCharFormat) -> None:
            self._rules.append((QRegularExpression(pattern), fmt))

        # Order matters: later rules win on overlapping ranges.
        add(
            r"\b(?:0[xX][0-9a-fA-F']+|0[bB][01']+|\d[\d']*(?:\.\d+)?(?:[eE][+-]?\d+)?)[uUlLfF]*\b",
            _format(colors["number"]),
        )
        add(r"\b[A-Za-z_]\w*(?=\s*\()", _format(colors["function"]))
        add(r"\b(?:" + "|".join(KEYWORDS.split()) + r")\b", _format(colors["keyword"]))
        add(r"\b(?:" + "|".join(TYPES.split()) + r")\b", _format(colors["type"]))
        add(r"^\s*#\s*[A-Za-z_]\w*", self._preprocessor_format)
        add(r'"(?:\\.|[^"\\])*"', self._string_format)
        add(r"'(?:\\.|[^'\\])*'", self._string_format)
        add(r"//[^\n]*", self._comment_format)

        if self.document() is not None:
            self.rehighlight()

    # -- diagnostics -------------------------------------------------------
    def set_diagnostics(self, diagnostics: list[Diagnostic]) -> None:
        self._diagnostics = {}
        for diagnostic in diagnostics:
            self._diagnostics.setdefault(max(0, diagnostic.line - 1), []).append(
                diagnostic
            )
        self.rehighlight()

    def clear_diagnostics(self) -> None:
        self.set_diagnostics([])

    def diagnostic_at(
        self, block_number: int, column: int, text: str
    ) -> Diagnostic | None:
        """Find the diagnostic under a 0-based column in a block."""
        diagnostics = self._diagnostics.get(block_number)
        if not diagnostics:
            return None
        for diagnostic in diagnostics:
            start, length = diagnostic_range(text, diagnostic)
            if length and start <= column <= start + length:
                return diagnostic
        return None

    # -- QSyntaxHighlighter ------------------------------------------------
    def highlightBlock(self, text: str) -> None:
        for regex, fmt in self._rules:
            iterator = regex.globalMatch(text)
            while iterator.hasNext():
                match = iterator.next()
                self.setFormat(
                    match.capturedStart(), match.capturedLength(), fmt
                )

        # <bits/stdc++.h> in an #include line
        stripped = text.lstrip()
        if stripped.startswith("#") and "include" in stripped:
            start = text.find("<")
            end = text.find(">", start + 1) if start >= 0 else -1
            if start >= 0 and end > start:
                self.setFormat(start, end - start + 1, self._string_format)

        # Multi-line /* ... */ comments
        self.setCurrentBlockState(0)
        start_index = 0
        if self.previousBlockState() != 1:
            start_index = text.find("/*")
        while start_index >= 0:
            end_index = text.find("*/", start_index + 2)
            if end_index == -1:
                self.setCurrentBlockState(1)
                length = len(text) - start_index
            else:
                length = end_index - start_index + 2
            self.setFormat(start_index, length, self._comment_format)
            start_index = text.find("/*", start_index + length)

        self._highlight_diagnostics(text)

    def _highlight_diagnostics(self, text: str) -> None:
        if not text:
            return
        diagnostics = self._diagnostics.get(self.currentBlock().blockNumber())
        if not diagnostics:
            return
        for diagnostic in diagnostics:
            start, length = diagnostic_range(text, diagnostic)
            if length <= 0:
                continue
            fmt = (
                self._diagnostic_error
                if diagnostic.is_error
                else self._diagnostic_warning
            )
            self.setFormat(start, length, fmt)
