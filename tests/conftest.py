"""Shared test fixtures.

Qt runs head-less (offscreen) so the UI tests work on CI and in terminals.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.*=false")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _disable_main_window_receiver(monkeypatch):
    """Tests must not bind the shared loopback receiver port or poll browsers."""
    from kyopro_editor.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_sync_receiver", lambda self: None)
    monkeypatch.setattr(MainWindow, "_sync_browser_detection", lambda self: None)
