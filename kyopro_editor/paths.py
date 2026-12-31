"""Application data locations.

Everything the editor persists lives below a single directory:

    ~/.kyopro_editor/
    |-- config.json
    |-- snippets.json
    |-- template.cpp
    |-- problems/
    |-- autosave/
    |   |-- unsaved_draft.cpp
    |   `-- last_stdin.txt
    `-- bin/
        |-- _temp_runner.exe
        `-- cache/
            `-- <key>.exe / <key>.json

The root can be overridden with the ``KYOPRO_EDITOR_HOME`` environment
variable, which is mostly useful for tests and portable installs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_DIR_NAME = ".kyopro_editor"
ENV_HOME = "KYOPRO_EDITOR_HOME"


def default_home() -> Path:
    override = os.environ.get(ENV_HOME)
    if override:
        return Path(override).expanduser()
    return Path.home() / APP_DIR_NAME


@dataclass(frozen=True)
class AppPaths:
    """Resolved on-disk locations used by the application."""

    root: Path

    @classmethod
    def default(cls) -> "AppPaths":
        return cls(default_home())

    @property
    def config_file(self) -> Path:
        return self.root / "config.json"

    @property
    def autosave_dir(self) -> Path:
        return self.root / "autosave"

    @property
    def draft_file(self) -> Path:
        return self.autosave_dir / "unsaved_draft.cpp"

    @property
    def stdin_file(self) -> Path:
        return self.autosave_dir / "last_stdin.txt"

    @property
    def snippets_file(self) -> Path:
        return self.root / "snippets.json"

    @property
    def template_file(self) -> Path:
        return self.root / "template.cpp"

    @property
    def libraries_dir(self) -> Path:
        return self.root / "libraries"

    @property
    def problems_dir(self) -> Path:
        return self.root / "problems"

    @property
    def pch_dir(self) -> Path:
        return self.root / "pch"

    @property
    def bin_dir(self) -> Path:
        return self.root / "bin"

    @property
    def cache_dir(self) -> Path:
        return self.bin_dir / "cache"

    @property
    def temp_binary(self) -> Path:
        name = "_temp_runner.exe" if os.name == "nt" else "_temp_runner"
        return self.bin_dir / name

    def ensure(self) -> None:
        """Create the directory tree. Safe to call repeatedly."""
        self.autosave_dir.mkdir(parents=True, exist_ok=True)
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.libraries_dir.mkdir(parents=True, exist_ok=True)
        self.problems_dir.mkdir(parents=True, exist_ok=True)
        self.pch_dir.mkdir(parents=True, exist_ok=True)
