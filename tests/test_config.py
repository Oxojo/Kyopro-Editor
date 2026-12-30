from __future__ import annotations

import json

import pytest

from kyopro_editor.config import (
    DEBUG_FLAGS,
    DEFAULT_CONFIG,
    RELEASE_FLAGS,
    Config,
)
from kyopro_editor.paths import AppPaths


@pytest.fixture()
def paths(tmp_path) -> AppPaths:
    return AppPaths(tmp_path / "home")


def test_defaults(paths):
    config = Config(paths)
    assert config.compiler_command == "g++"
    assert config.compiler_flags == list(RELEASE_FLAGS)
    assert config.timeout_ms == 3000
    assert config.autosave_enabled is True
    assert config.debounce_ms == 800
    assert config.font_family == "Cascadia Code"
    assert config.font_size == 14
    assert config.tab_width == 4
    assert config.ligatures is True
    assert config.indent_with_tabs is True
    assert config.live_lint is True
    assert config.libraries_enabled is False
    assert config.libraries == []
    assert config.receiver_enabled is True
    assert config.receiver_port == 17345
    assert config.browser_detection is True
    assert config.use_pch is True
    assert config.slim_pch is True
    assert config.cache_binaries is True
    assert config.is_fast_profile is False
    assert config.last_opened_file == ""
    assert (config.window_width, config.window_height) == (1200, 800)


def test_missing_and_broken_file(paths):
    config = Config.load(paths)
    assert config.compiler_command == "g++"

    paths.root.mkdir(parents=True, exist_ok=True)
    paths.config_file.write_text("{not json", encoding="utf-8")
    config = Config.load(paths)
    assert config.compiler_command == "g++"


def test_merge_keeps_unknown_keys_and_sanitises(paths):
    data = {
        "compiler": {"timeout_ms": 99, "flags": ["-std=c++17"], "extra": "keep-me"},
        "editor": {"font_size": "huge", "tab_width": 99},
        "autosave": {"enabled": "false"},
        "future_section": {"hello": "world"},
    }
    config = Config(paths, data)
    assert config.timeout_ms == 100  # clamped to the minimum
    assert config.compiler_flags == ["-std=c++17"]
    assert config.font_size == 14
    assert config.tab_width == 12  # clamped to the maximum
    assert config.autosave_enabled is False
    assert config.data["future_section"] == {"hello": "world"}
    assert config.data["compiler"]["extra"] == "keep-me"


def test_save_load_roundtrip(paths):
    config = Config(paths)
    config.compiler_command = "clang++"
    config.compiler_flags = list(DEBUG_FLAGS)
    config.timeout_ms = 5000
    config.font_family = "Cascadia Mono"
    config.indent_with_tabs = False
    config.live_lint = False
    config.ligatures = False
    config.slim_pch = False
    config.cache_binaries = False
    config.receiver_enabled = False
    config.receiver_port = 18080
    config.browser_detection = False
    config.set_window_size(1440, 900)
    config.last_opened_file = str(paths.root / "a.cpp")
    config.save()

    raw = json.loads(paths.config_file.read_text(encoding="utf-8"))
    assert raw["compiler"]["command"] == "clang++"
    assert raw["session"]["window_width"] == 1440

    reloaded = Config.load(paths)
    assert reloaded.compiler_command == "clang++"
    assert reloaded.is_debug_profile is True
    assert reloaded.timeout_ms == 5000
    assert reloaded.font_family == "Cascadia Mono"
    assert reloaded.indent_with_tabs is False
    assert reloaded.live_lint is False
    assert reloaded.ligatures is False
    assert reloaded.slim_pch is False
    assert reloaded.cache_binaries is False
    assert reloaded.receiver_enabled is False
    assert reloaded.receiver_port == 18080
    assert reloaded.browser_detection is False
    assert reloaded.window_width == 1440
    assert reloaded.last_opened_file.endswith("a.cpp")


def test_window_size_is_clamped(paths):
    config = Config(paths)
    config.set_window_size(10, 10)
    assert (config.window_width, config.window_height) == (800, 560)


def test_flags_defaults_when_empty(paths):
    config = Config(paths, {"compiler": {"flags": []}})
    assert config.compiler_flags == list(DEFAULT_CONFIG["compiler"]["flags"])


def test_legacy_consolas_config_migrates_to_ligature_font(paths):
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.config_file.write_text(
        json.dumps({"editor": {"font_family": "Consolas", "font_size": 15}}),
        encoding="utf-8",
    )
    config = Config.load(paths)
    assert config.font_family == "Cascadia Code"
    assert config.ligatures is True
    assert config.font_size == 15


def test_legacy_custom_font_is_preserved(paths):
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.config_file.write_text(
        json.dumps({"editor": {"font_family": "MyMono"}}),
        encoding="utf-8",
    )
    config = Config.load(paths)
    assert config.font_family == "MyMono"
    assert config.ligatures is True
