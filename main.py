"""Launcher used by the packaged executable and by ``python main.py``."""

from __future__ import annotations

from kyopro_editor.app import main

if __name__ == "__main__":
    raise SystemExit(main())
