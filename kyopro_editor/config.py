"""Application settings (``~/.kyopro_editor/config.json``)."""

from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
from typing import Any

from .paths import AppPaths

log = logging.getLogger(__name__)

RELEASE_FLAGS = ("-std=c++20", "-O2", "-Wall", "-Wextra")
FAST_FLAGS = ("-std=c++20", "-O1", "-Wall", "-Wextra")
DEBUG_FLAGS = (
    "-std=c++20",
    "-O0",
    "-g",
    "-fsanitize=address,undefined",
    "-Wall",
    "-Wextra",
)

DEFAULT_CONFIG: dict[str, Any] = {
    "compiler": {
        "command": "g++",
        "flags": list(RELEASE_FLAGS),
        "timeout_ms": 3000,
        "use_pch": True,
        "slim_pch": True,
        "cache_binaries": True,
    },
    "autosave": {
        "enabled": True,
        "debounce_ms": 800,
        "save_on_focus_lost": True,
        "restore_last_session": True,
    },
    "editor": {
        "font_family": "Cascadia Code",
        "font_size": 14,
        "tab_width": 4,
        "theme": "dark",
        "indent_with_tabs": True,
        "live_lint": True,
        "ligatures": True,
    },
    "session": {
        "last_opened_file": "",
        "window_width": 1200,
        "window_height": 800,
        "open_files": [],
        "last_folder": "",
        "draft_open": False,
        "active_file": "",
    },
    "libraries": {
        "enabled": False,
        "items": [],
    },
    "problems": {
        "receiver_enabled": True,
        "receiver_port": 17345,
        "browser_detection": True,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _as_int(value: Any, default: int, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if minimum is not None:
        number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _as_str(value: Any, default: str) -> str:
    if isinstance(value, str):
        return value
    return default


class Config:
    """Typed access to the JSON configuration with defaults and sanitising."""

    def __init__(self, paths: AppPaths, data: dict[str, Any] | None = None) -> None:
        self.paths = paths
        self.data = _deep_merge(DEFAULT_CONFIG, data or {})

    # -- persistence -----------------------------------------------------
    @classmethod
    def load(cls, paths: AppPaths) -> "Config":
        raw: dict[str, Any] = {}
        try:
            text = paths.config_file.read_text(encoding="utf-8")
        except FileNotFoundError:
            pass
        except OSError as exc:
            log.warning("could not read %s: %s", paths.config_file, exc)
        else:
            try:
                parsed = json.loads(text)
            except ValueError as exc:
                log.warning("ignoring broken config file: %s", exc)
            else:
                if isinstance(parsed, dict):
                    raw = parsed
                else:
                    log.warning("config root is not an object, using defaults")
        editor = raw.get("editor")
        if isinstance(editor, dict) and "ligatures" not in editor:
            # Upgrade configs written before ligatures existed. Keep custom
            # fonts; only the legacy Consolas default moves to Cascadia Code.
            editor["ligatures"] = True
            if editor.get("font_family", "Consolas") == "Consolas":
                editor["font_family"] = "Cascadia Code"
        return cls(paths, raw)

    def save(self) -> None:
        try:
            self.paths.ensure()
            payload = json.dumps(self.data, ensure_ascii=False, indent=2) + "\n"
            tmp = self.paths.config_file.with_name(self.paths.config_file.name + ".tmp")
            tmp.write_text(payload, encoding="utf-8", newline="\n")
            os.replace(tmp, self.paths.config_file)
        except OSError as exc:  # never crash because settings could not be written
            log.warning("could not save config: %s", exc)

    # -- helpers ---------------------------------------------------------
    def _section(self, name: str) -> dict[str, Any]:
        value = self.data.get(name)
        if not isinstance(value, dict):
            value = {}
            self.data[name] = value
        return value

    def _set(self, section: str, key: str, value: Any) -> None:
        self._section(section)[key] = value

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)

    def update(self, updates: dict[str, Any]) -> None:
        self.data = _deep_merge(self.data, updates)

    # -- compiler --------------------------------------------------------
    @property
    def compiler_command(self) -> str:
        value = _as_str(self._section("compiler").get("command"), "g++").strip()
        return value or "g++"

    @compiler_command.setter
    def compiler_command(self, value: str) -> None:
        self._set("compiler", "command", value.strip() or "g++")

    @property
    def compiler_flags(self) -> list[str]:
        raw = self._section("compiler").get("flags")
        if not isinstance(raw, list):
            return list(RELEASE_FLAGS)
        flags = [str(item) for item in raw if isinstance(item, str) and item.strip()]
        return flags or list(RELEASE_FLAGS)

    @compiler_flags.setter
    def compiler_flags(self, value: list[str]) -> None:
        self._set("compiler", "flags", list(value))

    @property
    def timeout_ms(self) -> int:
        return _as_int(
            self._section("compiler").get("timeout_ms"), 3000, minimum=100, maximum=600_000
        )

    @timeout_ms.setter
    def timeout_ms(self, value: int) -> None:
        self._set("compiler", "timeout_ms", int(value))

    @property
    def is_debug_profile(self) -> bool:
        return any("sanitize" in flag for flag in self.compiler_flags)

    @property
    def is_fast_profile(self) -> bool:
        if self.is_debug_profile:
            return False
        flags = set(self.compiler_flags)
        return "-O0" in flags or "-O1" in flags

    @property
    def use_pch(self) -> bool:
        return _as_bool(self._section("compiler").get("use_pch"), True)

    @use_pch.setter
    def use_pch(self, value: bool) -> None:
        self._set("compiler", "use_pch", bool(value))

    @property
    def slim_pch(self) -> bool:
        return _as_bool(self._section("compiler").get("slim_pch"), True)

    @slim_pch.setter
    def slim_pch(self, value: bool) -> None:
        self._set("compiler", "slim_pch", bool(value))

    @property
    def cache_binaries(self) -> bool:
        return _as_bool(self._section("compiler").get("cache_binaries"), True)

    @cache_binaries.setter
    def cache_binaries(self, value: bool) -> None:
        self._set("compiler", "cache_binaries", bool(value))

    # -- autosave ---------------------------------------------------------
    @property
    def autosave_enabled(self) -> bool:
        return _as_bool(self._section("autosave").get("enabled"), True)

    @autosave_enabled.setter
    def autosave_enabled(self, value: bool) -> None:
        self._set("autosave", "enabled", bool(value))

    @property
    def debounce_ms(self) -> int:
        return _as_int(
            self._section("autosave").get("debounce_ms"), 800, minimum=50, maximum=10_000
        )

    @debounce_ms.setter
    def debounce_ms(self, value: int) -> None:
        self._set("autosave", "debounce_ms", int(value))

    @property
    def save_on_focus_lost(self) -> bool:
        return _as_bool(self._section("autosave").get("save_on_focus_lost"), True)

    @save_on_focus_lost.setter
    def save_on_focus_lost(self, value: bool) -> None:
        self._set("autosave", "save_on_focus_lost", bool(value))

    @property
    def restore_last_session(self) -> bool:
        return _as_bool(self._section("autosave").get("restore_last_session"), True)

    @restore_last_session.setter
    def restore_last_session(self, value: bool) -> None:
        self._set("autosave", "restore_last_session", bool(value))

    # -- editor -----------------------------------------------------------
    @property
    def font_family(self) -> str:
        value = _as_str(
            self._section("editor").get("font_family"), "Cascadia Code"
        ).strip()
        return value or "Cascadia Code"

    @font_family.setter
    def font_family(self, value: str) -> None:
        self._set("editor", "font_family", value.strip() or "Cascadia Code")

    @property
    def ligatures(self) -> bool:
        return _as_bool(self._section("editor").get("ligatures"), True)

    @ligatures.setter
    def ligatures(self, value: bool) -> None:
        self._set("editor", "ligatures", bool(value))

    @property
    def font_size(self) -> int:
        return _as_int(self._section("editor").get("font_size"), 14, minimum=6, maximum=48)

    @font_size.setter
    def font_size(self, value: int) -> None:
        self._set("editor", "font_size", int(value))

    @property
    def tab_width(self) -> int:
        return _as_int(self._section("editor").get("tab_width"), 4, minimum=1, maximum=12)

    @tab_width.setter
    def tab_width(self, value: int) -> None:
        self._set("editor", "tab_width", int(value))

    @property
    def theme(self) -> str:
        value = _as_str(self._section("editor").get("theme"), "dark").lower()
        return value if value in ("dark", "light") else "dark"

    @theme.setter
    def theme(self, value: str) -> None:
        self._set("editor", "theme", value if value in ("dark", "light") else "dark")

    @property
    def indent_with_tabs(self) -> bool:
        return _as_bool(self._section("editor").get("indent_with_tabs"), True)

    @indent_with_tabs.setter
    def indent_with_tabs(self, value: bool) -> None:
        self._set("editor", "indent_with_tabs", bool(value))

    @property
    def live_lint(self) -> bool:
        return _as_bool(self._section("editor").get("live_lint"), True)

    @live_lint.setter
    def live_lint(self, value: bool) -> None:
        self._set("editor", "live_lint", bool(value))

    # -- session ----------------------------------------------------------
    @property
    def last_opened_file(self) -> str:
        return _as_str(self._section("session").get("last_opened_file"), "")

    @last_opened_file.setter
    def last_opened_file(self, value: str) -> None:
        self._set("session", "last_opened_file", value)

    @property
    def open_files(self) -> list[str]:
        raw = self._section("session").get("open_files")
        if not isinstance(raw, list):
            return []
        return [str(item) for item in raw if isinstance(item, str) and item.strip()]

    @property
    def last_folder(self) -> str:
        return _as_str(self._section("session").get("last_folder"), "")

    @property
    def draft_open(self) -> bool:
        return _as_bool(self._section("session").get("draft_open"), False)

    @property
    def active_file(self) -> str:
        return _as_str(self._section("session").get("active_file"), "")

    def set_session_state(
        self,
        *,
        open_files: list[str],
        active_file: str,
        draft_open: bool,
        last_folder: str,
    ) -> None:
        session = self._section("session")
        session["open_files"] = list(open_files)
        session["active_file"] = active_file
        session["draft_open"] = bool(draft_open)
        session["last_folder"] = last_folder
        session["last_opened_file"] = (
            "" if active_file in ("", "__draft__") else active_file
        )

    @property
    def window_width(self) -> int:
        return _as_int(self._section("session").get("window_width"), 1200, minimum=800)

    @property
    def window_height(self) -> int:
        return _as_int(self._section("session").get("window_height"), 800, minimum=560)

    def set_window_size(self, width: int, height: int) -> None:
        self._set("session", "window_width", max(800, int(width)))
        self._set("session", "window_height", max(560, int(height)))

    # -- git libraries -----------------------------------------------------
    @property
    def libraries_enabled(self) -> bool:
        return _as_bool(self._section("libraries").get("enabled"), False)

    @libraries_enabled.setter
    def libraries_enabled(self, value: bool) -> None:
        self._set("libraries", "enabled", bool(value))

    @property
    def libraries(self) -> list[dict[str, str]]:
        raw = self._section("libraries").get("items")
        if not isinstance(raw, list):
            return []
        items: list[dict[str, str]] = []
        seen: set[str] = set()
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            url = _as_str(entry.get("url"), "").strip()
            name = _as_str(entry.get("name"), "").strip()
            if not url or not name or name in seen:
                continue
            seen.add(name)
            items.append(
                {
                    "url": url,
                    "name": name,
                    "branch": _as_str(entry.get("branch"), "main").strip() or "main",
                    "include_dir": _as_str(entry.get("include_dir"), "").strip(),
                }
            )
        return items

    def set_libraries(self, items: list[dict[str, str]]) -> None:
        self._set("libraries", "items", copy.deepcopy(items))

    # -- problem importer --------------------------------------------------
    @property
    def receiver_enabled(self) -> bool:
        return _as_bool(self._section("problems").get("receiver_enabled"), True)

    @receiver_enabled.setter
    def receiver_enabled(self, value: bool) -> None:
        self._set("problems", "receiver_enabled", bool(value))

    @property
    def receiver_port(self) -> int:
        return _as_int(
            self._section("problems").get("receiver_port"),
            17345,
            minimum=1024,
            maximum=65535,
        )

    @receiver_port.setter
    def receiver_port(self, value: int) -> None:
        self._set("problems", "receiver_port", max(1024, min(65535, int(value))))

    @property
    def browser_detection(self) -> bool:
        return _as_bool(self._section("problems").get("browser_detection"), True)

    @browser_detection.setter
    def browser_detection(self, value: bool) -> None:
        self._set("problems", "browser_detection", bool(value))
