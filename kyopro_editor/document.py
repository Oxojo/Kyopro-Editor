"""One open document = one editor tab."""

from __future__ import annotations

from pathlib import Path

from .diagnostics import Diagnostic
from .editor import CodeEditor
from .fsutil import FileStamp
from .highlighter import CppHighlighter


class Document:
    """State shared by the tab bar, autosave logic and the runner."""

    def __init__(
        self,
        editor: CodeEditor,
        highlighter: CppHighlighter | None,
        path: Path | None,
        *,
        stamp: FileStamp | None = None,
        badge_text: str = "",
        badge_kind: str = "muted",
    ) -> None:
        self.editor = editor
        self.highlighter = highlighter
        self.path = path
        self.stamp = stamp
        self.conflict = False
        self.badge_text = badge_text
        self.badge_kind = badge_kind
        self.diagnostics: list[Diagnostic] = []
        self.lint_revision = -1

    @property
    def name(self) -> str:
        return self.path.name if self.path is not None else "無題"

    @property
    def is_untitled(self) -> bool:
        return self.path is None

    @property
    def is_modified(self) -> bool:
        return self.editor.document().isModified()

    def set_badge(self, text: str, kind: str) -> None:
        self.badge_text = text
        self.badge_kind = kind
