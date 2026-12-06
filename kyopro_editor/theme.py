"""Visual themes (dark by default, optional light) and the Qt stylesheet."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

DEFAULT_THEME = "dark"
THEME_LABELS = {"dark": "ダーク", "light": "ライト"}

DARK: dict = {
    # surfaces
    "window": "#1e2227",
    "surface": "#21252b",
    "surface_alt": "#181b20",
    "raised": "#282c34",
    "sidebar_bg": "#21252b",
    "menu_bg": "#2c313a",
    "menu_border": "#181a1f",
    "border": "#181a1f",
    "border_strong": "#3a3f4b",
    "hover": "#2c313a",
    # text
    "text": "#abb2bf",
    "text_strong": "#d7dae0",
    "muted": "#7f848e",
    # accents
    "accent": "#61afef",
    "accent_hover": "#528bcc",
    "selection": "#3e4451",
    "selection_text": "#e6e6e6",
    "input_bg": "#1b1f24",
    "input_border": "#3a3f4b",
    "scrollbar": "#4b5263",
    "scrollbar_hover": "#5c6370",
    # tabs
    "tab_bar_bg": "#21252b",
    "tab_active_bg": "#282c34",
    "tab_active_text": "#d7dae0",
    "tab_inactive_text": "#7f848e",
    # editor
    "editor_bg": "#282c34",
    "editor_text": "#abb2bf",
    "gutter_bg": "#282c34",
    "gutter_text": "#4b5263",
    "gutter_text_current": "#abb2bf",
    "current_line": "#2c313a",
    # actions
    "run_bg": "#2f9e44",
    "run_hover": "#2b8a3e",
    "run_text": "#ffffff",
    "stop_bg": "#c24040",
    "stop_hover": "#a83232",
    "stop_text": "#ffffff",
    # editor panel titles
    "group_title": "#9aa1ad",
    # diagnostics
    "diag_error": "#ff7b86",
    "diag_warning": "#e5c07b",
    # syntax
    "syntax": {
        "keyword": "#c678dd",
        "type": "#e5c07b",
        "number": "#d19a66",
        "function": "#61afef",
        "string": "#98c379",
        "comment": "#5c6370",
        "preprocessor": "#c678dd",
    },
}

LIGHT: dict = {
    "window": "#f3f4f6",
    "surface": "#ffffff",
    "surface_alt": "#f7f8fa",
    "raised": "#ffffff",
    "sidebar_bg": "#f8f9fb",
    "menu_bg": "#ffffff",
    "menu_border": "#dfe2e7",
    "border": "#e5e7eb",
    "border_strong": "#d7dae0",
    "hover": "#eef1f5",
    "text": "#1f2937",
    "text_strong": "#111827",
    "muted": "#9097a1",
    "accent": "#1d4ed8",
    "accent_hover": "#1e40af",
    "selection": "#bcd7fd",
    "selection_text": "#10243b",
    "input_bg": "#ffffff",
    "input_border": "#d7dae0",
    "scrollbar": "#ccd2da",
    "scrollbar_hover": "#b7bfc9",
    "tab_bar_bg": "#edeff2",
    "tab_active_bg": "#ffffff",
    "tab_active_text": "#111827",
    "tab_inactive_text": "#5f6874",
    "editor_bg": "#fbfbfd",
    "editor_text": "#1f2328",
    "gutter_bg": "#f2f3f6",
    "gutter_text": "#9aa2ad",
    "gutter_text_current": "#334155",
    "current_line": "#eef4fb",
    "run_bg": "#17803d",
    "run_hover": "#14682f",
    "run_text": "#ffffff",
    "stop_bg": "#c92a2a",
    "stop_hover": "#a92222",
    "stop_text": "#ffffff",
    "group_title": "#4b5563",
    "diag_error": "#cf222e",
    "diag_warning": "#b45309",
    "syntax": {
        "keyword": "#cf222e",
        "type": "#953800",
        "number": "#0550ae",
        "function": "#6639ba",
        "string": "#0a3069",
        "comment": "#6e7781",
        "preprocessor": "#8250df",
    },
}

THEMES = {"dark": DARK, "light": LIGHT}

BADGE_STYLES = {
    "dark": {
        "editing": ("#3a2f16", "#e5c07b", "#5c4b22"),
        "saved": ("#1d3a28", "#98c379", "#2f5c40"),
        "warning": ("#3a3016", "#e5c07b", "#6b5a26"),
        "error": ("#3d2226", "#e06c75", "#6b3339"),
        "muted": ("#2c313a", "#9aa0aa", "#3a3f4b"),
    },
    "light": {
        "editing": ("#fff7ed", "#b45309", "#fed7aa"),
        "saved": ("#effaf3", "#15803d", "#c3ebd4"),
        "warning": ("#fffbe6", "#92610a", "#f0d68a"),
        "error": ("#fff1f0", "#b91c1c", "#f3c3c1"),
        "muted": ("#f3f4f6", "#4b5563", "#e5e7eb"),
    },
}

STATUS_COLORS = {
    "dark": {
        "ok": "#98c379",
        "error": "#e06c75",
        "warn": "#e5c07b",
        "info": "#61afef",
        "muted": "#7f848e",
    },
    "light": {
        "ok": "#15803d",
        "error": "#b91c1c",
        "warn": "#b45309",
        "info": "#1d4ed8",
        "muted": "#6b7280",
    },
}

STYLESHEET = """
QMainWindow, QDialog { background: %(window)s; color: %(text)s; }
QWidget { color: %(text)s; }

QMenuBar {
    background: %(surface)s;
    border-bottom: 1px solid %(border)s;
    padding: 2px 6px;
}
QMenuBar::item {
    padding: 6px 10px;
    border-radius: 4px;
    background: transparent;
}
QMenuBar::item:selected { background: %(hover)s; }

QMenu {
    background: %(menu_bg)s;
    border: 1px solid %(menu_border)s;
    padding: 6px;
}
QMenu::item { padding: 6px 26px 6px 22px; border-radius: 4px; }
QMenu::item:selected { background: %(selection)s; color: %(selection_text)s; }
QMenu::item:disabled { color: %(muted)s; }
QMenu::separator { height: 1px; background: %(border_strong)s; margin: 5px 10px; }

QToolBar {
    background: %(surface)s;
    border-bottom: 1px solid %(border)s;
    padding: 7px 10px;
    spacing: 6px;
}
QToolBar::separator { width: 1px; background: %(border_strong)s; margin: 4px 8px; }

QToolButton {
    padding: 6px 10px;
    border-radius: 6px;
    background: transparent;
    color: %(text)s;
}
QToolButton:hover { background: %(hover)s; }
QToolButton:pressed { background: %(selection)s; }
QToolButton:disabled { color: %(muted)s; }

QPushButton {
    padding: 6px 12px;
    border-radius: 6px;
    border: 1px solid %(border_strong)s;
    background: %(raised)s;
    color: %(text)s;
}
QPushButton:hover { background: %(hover)s; }
QPushButton:pressed { background: %(selection)s; }
QPushButton:disabled { color: %(muted)s; background: %(surface_alt)s; }

QPushButton#runButton {
    background: %(run_bg)s;
    border: 1px solid %(run_bg)s;
    color: %(run_text)s;
    font-weight: 600;
    padding: 8px 20px;
}
QPushButton#runButton:hover { background: %(run_hover)s; }
QPushButton#runButton:disabled {
    background: %(surface_alt)s;
    border: 1px solid %(border_strong)s;
    color: %(muted)s;
}

QPushButton#stopButton {
    background: %(stop_bg)s;
    border: 1px solid %(stop_bg)s;
    color: %(stop_text)s;
    font-weight: 600;
    padding: 8px 20px;
}
QPushButton#stopButton:hover { background: %(stop_hover)s; }

QPushButton#ghostButton {
    padding: 3px 10px;
    font-size: 11px;
    color: %(text)s;
    background: %(raised)s;
    border: 1px solid %(border_strong)s;
}
QPushButton#ghostButton:hover { background: %(hover)s; }

QPushButton#badgeAction {
    padding: 3px 10px;
    font-size: 11px;
    color: %(text_strong)s;
    background: %(raised)s;
    border: 1px solid %(border_strong)s;
}
QPushButton#badgeAction:hover { background: %(hover)s; }

QPushButton#lintStatus {
    border: none;
    background: transparent;
    padding: 0 10px;
    font-weight: 600;
}
QPushButton#lintStatus:hover { background: %(hover)s; border-radius: 4px; }

QPushButton#welcomePrimary {
    padding: 9px 18px;
    background: %(run_bg)s;
    border: 1px solid %(run_bg)s;
    color: %(run_text)s;
    font-weight: 600;
}
QPushButton#welcomePrimary:hover { background: %(run_hover)s; }

QPlainTextEdit {
    background: %(editor_bg)s;
    border: 1px solid %(border)s;
    border-radius: 7px;
    color: %(editor_text)s;
    selection-background-color: %(selection)s;
    selection-color: %(selection_text)s;
}
QPlainTextEdit#codeEditor { border: 1px solid %(border)s; }
QPlainTextEdit#stdinEditor, QPlainTextEdit#outputEditor {
    border: 1px solid %(border_strong)s;
}

QGroupBox {
    background: %(raised)s;
    border: 1px solid %(border)s;
    border-radius: 9px;
    margin-top: 24px;
    padding: 0px;
    font-weight: 600;
    color: %(group_title)s;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 14px;
    top: 4px;
    padding: 0 4px;
    color: %(group_title)s;
    font-weight: 600;
}

QFrame#resultCard {
    background: %(raised)s;
    border: 1px solid %(border)s;
    border-radius: 9px;
}
QLabel#caption { color: %(muted)s; font-size: 11px; }
QLabel#value { color: %(text_strong)s; font-weight: 600; font-size: 11pt; }
QLabel#fileLabel { color: %(text)s; font-weight: 600; }

QWidget#sidebar { background: %(sidebar_bg)s; border-right: 1px solid %(border)s; }
QLabel#sidebarTitle {
    color: %(muted)s;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
    padding: 10px 12px 2px 12px;
}
QLabel#sidebarPath {
    color: %(text_strong)s;
    padding: 0 12px 6px 12px;
    font-weight: 600;
}
QLabel#sidebarEmpty { color: %(muted)s; padding: 18px 12px; }
QTreeView#folderTree {
    background: %(sidebar_bg)s;
    border: none;
    color: %(text)s;
    outline: 0;
    show-decoration-selected: 0;
}
QTreeView#folderTree::item { padding: 3px 2px; border: none; }
QTreeView#folderTree::item:hover { background: %(hover)s; }
QTreeView#folderTree::item:selected {
    background: %(selection)s;
    color: %(selection_text)s;
}

QTreeWidget {
    background: %(input_bg)s;
    border: 1px solid %(border_strong)s;
    border-radius: 6px;
    color: %(text)s;
    outline: 0;
}
QTreeWidget::item { padding: 4px 2px; }
QTreeWidget::item:hover { background: %(hover)s; }
QTreeWidget::item:selected {
    background: %(selection)s;
    color: %(selection_text)s;
}

QWidget#welcome { background: %(editor_bg)s; }
QLabel#welcomeTitle { color: %(text_strong)s; font-size: 24pt; font-weight: 600; }
QLabel#welcomeHint { color: %(muted)s; font-size: 10pt; }
QLabel#welcomeKeys { color: %(muted)s; font-size: 9pt; }

QTabWidget::pane { border: none; background: %(editor_bg)s; }
QTabWidget::tab-bar { left: 0; }
QTabBar { background: %(tab_bar_bg)s; }
QTabBar::tab {
    background: %(tab_bar_bg)s;
    color: %(tab_inactive_text)s;
    padding: 7px 14px;
    margin-right: 1px;
    border: none;
    border-right: 1px solid %(border)s;
    min-width: 70px;
    max-width: 240px;
}
QTabBar::tab:selected {
    background: %(tab_active_bg)s;
    color: %(tab_active_text)s;
}
QTabBar::tab:hover { color: %(tab_active_text)s; }
QTabBar::close-button {
    subcontrol-position: right;
    margin-left: 4px;
}
QToolButton#tabClose {
    border: none;
    background: transparent;
    color: %(muted)s;
    font-size: 12px;
    padding: 0;
}
QToolButton#tabClose:hover {
    background: %(border_strong)s;
    color: %(text_strong)s;
    border-radius: 3px;
}

QSplitter::handle { background: %(border)s; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:hover { background: %(border_strong)s; }

QStatusBar {
    background: %(surface)s;
    border-top: 1px solid %(border)s;
    color: %(muted)s;
}
QStatusBar::item { border: none; }
QStatusBar QLabel { color: %(muted)s; padding: 0 8px; }
QStatusBar QLabel#statusSeparator { color: %(border_strong)s; padding: 0; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical {
    background: %(scrollbar)s; border-radius: 4px; min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: %(scrollbar_hover)s; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }

QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal {
    background: %(scrollbar)s; border-radius: 4px; min-width: 28px;
}
QScrollBar::handle:horizontal:hover { background: %(scrollbar_hover)s; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: none; }

QToolTip {
    background: %(menu_bg)s;
    color: %(text_strong)s;
    border: 1px solid %(border_strong)s;
    padding: 5px 8px;
}

QLineEdit, QSpinBox, QFontComboBox, QComboBox {
    background: %(input_bg)s;
    border: 1px solid %(input_border)s;
    border-radius: 6px;
    padding: 5px 8px;
    color: %(text)s;
    min-height: 18px;
}
QLineEdit:focus, QSpinBox:focus, QFontComboBox:focus, QComboBox:focus {
    border: 1px solid %(accent)s;
}
QCheckBox { spacing: 8px; color: %(text)s; }

QListWidget {
    background: %(input_bg)s;
    border: 1px solid %(border_strong)s;
    border-radius: 6px;
    color: %(text)s;
    outline: 0;
}
QListWidget::item { padding: 7px 9px; border-radius: 4px; }
QListWidget::item:hover { background: %(hover)s; }
QListWidget::item:selected {
    background: %(selection)s;
    color: %(selection_text)s;
}
QTabWidget#settingsTabs::pane {
    border: 1px solid %(border)s;
    border-radius: 8px;
    background: %(raised)s;
}
QTabBar#settingsTabBar::tab {
    background: %(surface_alt)s;
    color: %(muted)s;
    padding: 7px 16px;
    border: 1px solid %(border)s;
    border-bottom: none;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
}
QTabBar#settingsTabBar::tab:selected {
    background: %(raised)s;
    color: %(text_strong)s;
}
"""


def normalize_theme(name: str | None) -> str:
    return name if name in THEMES else DEFAULT_THEME


def get_theme(name: str | None) -> dict:
    return THEMES[normalize_theme(name)]


def syntax_colors(name: str | None) -> dict[str, str]:
    return dict(get_theme(name)["syntax"])


def badge_style(name: str | None, kind: str) -> tuple[str, str, str]:
    styles = BADGE_STYLES[normalize_theme(name)]
    return styles.get(kind, styles["muted"])


def status_color(name: str | None, kind: str) -> str:
    colors = STATUS_COLORS[normalize_theme(name)]
    return colors.get(kind, colors["muted"])


def apply_theme(app: QApplication, name: str = DEFAULT_THEME) -> None:
    theme_name = normalize_theme(name)
    colors = get_theme(theme_name)
    flat = {key: value for key, value in colors.items() if isinstance(value, str)}

    app.setStyle("Fusion")

    font = QFont()
    for family in ("Yu Gothic UI", "Meiryo UI", "Segoe UI"):
        if family in QFontDatabase.families():
            font.setFamily(family)
            break
    font.setPointSize(9)
    app.setFont(font)

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(flat["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(flat["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(flat["input_bg"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(flat["surface_alt"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(flat["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(flat["raised"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(flat["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(flat["selection"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(flat["selection_text"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(flat["menu_bg"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(flat["text_strong"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(flat["muted"]))
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET % flat)
