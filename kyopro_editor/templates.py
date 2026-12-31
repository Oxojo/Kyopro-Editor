"""New-file template storage.

The template lives in ``~/.kyopro_editor/template.cpp``. When the file is
missing, the built-in template is used. A special ``$0`` marker placed in the
template is removed on insertion and the cursor is placed at that position.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .fsutil import read_source, write_text_atomic

log = logging.getLogger(__name__)

DEFAULT_TEMPLATE = """#include <bits/stdc++.h>
using namespace std;

int main() {
\tios::sync_with_stdio(false);
\tcin.tie(nullptr);

\t
}
"""
_CURSOR_ANCHOR = "\t\n}"


def load_template(path: Path) -> str:
    """Return the saved template, or the built-in default when unavailable."""
    path = Path(path)
    try:
        if path.is_file():
            return read_source(path)
    except OSError as exc:
        log.warning("could not read template %s: %s", path, exc)
    return DEFAULT_TEMPLATE


def save_template(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    write_text_atomic(path, normalized)


def ensure_template_file(path: Path) -> None:
    path = Path(path)
    if not path.is_file():
        save_template(path, DEFAULT_TEMPLATE)


def render_template(text: str) -> tuple[str, int]:
    """Return ``(text, cursor_position)`` for inserting *text* into an editor."""
    marker = text.find("$0")
    if marker != -1:
        return text.replace("$0", ""), marker
    anchor = text.find(_CURSOR_ANCHOR)
    if anchor != -1:
        return text, anchor + 1
    return text, len(text)
