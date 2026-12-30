"""Application entry point."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from . import APP_NAME, __version__
from .config import Config
from .fonts import load_bundled_fonts
from .icon import build_icon
from .main_window import MainWindow
from .paths import AppPaths
from .snippets import ensure_snippets_file
from .theme import apply_theme


def _first_existing_target(arguments: list[str]) -> Path | None:
    for argument in arguments:
        if argument.startswith("-"):
            continue
        candidate = Path(argument).expanduser()
        if candidate.is_file() or candidate.is_dir():
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    app = QApplication([sys.argv[0], *arguments])
    load_bundled_fonts()
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("KyoproEditor")
    app.setApplicationVersion(__version__)

    if os.name == "nt":
        try:  # give the taskbar a stable identity so the icon is grouped
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "KyoproEditor.App"
            )
        except (AttributeError, OSError):
            pass

    app.setWindowIcon(build_icon())

    paths = AppPaths.default()
    paths.ensure()
    ensure_snippets_file(paths.snippets_file)
    config = Config.load(paths)
    config.save()
    apply_theme(app, config.theme)

    window = MainWindow(paths=paths, config=config)
    window.show()

    target = _first_existing_target(arguments)
    if target is not None:
        if target.is_dir():
            window.open_folder(target)
        else:
            window.open_file(target)

    return app.exec()
