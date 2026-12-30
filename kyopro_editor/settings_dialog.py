"""Settings dialog for compiler, editor and autosave options."""

from __future__ import annotations

import shlex

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from .config import DEFAULT_CONFIG, RELEASE_FLAGS, Config


def split_flags(text: str) -> list[str]:
    """Split a compiler flag string, honouring quoted arguments."""
    try:
        parts = shlex.split(text)
    except ValueError:
        parts = text.split()
    return [part for part in parts if part.strip()]


class SettingsDialog(QDialog):
    def __init__(self, config: Config, parent=None) -> None:
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("設定")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # --- compiler ---------------------------------------------------
        compiler_box = QGroupBox("コンパイラ", self)
        compiler_form = QFormLayout(compiler_box)
        compiler_form.setContentsMargins(14, 12, 14, 14)
        compiler_form.setSpacing(10)

        self.command_edit = QLineEdit(config.compiler_command, self)
        self.command_edit.setPlaceholderText("g++")
        compiler_form.addRow("コマンド", self.command_edit)

        self.flags_edit = QLineEdit(" ".join(config.compiler_flags), self)
        self.flags_edit.setPlaceholderText("-std=c++20 -O2 -Wall -Wextra")
        compiler_form.addRow("フラグ", self.flags_edit)

        self.timeout_spin = QSpinBox(self)
        self.timeout_spin.setRange(100, 600_000)
        self.timeout_spin.setSingleStep(100)
        self.timeout_spin.setSuffix(" ms")
        self.timeout_spin.setValue(config.timeout_ms)
        compiler_form.addRow("実行タイムアウト", self.timeout_spin)

        self.pch_check = QCheckBox(
            "PCH でコンパイルを高速化（初回のみ準備）", self
        )
        self.pch_check.setChecked(config.use_pch)
        compiler_form.addRow(self.pch_check)

        self.slim_pch_check = QCheckBox(
            "軽量 PCH でさらに高速化（<format>・<chrono> 等を除く）", self
        )
        self.slim_pch_check.setChecked(config.slim_pch)
        compiler_form.addRow(self.slim_pch_check)

        self.cache_check = QCheckBox(
            "コンパイル結果をキャッシュ（同一コードの再実行を高速化）", self
        )
        self.cache_check.setChecked(config.cache_binaries)
        compiler_form.addRow(self.cache_check)
        layout.addWidget(compiler_box)

        # --- autosave ---------------------------------------------------
        autosave_box = QGroupBox("オートセーブ", self)
        autosave_form = QFormLayout(autosave_box)
        autosave_form.setContentsMargins(14, 12, 14, 14)
        autosave_form.setSpacing(10)

        self.autosave_check = QCheckBox("オートセーブを有効にする", self)
        self.autosave_check.setChecked(config.autosave_enabled)
        autosave_form.addRow(self.autosave_check)

        self.debounce_spin = QSpinBox(self)
        self.debounce_spin.setRange(50, 10_000)
        self.debounce_spin.setSingleStep(50)
        self.debounce_spin.setSuffix(" ms")
        self.debounce_spin.setValue(config.debounce_ms)
        autosave_form.addRow("入力停止後の待ち時間", self.debounce_spin)

        self.focus_check = QCheckBox("ウィンドウが非アクティブになったら保存", self)
        self.focus_check.setChecked(config.save_on_focus_lost)
        autosave_form.addRow(self.focus_check)

        self.restore_check = QCheckBox("起動時に前回のセッションを復元", self)
        self.restore_check.setChecked(config.restore_last_session)
        autosave_form.addRow(self.restore_check)
        layout.addWidget(autosave_box)

        # --- editor -----------------------------------------------------
        editor_box = QGroupBox("エディター", self)
        editor_form = QFormLayout(editor_box)
        editor_form.setContentsMargins(14, 12, 14, 14)
        editor_form.setSpacing(10)

        self.font_combo = QFontComboBox(self)
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        self.font_combo.setCurrentFont(QFont(config.font_family))
        editor_form.addRow("フォント", self.font_combo)

        self.font_size_spin = QSpinBox(self)
        self.font_size_spin.setRange(8, 48)
        self.font_size_spin.setSuffix(" pt")
        self.font_size_spin.setValue(config.font_size)
        editor_form.addRow("文字サイズ", self.font_size_spin)

        self.tab_spin = QSpinBox(self)
        self.tab_spin.setRange(1, 12)
        self.tab_spin.setSuffix(" スペース")
        self.tab_spin.setValue(config.tab_width)
        editor_form.addRow("タブ幅（表示）", self.tab_spin)

        self.indent_tabs_check = QCheckBox("インデントにタブを使用（オフ: スペース）", self)
        self.indent_tabs_check.setChecked(config.indent_with_tabs)
        editor_form.addRow(self.indent_tabs_check)

        self.ligatures_check = QCheckBox(
            "コードリガチャを有効にする（Cascadia Code 等）", self
        )
        self.ligatures_check.setChecked(config.ligatures)
        editor_form.addRow(self.ligatures_check)

        self.live_lint_check = QCheckBox("入力中に構文エラーをチェック（波線表示）", self)
        self.live_lint_check.setChecked(config.live_lint)
        editor_form.addRow(self.live_lint_check)
        layout.addWidget(editor_box)

        note = QLabel(
            "設定は config.json に保存されます。ビルドプロファイルは"
            "「ビルド設定」メニューからも切り替えられます。",
            self,
        )
        note.setObjectName("caption")
        note.setWordWrap(True)
        layout.addWidget(note)

        libraries_box = QGroupBox("Git ライブラリ", self)
        libraries_layout = QVBoxLayout(libraries_box)
        libraries_layout.setContentsMargins(14, 12, 14, 14)
        libraries_layout.setSpacing(8)
        self.libraries_check = QCheckBox(
            "Git リポジトリをライブラリとして参照する（ネットワークを使用）", self
        )
        self.libraries_check.setChecked(config.libraries_enabled)
        libraries_layout.addWidget(self.libraries_check)
        libraries_note = QLabel(
            "main ブランチを ~/.kyopro_editor/libraries に取得し、"
            "#include 挿入と -I の自動設定を有効にします。git が必要です。",
            libraries_box,
        )
        libraries_note.setObjectName("caption")
        libraries_note.setWordWrap(True)
        libraries_layout.addWidget(libraries_note)
        layout.addWidget(libraries_box)

        problems_box = QGroupBox("問題インポート（ブラウザ拡張）", self)
        problems_layout = QVBoxLayout(problems_box)
        problems_layout.setContentsMargins(14, 12, 14, 14)
        problems_layout.setSpacing(8)
        self.receiver_check = QCheckBox(
            "ブラウザ拡張からの問題 URL を受信する（127.0.0.1 のみ）", self
        )
        self.receiver_check.setChecked(config.receiver_enabled)
        problems_layout.addWidget(self.receiver_check)
        port_row = QFormLayout()
        self.receiver_port_spin = QSpinBox(self)
        self.receiver_port_spin.setRange(1024, 65535)
        self.receiver_port_spin.setValue(config.receiver_port)
        port_row.addRow("待受ポート", self.receiver_port_spin)
        problems_layout.addLayout(port_row)
        self.browser_detection_check = QCheckBox(
            "ブラウザで開いている問題を自動検出する（Windows・履歴をローカル参照）",
            self,
        )
        self.browser_detection_check.setChecked(config.browser_detection)
        problems_layout.addWidget(self.browser_detection_check)
        problems_note = QLabel(
            "browser-extension/ をブラウザの拡張機能として読み込み、"
            "待受ポートを拡張機能側の設定と合わせてください。"
            "拡張機能なしでも、対応ブラウザのウィンドウタイトルと履歴から"
            "現在の問題 URL を自動検出します。",
            problems_box,
        )
        problems_note.setObjectName("caption")
        problems_note.setWordWrap(True)
        problems_layout.addWidget(problems_note)
        layout.addWidget(problems_box)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        reset_button = QPushButton("既定値に戻す", self)
        buttons.addButton(reset_button, QDialogButtonBox.ButtonRole.ResetRole)
        reset_button.clicked.connect(self._reset_defaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _reset_defaults(self) -> None:
        compiler = DEFAULT_CONFIG["compiler"]
        autosave = DEFAULT_CONFIG["autosave"]
        editor = DEFAULT_CONFIG["editor"]
        self.command_edit.setText(str(compiler["command"]))
        self.flags_edit.setText(" ".join(RELEASE_FLAGS))
        self.timeout_spin.setValue(int(compiler["timeout_ms"]))
        self.pch_check.setChecked(bool(compiler.get("use_pch", True)))
        self.slim_pch_check.setChecked(bool(compiler.get("slim_pch", True)))
        self.cache_check.setChecked(bool(compiler.get("cache_binaries", True)))
        self.autosave_check.setChecked(bool(autosave["enabled"]))
        self.debounce_spin.setValue(int(autosave["debounce_ms"]))
        self.focus_check.setChecked(bool(autosave["save_on_focus_lost"]))
        self.restore_check.setChecked(bool(autosave["restore_last_session"]))
        self.font_combo.setCurrentFont(QFont(str(editor["font_family"])))
        self.font_size_spin.setValue(int(editor["font_size"]))
        self.tab_spin.setValue(int(editor["tab_width"]))
        self.indent_tabs_check.setChecked(bool(editor.get("indent_with_tabs", True)))
        self.ligatures_check.setChecked(bool(editor.get("ligatures", True)))
        self.live_lint_check.setChecked(bool(editor.get("live_lint", True)))
        self.libraries_check.setChecked(False)
        problems = DEFAULT_CONFIG["problems"]
        self.receiver_check.setChecked(bool(problems.get("receiver_enabled", True)))
        self.receiver_port_spin.setValue(int(problems.get("receiver_port", 17345)))
        self.browser_detection_check.setChecked(
            bool(problems.get("browser_detection", True))
        )

    def apply_to_config(self) -> None:
        config = self._config
        config.compiler_command = self.command_edit.text()
        config.compiler_flags = split_flags(self.flags_edit.text())
        config.timeout_ms = self.timeout_spin.value()
        config.use_pch = self.pch_check.isChecked()
        config.slim_pch = self.slim_pch_check.isChecked()
        config.cache_binaries = self.cache_check.isChecked()
        config.autosave_enabled = self.autosave_check.isChecked()
        config.debounce_ms = self.debounce_spin.value()
        config.save_on_focus_lost = self.focus_check.isChecked()
        config.restore_last_session = self.restore_check.isChecked()
        config.font_family = self.font_combo.currentFont().family()
        config.font_size = self.font_size_spin.value()
        config.tab_width = self.tab_spin.value()
        config.indent_with_tabs = self.indent_tabs_check.isChecked()
        config.ligatures = self.ligatures_check.isChecked()
        config.live_lint = self.live_lint_check.isChecked()
        config.libraries_enabled = self.libraries_check.isChecked()
        config.receiver_enabled = self.receiver_check.isChecked()
        config.receiver_port = self.receiver_port_spin.value()
        config.browser_detection = self.browser_detection_check.isChecked()
        config.save()
