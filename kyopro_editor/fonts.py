"""Load fonts bundled with the application (Cascadia Code for ligatures)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFontDatabase


def bundled_font_dir() -> Path:
    return Path(__file__).resolve().parent / "assets" / "fonts"


def load_bundled_fonts() -> list[str]:
    """Register bundled .ttf/.otf files; returns the loaded family names."""
    families: list[str] = []
    directory = bundled_font_dir()
    if not directory.is_dir():
        return families
    paths = sorted(directory.glob("*.ttf")) + sorted(directory.glob("*.otf"))
    for path in paths:
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            families.extend(QFontDatabase.applicationFontFamilies(font_id))
    return families
