from __future__ import annotations

import pytest

from kyopro_editor.config import DEBUG_FLAGS, FAST_FLAGS, Config
from kyopro_editor.paths import AppPaths
from kyopro_editor.settings_dialog import SettingsDialog, split_flags


def test_split_flags_handles_quotes():
    assert split_flags("-std=c++17 -O3") == ["-std=c++17", "-O3"]
    assert split_flags('-DNAME="a b"') == ["-DNAME=a b"]
    assert split_flags('-I"C:\\Program Files\\x"') == ["-IC:\\Program Files\\x"]
    assert split_flags("") == []


def test_settings_dialog_applies_values(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    config = Config(paths)

    dialog = SettingsDialog(config)
    try:
        dialog.command_edit.setText("clang++")
        dialog.flags_edit.setText("-std=c++20 -O1 -Wall")
        dialog.timeout_spin.setValue(1500)
        dialog.autosave_check.setChecked(False)
        dialog.debounce_spin.setValue(500)
        dialog.focus_check.setChecked(False)
        dialog.restore_check.setChecked(False)
        dialog.font_size_spin.setValue(16)
        dialog.tab_spin.setValue(2)
        dialog.indent_tabs_check.setChecked(False)
        dialog.ligatures_check.setChecked(False)
        dialog.live_lint_check.setChecked(False)
        dialog.libraries_check.setChecked(True)
        dialog.pch_check.setChecked(False)
        dialog.slim_pch_check.setChecked(False)
        dialog.cache_check.setChecked(False)
        dialog.receiver_check.setChecked(False)
        dialog.receiver_port_spin.setValue(18080)
        dialog.browser_detection_check.setChecked(False)
        dialog.apply_to_config()
    finally:
        dialog.deleteLater()

    reloaded = Config.load(paths)
    assert reloaded.compiler_command == "clang++"
    assert reloaded.compiler_flags == ["-std=c++20", "-O1", "-Wall"]
    assert reloaded.timeout_ms == 1500
    assert reloaded.autosave_enabled is False
    assert reloaded.debounce_ms == 500
    assert reloaded.save_on_focus_lost is False
    assert reloaded.restore_last_session is False
    assert reloaded.font_size == 16
    assert reloaded.tab_width == 2
    assert reloaded.indent_with_tabs is False
    assert reloaded.live_lint is False
    assert reloaded.ligatures is False
    assert reloaded.libraries_enabled is True
    assert reloaded.use_pch is False
    assert reloaded.slim_pch is False
    assert reloaded.cache_binaries is False
    assert reloaded.receiver_enabled is False
    assert reloaded.receiver_port == 18080
    assert reloaded.browser_detection is False


def test_settings_dialog_reset_defaults(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    config = Config(paths)
    config.compiler_flags = list(DEBUG_FLAGS)
    config.timeout_ms = 12345

    dialog = SettingsDialog(config)
    try:
        dialog._reset_defaults()
        dialog.apply_to_config()
    finally:
        dialog.deleteLater()

    reloaded = Config.load(paths)
    assert reloaded.timeout_ms == 3000
    assert reloaded.is_debug_profile is False
    assert reloaded.indent_with_tabs is True
    assert reloaded.live_lint is True
    assert reloaded.ligatures is True
    assert reloaded.libraries_enabled is False
    assert reloaded.use_pch is True
    assert reloaded.slim_pch is True
    assert reloaded.cache_binaries is True
    assert reloaded.receiver_enabled is True
    assert reloaded.receiver_port == 17345
    assert reloaded.browser_detection is True


def test_profile_switch_updates_flags(qapp, tmp_path):
    from kyopro_editor.main_window import MainWindow

    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    config = Config(paths)
    window = MainWindow(paths, config)
    try:
        window._set_profile(True)
        assert window.config.compiler_flags == list(DEBUG_FLAGS)
        assert window.config.is_debug_profile is True
        assert "sanitize" in window._compiler_label.text()

        window._set_profile_kind("fast")
        assert window.config.compiler_flags == list(FAST_FLAGS)
        assert window.config.is_fast_profile is True
        assert window._fast_action.isChecked() is True
        assert "-O1" in window._compiler_label.text()

        window._set_profile(False)
        assert window.config.is_debug_profile is False
        assert window.config.is_fast_profile is False
        assert "-O2" in window.config.compiler_flags
        assert window._release_action.isChecked() is True
    finally:
        window._autosave_timer.stop()
        window._stdin_timer.stop()
        window.deleteLater()
