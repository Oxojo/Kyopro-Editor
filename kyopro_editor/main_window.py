"""Main window: folder sidebar, editor tabs, autosave and the run engine."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QCloseEvent,
    QColor,
    QFontMetrics,
    QKeySequence,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTabBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__
from .browser_detect import (
    browser_kind_for_process,
    find_problem_url_in_history,
    foreground_window_info,
)
from .config import DEBUG_FLAGS, FAST_FLAGS, RELEASE_FLAGS, Config
from .document import Document
from .editor import SOURCE_SUFFIXES, CodeEditor, monospace_font
from .fsutil import (
    BinaryFileError,
    FileTooLargeError,
    file_stamp,
    read_source,
    read_text,
    read_viewable_text,
    stamp_time,
    write_text_atomic,
)
from .highlighter import CppHighlighter
from .icon import build_icon
from .libraries import (
    AddLibraryDialog,
    Library,
    LibraryManagerDialog,
    LibraryPalette,
    LibraryViewer,
    include_line,
    include_root,
    insert_include,
    library_list,
    library_to_dict,
    load_headers,
    sync_with_progress,
)
from .linter import LintRequest, LintResult, LintWorker
from .paths import AppPaths
from .problems import (
    VERDICT_AC,
    VERDICT_CE,
    VERDICT_ERROR,
    CaseOutcome,
    Problem,
    ProblemFetchWorker,
    SampleRunWorker,
    canonical_problem_url,
    load_problem,
    output_diff,
    save_problem,
)
from .receiver import ProblemReceiver
from .runner import (
    STATUS_CANCELLED,
    STATUS_CE,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_OLE,
    STATUS_RE,
    STATUS_TLE,
    PchWorker,
    RunRequest,
    RunResult,
    RunWorker,
    pch_paths,
    pch_ready,
    source_bytes_uses_bits_header,
    source_supports_pch,
    source_uses_heavy_headers,
)
from .settings_dialog import SettingsDialog
from .sidebar import FolderSidebar
from .snippets import (
    Snippet,
    SnippetPalette,
    ensure_snippets_file,
    insert_snippet,
    load_snippets,
)
from .templates import (
    DEFAULT_TEMPLATE,
    ensure_template_file,
    load_template,
    render_template,
    save_template,
)
from .theme import (
    DEFAULT_THEME,
    THEME_LABELS,
    apply_theme,
    badge_style,
    status_color,
)

log = logging.getLogger(__name__)

SOURCE_FILTER = "C++ ソース (*.cpp *.cc *.cxx *.c *.hpp *.hh *.h);;テキスト (*.txt *.md *.py *.sh *.bat);;すべてのファイル (*)"
COMPILABLE_SUFFIXES = {".cpp", ".cc", ".cxx", ".c++", ".c"}
CPP_SUFFIXES = COMPILABLE_SUFFIXES | {".hpp", ".hh", ".hxx", ".h", ".inl"}
DRAFT_ACTIVE = "__draft__"

SHORTCUT_HELP = """\
Ctrl+Enter               保存 → コンパイル → 実行
Esc                      実行中のプロセスを停止
Ctrl+S                   上書き保存（未指定なら名前を付けて保存）
Ctrl+Shift+S             名前を付けて保存
Ctrl+O                   ファイルを開く
Ctrl+Shift+O             フォルダを開く
Ctrl+N                   新規ファイル
Ctrl+W                   現在のタブを閉じる
Ctrl+B                   サイドバーの表示切替
Ctrl+Tab / Ctrl+Shift+Tab  次のタブ / 前のタブ
Ctrl+/                   選択行のコメントアウト切替
Ctrl+Alt+I               スニペットを挿入（検索パレット）
Ctrl+Alt+L               ライブラリから include 挿入
Ctrl+Z / Ctrl+Y          元に戻す / やり直す
Shift+ホイール           エディターを横スクロール
Ctrl+ホイール            エディターの文字サイズ変更
"""


class MainWindow(QMainWindow):
    def __init__(self, paths: AppPaths, config: Config, parent=None) -> None:
        super().__init__(parent)
        self.paths = paths
        self.config = config

        self._documents: dict[CodeEditor, Document] = {}
        self._active_doc: Document | None = None
        self._last_run_doc: Document | None = None
        self._folder: Path | None = None
        self._last_dir = Path.home()
        self._theme_name = config.theme
        self._running = False
        self._ui_ready = False
        self._worker: RunWorker | None = None
        self._last_text_focus: QPlainTextEdit | None = None
        self._sidebar_width = 235
        self._status_kind = "muted"
        self._snippets: list[Snippet] = []
        self._snippet_map: dict[str, Snippet] = {}
        self._load_snippets()
        self._libraries: list[Library] = []
        self._library_viewer: LibraryViewer | None = None
        self._problem: Problem | None = None
        self._problem_dir: Path | None = None
        self._import_worker: ProblemFetchWorker | None = None
        self._sample_worker: SampleRunWorker | None = None
        self._sample_running = False
        self._sample_outcomes: dict[int, CaseOutcome] = {}
        self._pending_problem: tuple[str, str | None] | None = None
        self._receiver = ProblemReceiver(config.receiver_port, self)
        self._receiver.problem_received.connect(self._on_problem_received)
        self._receiver.problem_html_received.connect(self._on_problem_html_received)
        self._detected_problem_url: str | None = None
        self._last_browser_key: tuple[str, str] | None = None
        self._browser_retry_count = 0
        self._browser_timer = QTimer(self)
        self._browser_timer.setInterval(1200)
        self._browser_timer.timeout.connect(self._poll_browser)

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.timeout.connect(self._on_autosave_timeout)

        self._stdin_timer = QTimer(self)
        self._stdin_timer.setSingleShot(True)
        self._stdin_timer.timeout.connect(self._save_stdin)

        self._lint_timer = QTimer(self)
        self._lint_timer.setSingleShot(True)
        self._lint_timer.timeout.connect(self._request_lint)
        self._lint_worker: LintWorker | None = None
        self._lint_pending = False
        self._lint_target: Document | None = None
        self._lint_jump_index = 0

        self._pch_timer = QTimer(self)
        self._pch_timer.setSingleShot(True)
        self._pch_timer.timeout.connect(self._start_pch_warmup)
        self._pch_worker: PchWorker | None = None
        self._pch_failed_key: str | None = None
        self._pch_current_key: str | None = None
        self._stdin_saved_text = ""

        self._build_ui()
        self._apply_config(initial=True)
        self._restore_geometry()
        self._restore_session()
        self._ui_ready = True
        self._refresh_active_ui()
        self._schedule_lint(self._active_doc, 400)

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(build_icon())
        self.setAcceptDrops(True)
        self.setMinimumSize(900, 600)

        self._build_central_widget()
        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_statusbar()

        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._on_focus_changed)

    def _build_central_widget(self) -> None:
        self.sidebar = FolderSidebar(self)
        self.sidebar.file_clicked.connect(self._on_tree_file)
        self.sidebar.open_folder_requested.connect(self._open_folder_dialog)

        self.welcome = self._build_welcome_page()

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("documentTabs")
        self.tabs.setTabsClosable(False)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self._on_tab_close_requested)
        self.tabs.currentChanged.connect(self._on_current_tab_changed)
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabBar().setUsesScrollButtons(True)
        self.tabs.tabBar().setExpanding(False)

        self.editor_stack = QStackedWidget(self)
        self.editor_stack.addWidget(self.welcome)
        self.editor_stack.addWidget(self.tabs)

        self._build_side_panel()
        right_panel = self._side_panel

        self.editor_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.editor_splitter.setChildrenCollapsible(False)
        self.editor_splitter.addWidget(self.editor_stack)
        self.editor_splitter.addWidget(right_panel)
        self.editor_splitter.setStretchFactor(0, 3)
        self.editor_splitter.setStretchFactor(1, 2)
        self.editor_splitter.setSizes([760, 440])

        self.root_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.root_splitter.addWidget(self.sidebar)
        self.root_splitter.addWidget(self.editor_splitter)
        self.root_splitter.setStretchFactor(0, 0)
        self.root_splitter.setStretchFactor(1, 1)
        self.root_splitter.setCollapsible(0, True)
        self.root_splitter.setCollapsible(1, False)
        self.root_splitter.setSizes([self._sidebar_width, 1040])
        self.setCentralWidget(self.root_splitter)

    def _build_welcome_page(self) -> QWidget:
        page = QWidget(self)
        page.setObjectName("welcome")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.addStretch(1)

        title = QLabel(APP_NAME, page)
        title.setObjectName("welcomeTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        hint = QLabel("フォルダを開いて、ファイルを選んでください", page)
        hint.setObjectName("welcomeHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        folder_button = QPushButton("📂 フォルダを開く", page)
        folder_button.setObjectName("welcomePrimary")
        folder_button.clicked.connect(self._open_folder_dialog)
        file_button = QPushButton("ファイルを開く", page)
        file_button.clicked.connect(self._open_dialog)
        new_button = QPushButton("新規ファイル", page)
        new_button.clicked.connect(self.new_file)
        buttons.addWidget(folder_button)
        buttons.addWidget(file_button)
        buttons.addWidget(new_button)
        buttons.addStretch(1)
        layout.addSpacing(18)
        layout.addLayout(buttons)

        keys = QLabel(
            "Ctrl+Shift+O フォルダ / Ctrl+O ファイル / Ctrl+N 新規 / Ctrl+Enter 実行",
            page,
        )
        keys.setObjectName("welcomeKeys")
        keys.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addSpacing(14)
        layout.addWidget(keys)
        layout.addStretch(2)
        return page

    def _build_side_panel(self) -> None:
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        self._side_panel = panel

        # sample cases --------------------------------------------------
        sample_group = QGroupBox("サンプルケース", panel)
        sample_layout = QVBoxLayout(sample_group)
        sample_layout.setContentsMargins(14, 10, 14, 10)
        sample_layout.setSpacing(6)
        self._sample_group = sample_group

        sample_header = QHBoxLayout()
        sample_header.setContentsMargins(0, 0, 0, 0)
        self._problem_label = QLabel("", sample_group)
        self._problem_label.setObjectName("caption")
        self._problem_label.setWordWrap(True)
        sample_header.addWidget(self._problem_label, 1)
        self._sample_run_button = QPushButton("すべて実行", sample_group)
        self._sample_run_button.setObjectName("ghostButton")
        self._sample_run_button.clicked.connect(self._start_sample_run)
        sample_header.addWidget(self._sample_run_button)
        self._sample_stop_button = QPushButton("停止", sample_group)
        self._sample_stop_button.setObjectName("ghostButton")
        self._sample_stop_button.clicked.connect(self._stop_sample_run)
        self._sample_stop_button.hide()
        sample_header.addWidget(self._sample_stop_button)
        sample_layout.addLayout(sample_header)

        self._sample_table = QTableWidget(0, 3, sample_group)
        self._sample_table.setHorizontalHeaderLabels(["#", "結果", "時間"])
        self._sample_table.verticalHeader().setVisible(False)
        self._sample_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self._sample_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self._sample_table.horizontalHeader().setStretchLastSection(True)
        self._sample_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self._sample_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._sample_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self._sample_table.setMinimumHeight(80)
        self._sample_table.setMaximumHeight(150)
        self._sample_table.itemSelectionChanged.connect(
            self._on_sample_selection_changed
        )
        sample_layout.addWidget(self._sample_table)

        self._sample_detail = QPlainTextEdit(sample_group)
        self._sample_detail.setReadOnly(True)
        self._sample_detail.setPlaceholderText(
            "ケースを選ぶと入力・期待出力・実際の出力・差分を表示します"
        )
        self._sample_detail.setMinimumHeight(90)
        self._sample_detail.setMaximumHeight(140)
        sample_layout.addWidget(self._sample_detail)
        sample_group.hide()
        layout.addWidget(sample_group, 0)

        # stdin ---------------------------------------------------------
        stdin_group = QGroupBox("標準入力 (stdin)", panel)
        stdin_layout = QVBoxLayout(stdin_group)
        stdin_layout.setContentsMargins(14, 12, 14, 12)
        stdin_layout.setSpacing(8)

        stdin_header = QHBoxLayout()
        stdin_header.setContentsMargins(0, 0, 0, 0)
        stdin_hint = QLabel("テストケースの入力", stdin_group)
        stdin_hint.setObjectName("caption")
        stdin_header.addWidget(stdin_hint)
        stdin_header.addStretch(1)
        paste_button = QPushButton("貼り付け", stdin_group)
        paste_button.setObjectName("ghostButton")
        paste_button.clicked.connect(self._paste_stdin)
        clear_button = QPushButton("消去", stdin_group)
        clear_button.setObjectName("ghostButton")
        clear_button.clicked.connect(self._clear_stdin)
        stdin_header.addWidget(paste_button)
        stdin_header.addWidget(clear_button)
        stdin_layout.addLayout(stdin_header)

        self.stdin_edit = QPlainTextEdit(stdin_group)
        self.stdin_edit.setObjectName("stdinEditor")
        self.stdin_edit.setPlaceholderText("ここにテストケースの入力データを貼り付けます")
        self.stdin_edit.setMinimumHeight(110)
        self.stdin_edit.textChanged.connect(self._on_stdin_changed)
        stdin_layout.addWidget(self.stdin_edit)
        layout.addWidget(stdin_group, 1)

        # status card ---------------------------------------------------
        card = QFrame(panel)
        card.setObjectName("resultCard")
        card_layout = QGridLayout(card)
        card_layout.setContentsMargins(14, 10, 14, 10)
        card_layout.setHorizontalSpacing(14)
        card_layout.setVerticalSpacing(2)

        status_caption = QLabel("ステータス", card)
        status_caption.setObjectName("caption")
        self._status_value = QLabel("待機中", card)
        self._status_value.setObjectName("value")
        self._status_value.setWordWrap(True)

        time_caption = QLabel("実行時間", card)
        time_caption.setObjectName("caption")
        self._time_value = QLabel("—", card)
        self._time_value.setObjectName("value")

        card_layout.addWidget(status_caption, 0, 0)
        card_layout.addWidget(self._status_value, 0, 1)
        card_layout.addWidget(time_caption, 1, 0)
        card_layout.addWidget(self._time_value, 1, 1)
        card_layout.setColumnStretch(1, 1)
        layout.addWidget(card)

        # stdout --------------------------------------------------------
        output_group = QGroupBox("標準出力 / コンパイルエラー", panel)
        output_layout = QVBoxLayout(output_group)
        output_layout.setContentsMargins(14, 12, 14, 12)
        output_layout.setSpacing(8)

        output_header = QHBoxLayout()
        output_header.setContentsMargins(0, 0, 0, 0)
        output_hint = QLabel("読み取り専用", output_group)
        output_hint.setObjectName("caption")
        output_header.addWidget(output_hint)
        output_header.addStretch(1)
        copy_button = QPushButton("コピー", output_group)
        copy_button.setObjectName("ghostButton")
        copy_button.clicked.connect(self._copy_output)
        output_header.addWidget(copy_button)
        output_layout.addLayout(output_header)

        self.output_edit = QPlainTextEdit(output_group)
        self.output_edit.setObjectName("outputEditor")
        self.output_edit.setReadOnly(True)
        self.output_edit.setPlaceholderText("実行するとここに結果が表示されます")
        self.output_edit.setMinimumHeight(140)
        output_layout.addWidget(self.output_edit)
        layout.addWidget(output_group, 2)

    def _build_actions(self) -> None:
        style = self.style()

        def action(
            text: str,
            slot,
            *,
            shortcuts: list[str] | None = None,
            icon: QStyle.StandardPixmap | None = None,
            checkable: bool = False,
        ) -> QAction:
            item = QAction(text, self)
            if shortcuts:
                item.setShortcuts([QKeySequence(s) for s in shortcuts])
            if icon is not None:
                item.setIcon(style.standardIcon(icon))
            item.setCheckable(checkable)
            item.triggered.connect(slot)
            self.addAction(item)
            return item

        self._new_action = action(
            "新規ファイル(&N)", self.new_file, shortcuts=["Ctrl+N"],
            icon=QStyle.StandardPixmap.SP_FileIcon,
        )
        self._open_action = action(
            "開く(&O)...", self._open_dialog, shortcuts=["Ctrl+O"],
            icon=QStyle.StandardPixmap.SP_DialogOpenButton,
        )
        self._folder_action = action(
            "フォルダを開く(&F)...", self._open_folder_dialog,
            shortcuts=["Ctrl+Shift+O"],
            icon=QStyle.StandardPixmap.SP_DirOpenIcon,
        )
        self._save_action = action(
            "保存(&S)", self._manual_save, shortcuts=["Ctrl+S"],
            icon=QStyle.StandardPixmap.SP_DialogSaveButton,
        )
        self._save_as_action = action(
            "名前を付けて保存(&A)...", self.save_as, shortcuts=["Ctrl+Shift+S"],
        )
        self._close_tab_action = action(
            "タブを閉じる(&W)", self._close_current_tab, shortcuts=["Ctrl+W"],
            icon=QStyle.StandardPixmap.SP_DialogCloseButton,
        )
        self._quit_action = action(
            "終了(&X)", self.close, shortcuts=["Ctrl+Q"],
        )

        self._open_action.setIconText("開く")
        self._folder_action.setIconText("フォルダ")
        self._save_action.setIconText("保存")

        self._run_action = action(
            "コンパイル＆実行(&R)",
            self._start_run,
            shortcuts=["Ctrl+Return", "Ctrl+Enter"],
            icon=QStyle.StandardPixmap.SP_MediaPlay,
        )
        self._stop_action = action(
            "停止(&S)", self._stop_run, shortcuts=["Esc"],
            icon=QStyle.StandardPixmap.SP_MediaStop,
        )
        self._stop_action.setEnabled(False)

        self._problem_import_action = action(
            "問題を URL からインポート(&I)...",
            self._open_problem_import_dialog,
            shortcuts=["Ctrl+Alt+P"],
        )

        self._comment_action = action(
            "コメントアウト切替(&/)", self._toggle_comment, shortcuts=["Ctrl+/"],
        )
        self._snippet_action = action(
            "スニペットを挿入...",
            self._open_snippet_palette,
            shortcuts=["Ctrl+Alt+I"],
        )
        self._snippet_file_action = action(
            "スニペット設定を開く (snippets.json)", self._open_snippet_file
        )
        self._template_save_action = action(
            "現在の内容を新規ファイルのテンプレートとして保存",
            self._save_current_as_template,
        )
        self._template_open_action = action(
            "テンプレートファイルを開く (template.cpp)",
            self._open_template_file,
        )
        self._template_reset_action = action(
            "テンプレートを既定に戻す", self._reset_template
        )

        self._library_add_action = action(
            "ライブラリを追加...", self._add_library
        )
        self._library_manage_action = action(
            "ライブラリを管理...", self._manage_libraries
        )
        self._library_update_action = action(
            "ライブラリを更新", self._update_libraries
        )
        self._library_view_action = action(
            "ライブラリを閲覧...", self._open_library_viewer
        )
        self._library_palette_action = action(
            "ライブラリから挿入...",
            self._open_library_palette,
            shortcuts=["Ctrl+Alt+L"],
        )

        self._undo_action = action("元に戻す(&U)", self._do_undo, shortcuts=["Ctrl+Z"])
        self._redo_action = action("やり直す(&R)", self._do_redo, shortcuts=["Ctrl+Y"])
        self._cut_action = action("切り取り(&T)", self._do_cut, shortcuts=["Ctrl+X"])
        self._copy_action = action("コピー(&C)", self._do_copy, shortcuts=["Ctrl+C"])
        self._paste_action = action("貼り付け(&P)", self._do_paste, shortcuts=["Ctrl+V"])
        self._select_all_action = action(
            "すべて選択(&A)", self._do_select_all, shortcuts=["Ctrl+A"]
        )

        self._sidebar_action = QAction("サイドバー(&B)", self)
        self._sidebar_action.setCheckable(True)
        self._sidebar_action.setChecked(True)
        self._sidebar_action.setShortcut(QKeySequence("Ctrl+B"))
        self._sidebar_action.toggled.connect(self._toggle_sidebar)
        self.addAction(self._sidebar_action)

        self._next_tab_action = action(
            "次のタブ", self._next_tab, shortcuts=["Ctrl+Tab"]
        )
        self._prev_tab_action = action(
            "前のタブ", self._prev_tab, shortcuts=["Ctrl+Shift+Tab"]
        )

        self._dark_action = QAction(THEME_LABELS["dark"], self)
        self._dark_action.setCheckable(True)
        self._dark_action.triggered.connect(lambda: self._set_theme("dark"))
        self._light_action = QAction(THEME_LABELS["light"], self)
        self._light_action.setCheckable(True)
        self._light_action.triggered.connect(lambda: self._set_theme("light"))
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        theme_group.addAction(self._dark_action)
        theme_group.addAction(self._light_action)
        self._theme_group = theme_group

        self._release_action = QAction("リリースビルド (-O2)", self)
        self._release_action.setCheckable(True)
        self._release_action.triggered.connect(lambda: self._set_profile(False))

        self._fast_action = QAction("高速ビルド (-O1・デバッグ情報なし)", self)
        self._fast_action.setCheckable(True)
        self._fast_action.triggered.connect(lambda: self._set_profile_kind("fast"))

        self._debug_action = QAction("デバッグビルド (ASan/UBSan)", self)
        self._debug_action.setCheckable(True)
        self._debug_action.triggered.connect(lambda: self._set_profile(True))

        profile_group = QActionGroup(self)
        profile_group.setExclusive(True)
        profile_group.addAction(self._release_action)
        profile_group.addAction(self._fast_action)
        profile_group.addAction(self._debug_action)
        self._profile_group = profile_group

    def _build_menus(self) -> None:
        menubar = self.menuBar()

        file_menu = menubar.addMenu("ファイル(&F)")
        file_menu.addAction(self._new_action)
        file_menu.addAction(self._open_action)
        file_menu.addAction(self._folder_action)
        file_menu.addSeparator()
        file_menu.addAction(self._save_action)
        file_menu.addAction(self._save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self._close_tab_action)
        file_menu.addSeparator()
        file_menu.addAction(self._quit_action)

        edit_menu = menubar.addMenu("編集(&E)")
        edit_menu.addAction(self._undo_action)
        edit_menu.addAction(self._redo_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self._cut_action)
        edit_menu.addAction(self._copy_action)
        edit_menu.addAction(self._paste_action)
        edit_menu.addAction(self._select_all_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self._comment_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self._snippet_action)
        edit_menu.addAction(self._snippet_file_action)
        template_menu = edit_menu.addMenu("テンプレート")
        template_menu.addAction(self._template_save_action)
        template_menu.addAction(self._template_open_action)
        template_menu.addAction(self._template_reset_action)

        view_menu = menubar.addMenu("表示(&V)")
        view_menu.addAction(self._sidebar_action)
        theme_menu = view_menu.addMenu("テーマ")
        theme_menu.addAction(self._dark_action)
        theme_menu.addAction(self._light_action)
        view_menu.addSeparator()
        view_menu.addAction(self._next_tab_action)
        view_menu.addAction(self._prev_tab_action)

        problem_menu = menubar.addMenu("問題(&P)")
        problem_menu.addAction(self._problem_import_action)

        self._library_menu = menubar.addMenu("ライブラリ(&L)")
        self._library_menu.addAction(self._library_add_action)
        self._library_menu.addAction(self._library_manage_action)
        self._library_menu.addAction(self._library_update_action)
        self._library_menu.addSeparator()
        self._library_menu.addAction(self._library_view_action)
        self._library_menu.addAction(self._library_palette_action)

        build_menu = menubar.addMenu("ビルド設定(&B)")
        build_menu.addAction(self._run_action)
        build_menu.addAction(self._stop_action)
        build_menu.addSeparator()
        build_menu.addAction(self._release_action)
        build_menu.addAction(self._fast_action)
        build_menu.addAction(self._debug_action)
        build_menu.addSeparator()
        build_menu.addAction(
            self._plain_action("実行タイムアウト設定(&T)...", self._edit_timeout)
        )
        build_menu.addAction(
            self._plain_action("設定(&P)...", self._open_settings)
        )

        help_menu = menubar.addMenu("ヘルプ(&H)")
        help_menu.addAction(
            self._plain_action("ショートカット一覧(&K)", self._show_shortcuts)
        )
        help_menu.addAction(
            self._plain_action("バージョン情報(&A)", self._show_about)
        )

    def _plain_action(self, text: str, slot) -> QAction:
        item = QAction(text, self)
        item.triggered.connect(slot)
        return item

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("メインツールバー", self)
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setIconSize(QSize(18, 18))
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
        self._toolbar = toolbar

        toolbar.addAction(self._open_action)
        toolbar.addAction(self._folder_action)
        toolbar.addAction(self._save_action)
        toolbar.addSeparator()

        self._file_label = QLabel("対象: (なし)", self)
        self._file_label.setObjectName("fileLabel")
        self._file_label.setMaximumWidth(340)
        toolbar.addWidget(self._file_label)

        self._save_badge = QLabel("—", self)
        self._save_badge.setObjectName("saveBadge")
        self._save_badge.setToolTip("保存状態")
        toolbar.addWidget(self._save_badge)

        self._reload_button = QPushButton("再読み込み", self)
        self._reload_button.setObjectName("badgeAction")
        self._reload_button.setToolTip("外部で変更されたファイルを読み直す")
        self._reload_button.clicked.connect(self._on_reload_clicked)
        self._reload_button.hide()
        toolbar.addWidget(self._reload_button)

        self._overwrite_button = QPushButton("上書き", self)
        self._overwrite_button.setObjectName("badgeAction")
        self._overwrite_button.setToolTip("エディターの内容で外部変更を上書きする")
        self._overwrite_button.clicked.connect(self._on_overwrite_clicked)
        self._overwrite_button.hide()
        toolbar.addWidget(self._overwrite_button)

        spacer = QWidget(self)
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)

        self._run_button = QPushButton("▶ コンパイル＆実行 (Ctrl+Enter)", self)
        self._run_button.setObjectName("runButton")
        self._run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._run_button.clicked.connect(self._on_run_button_clicked)
        toolbar.addWidget(self._run_button)

    def _build_statusbar(self) -> None:
        bar = self.statusBar()
        self._compiler_label = QLabel("g++", self)
        self._compiler_label.setToolTip("使用中のコンパイラとフラグ")
        bar.addWidget(self._compiler_label, 1)

        self._lint_status = QPushButton("", self)
        self._lint_status.setObjectName("lintStatus")
        self._lint_status.setFlat(True)
        self._lint_status.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._lint_status.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lint_status.setToolTip("クリックで次の構文エラーへ移動")
        self._lint_status.clicked.connect(self._jump_to_diagnostic)
        self._lint_status.hide()
        bar.addPermanentWidget(self._lint_status)

        self._encoding_label = QLabel("UTF-8", self)
        bar.addPermanentWidget(self._encoding_label)
        bar.addPermanentWidget(self._separator_label())
        self._eol_label = QLabel("LF", self)
        bar.addPermanentWidget(self._eol_label)

    def _separator_label(self) -> QLabel:
        label = QLabel("|", self)
        label.setObjectName("statusSeparator")
        return label

    # ------------------------------------------------------------------
    # configuration & session
    # ------------------------------------------------------------------
    def _apply_config(self, initial: bool = False) -> None:
        for doc in self._documents.values():
            doc.editor.set_editor_font(
                self.config.font_family,
                self.config.font_size,
                self.config.tab_width,
                ligatures=self.config.ligatures,
            )
            doc.editor.set_indent_with_tabs(self.config.indent_with_tabs)
        panel_font = monospace_font(
            self.config.font_family,
            max(8, self.config.font_size - 3),
            ligatures=False,
        )
        for widget in (self.stdin_edit, self.output_edit):
            widget.setFont(panel_font)

        self._autosave_timer.setInterval(self.config.debounce_ms)
        self._stdin_timer.setInterval(max(300, self.config.debounce_ms))
        self._reload_libraries()
        self._update_library_menu()
        self._update_compiler_label()
        self._update_profile_checks()
        self._update_theme_checks()
        if self._library_viewer is not None:
            if self.config.libraries_enabled:
                self._library_viewer.apply_theme(self._theme_name)
                self._library_viewer.apply_font(
                    self.config.font_family,
                    max(8, self.config.font_size - 2),
                    self.config.tab_width,
                    self.config.ligatures,
                )
                self._refresh_library_viewer()
            else:
                self._library_viewer.hide()

        if not self.config.live_lint:
            self._lint_timer.stop()
            self._lint_pending = False
            if self._lint_worker is not None and self._lint_worker.isRunning():
                self._lint_worker.request_cancel()
            for doc in self._documents.values():
                doc.diagnostics = []
                doc.lint_revision = -1
                if doc.highlighter is not None:
                    doc.highlighter.clear_diagnostics()
                doc.editor.reset_diagnostic_tooltip()
            self._update_lint_status()
        elif self._ui_ready:
            self._schedule_lint(self._active_doc, 100)

        if not self.config.use_pch:
            self._pch_timer.stop()
            if self._pch_worker is not None and self._pch_worker.isRunning():
                self._pch_worker.request_cancel()
        elif self._ui_ready:
            self._schedule_pch_warmup(self._active_doc, 1500)

        self._sync_receiver()
        self._sync_browser_detection()

        if initial:
            self._set_status("待機中", "muted")
            self._time_value.setText("—")
            self._time_value.setStyleSheet("")
            self._refresh_active_ui()

    def _update_compiler_label(self) -> None:
        command = self.config.compiler_command
        flags = " ".join(self.config.compiler_flags)
        self._compiler_label.setText(f"{command} ({flags})")
        library_dirs = []
        if self.config.libraries_enabled:
            for library in self._libraries:
                root = include_root(self.paths, library)
                if root is not None:
                    library_dirs.append(str(root))
        tooltip = (
            f"コンパイラ: {command}\nフラグ: {flags}\n"
            f"タイムアウト: {self.config.timeout_ms} ms"
        )
        if library_dirs:
            tooltip += "\nライブラリ: " + "\n  ".join(library_dirs)
        self._compiler_label.setToolTip(tooltip)

    def _update_profile_checks(self) -> None:
        debug = self.config.is_debug_profile
        fast = self.config.is_fast_profile
        self._debug_action.setChecked(debug)
        self._fast_action.setChecked(fast)
        self._release_action.setChecked(not debug and not fast)

    def _update_theme_checks(self) -> None:
        self._dark_action.setChecked(self._theme_name == "dark")
        self._light_action.setChecked(self._theme_name == "light")

    def _restore_geometry(self) -> None:
        width = self.config.window_width
        height = self.config.window_height
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = min(width, available.width() - 40)
            height = min(height, available.height() - 40)
        self.resize(max(900, width), max(600, height))

    def _restore_session(self) -> None:
        if self.config.restore_last_session:
            folder = self.config.last_folder.strip()
            if folder:
                candidate = Path(folder).expanduser()
                if candidate.is_dir():
                    self._set_folder(candidate, persist=False)

            raw_files = self.config.open_files
            if not raw_files and self.config.last_opened_file.strip():
                raw_files = [self.config.last_opened_file]
            for raw in raw_files[:32]:
                path = Path(raw).expanduser()
                if path.is_file():
                    self.open_file(path, activate=False, quiet=True, persist=False)

            draft = self.paths.draft_file
            want_draft = self.config.draft_open or not raw_files
            if want_draft and draft.is_file():
                try:
                    text = read_source(draft)
                except OSError as exc:
                    log.warning("could not restore draft: %s", exc)
                else:
                    if text.strip():
                        stamp = file_stamp(draft)
                        self._create_document(
                            None,
                            text,
                            stamp=stamp,
                            badge_text=f"✓ ドラフト保存済み ({stamp_time(stamp)})",
                            badge_kind="saved",
                            activate=False,
                        )

            if self.paths.stdin_file.is_file():
                text = read_text(self.paths.stdin_file)
                if text:
                    self.stdin_edit.blockSignals(True)
                    self.stdin_edit.setPlainText(text)
                    self.stdin_edit.blockSignals(False)
                    self._stdin_saved_text = text

            if self.tabs.count():
                target = None
                active_value = self.config.active_file
                if active_value == DRAFT_ACTIVE:
                    target = next(
                        (doc for doc in self._documents.values() if doc.path is None),
                        None,
                    )
                elif active_value:
                    target = self._find_document(Path(active_value))
                if target is None:
                    target = self._document_at(0)
                if target is not None:
                    self.tabs.setCurrentWidget(target.editor)
                    self._active_doc = target

        self._refresh_active_ui()

    def _save_session(self) -> None:
        size = self.normalGeometry().size() if self.isMaximized() else self.size()
        self.config.set_window_size(size.width(), size.height())
        self._persist_session_state()

    def _persist_session_state(self) -> None:
        if not self._ui_ready:
            return
        docs = list(self._documents.values())
        open_files = [str(doc.path) for doc in docs if doc.path is not None]
        active = self._active_doc
        if active is None:
            active_value = ""
        elif active.path is None:
            active_value = DRAFT_ACTIVE
        else:
            active_value = str(active.path)
        self.config.set_session_state(
            open_files=open_files,
            active_file=active_value,
            draft_open=any(doc.path is None for doc in docs),
            last_folder=str(self._folder) if self._folder is not None else "",
        )
        self.config.save()

    # ------------------------------------------------------------------
    # documents and tabs
    # ------------------------------------------------------------------
    @property
    def documents(self) -> list[Document]:
        return list(self._documents.values())

    @property
    def active_doc(self) -> Document | None:
        return self._active_doc

    @property
    def editor(self) -> CodeEditor | None:
        """The editor of the active tab (compatibility helper)."""
        return self._active_doc.editor if self._active_doc is not None else None

    def _document_at(self, index: int) -> Document | None:
        if index < 0:
            return None
        widget = self.tabs.widget(index)
        if widget is None:
            return None
        return self._documents.get(widget)

    def _find_document(self, path: Path) -> Document | None:
        path = Path(path).expanduser().resolve()
        for doc in self._documents.values():
            if doc.path is not None and doc.path == path:
                return doc
        return None

    def _create_document(
        self,
        path: Path | None,
        text: str,
        *,
        stamp=None,
        badge_text: str = "",
        badge_kind: str = "muted",
        activate: bool = True,
    ) -> Document:
        editor = CodeEditor(self)
        editor.set_editor_font(
            self.config.font_family,
            self.config.font_size,
            self.config.tab_width,
            ligatures=self.config.ligatures,
        )
        editor.set_indent_with_tabs(self.config.indent_with_tabs)
        editor.set_theme(self._theme_name)
        editor.set_snippet_expander(self._expand_snippet_prefix)
        editor.file_dropped.connect(self._on_editor_file_dropped)
        editor.setPlainText(text)
        editor.document().setModified(False)

        cpp_like = self._is_cpp_like(path)
        highlighter = (
            CppHighlighter(editor.document(), self._theme_name)
            if cpp_like
            else None
        )
        if highlighter is not None:
            editor.set_diagnostic_lookup(highlighter.diagnostic_at)
        doc = Document(
            editor=editor,
            highlighter=highlighter,
            path=path,
            stamp=stamp,
            badge_text=badge_text,
            badge_kind=badge_kind,
        )
        self._documents[editor] = doc

        editor.textChanged.connect(lambda d=doc: self._on_doc_text_changed(d))
        editor.document().modificationChanged.connect(
            lambda modified, d=doc: self._on_doc_modified(d, modified)
        )

        index = self.tabs.addTab(editor, self._tab_label(doc))
        self.tabs.setTabToolTip(index, self._tooltip_for(doc))
        self._install_tab_close_button(doc, index)
        if activate:
            self.tabs.setCurrentWidget(editor)
            if self._active_doc is not doc:
                self._active_doc = doc

        self._show_editor_page()
        self._refresh_tab_label(doc)
        self._update_run_availability()
        if activate:
            self._refresh_active_ui()
        return doc

    def _tab_label(self, doc: Document) -> str:
        if doc.conflict:
            return f"⚠ {doc.name}"
        if doc.is_modified:
            return f"● {doc.name}"
        return doc.name

    def _install_tab_close_button(self, doc: Document, index: int) -> None:
        button = QToolButton(self.tabs)
        button.setObjectName("tabClose")
        button.setText("×")
        button.setToolTip("タブを閉じる (Ctrl+W)")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFixedSize(18, 18)
        button.clicked.connect(lambda _checked=False, d=doc: self.close_document(d))
        self.tabs.tabBar().setTabButton(
            index, QTabBar.ButtonPosition.RightSide, button
        )

    def _tooltip_for(self, doc: Document) -> str:
        if doc.path is not None:
            return str(doc.path)
        return f"未保存のドラフト\n{self.paths.draft_file}"

    def _refresh_tab_label(self, doc: Document) -> None:
        index = self.tabs.indexOf(doc.editor)
        if index < 0:
            return
        self.tabs.setTabText(index, self._tab_label(doc))
        self.tabs.setTabToolTip(index, self._tooltip_for(doc))

    def _show_editor_page(self) -> None:
        self.editor_stack.setCurrentIndex(1 if self.tabs.count() else 0)

    def _on_current_tab_changed(self, index: int) -> None:
        doc = self._document_at(index)
        previous = self._active_doc
        if doc is previous:
            self._refresh_active_ui()
            return
        self._active_doc = doc
        self._lint_jump_index = 0
        if (
            previous is not None
            and previous is not doc
            and previous.is_modified
            and self.config.autosave_enabled
        ):
            self.save_document(previous, reason="switch")
        self._refresh_active_ui()
        self._persist_session_state()
        if (
            self.config.live_lint
            and doc is not None
            and self._is_cpp_like(doc.path)
            and doc.editor.document().revision() != doc.lint_revision
        ):
            self._schedule_lint(doc, 250)
        if doc is not None:
            self._schedule_pch_warmup(doc)

    def _refresh_active_ui(self) -> None:
        self._show_editor_page()
        doc = self._active_doc
        self._update_run_availability()

        if doc is None:
            self.setWindowTitle(APP_NAME)
            self._file_label.setText("対象: (なし)")
            self._file_label.setToolTip("")
            self._set_badge("—", "muted")
            self._hide_conflict_buttons()
            self._update_lint_status()
            return

        self._update_title()
        self._update_file_label()
        if doc.path is not None:
            self.sidebar.reveal(doc.path)

        if doc.conflict:
            self._set_badge("⚠ 自動保存一時停止（外部変更あり）", "warning")
            self._show_conflict_buttons()
        else:
            self._hide_conflict_buttons()
            if doc.is_modified:
                if self.config.autosave_enabled:
                    self._set_badge("● 編集中...", "editing")
                else:
                    self._set_badge("● 未保存（自動保存オフ）", "editing")
            else:
                self._set_badge(
                    doc.badge_text or "✓ 保存済み", doc.badge_kind or "saved"
                )
        self._update_lint_status()

    def _update_title(self) -> None:
        doc = self._active_doc
        if doc is None:
            self.setWindowTitle(APP_NAME)
            return
        modified = " *" if doc.is_modified else ""
        self.setWindowTitle(f"{doc.name}{modified} — {APP_NAME}")

    def _update_file_label(self) -> None:
        doc = self._active_doc
        if doc is None:
            text = "対象: (なし)"
            tooltip = ""
        elif doc.path is None:
            text = "対象: 無題 (ドラフト)"
            tooltip = str(self.paths.draft_file)
        else:
            text = f"対象: {doc.path.name}"
            tooltip = str(doc.path)
        metrics = QFontMetrics(self._file_label.font())
        if metrics.horizontalAdvance(text) > 330:
            text = metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, 330)
        self._file_label.setText(text)
        self._file_label.setToolTip(tooltip)

    def _set_badge(self, text: str, kind: str) -> None:
        background, foreground, border = badge_style(self._theme_name, kind)
        self._save_badge.setText(text)
        self._save_badge.setStyleSheet(
            "QLabel#saveBadge {{"
            f"background: {background}; color: {foreground};"
            f"border: 1px solid {border}; border-radius: 10px;"
            "padding: 3px 10px; font-size: 11px;"
            "}}"
        )

    def _set_status(self, text: str, kind: str = "muted") -> None:
        self._status_kind = kind
        self._status_value.setText(text)
        color = status_color(self._theme_name, kind)
        self._status_value.setStyleSheet(
            f"color: {color}; font-weight: 600; font-size: 11pt;"
        )

    def _show_conflict_buttons(self) -> None:
        self._reload_button.show()
        self._overwrite_button.show()

    def _hide_conflict_buttons(self) -> None:
        self._reload_button.hide()
        self._overwrite_button.hide()

    # ------------------------------------------------------------------
    # autosave / saving
    # ------------------------------------------------------------------
    def _on_focus_changed(self, _old, new) -> None:
        if isinstance(new, QPlainTextEdit):
            self._last_text_focus = new

    def _focused_text_widget(self) -> QPlainTextEdit | None:
        widget = QApplication.focusWidget()
        if isinstance(widget, QPlainTextEdit):
            return widget
        if self._last_text_focus is not None:
            return self._last_text_focus
        return self.editor

    def _on_doc_text_changed(self, doc: Document) -> None:
        self._refresh_tab_label(doc)
        if (
            doc is self._active_doc
            and doc.editor.document().revision() != doc.lint_revision
        ):
            self._schedule_lint(doc)
            self._schedule_pch_warmup(doc)
        # Syntax highlighters call rehighlight() when diagnostics change; that
        # emits textChanged even though the buffer was not edited.
        if not doc.is_modified:
            return
        if doc.conflict:
            return
        if doc is not self._active_doc:
            if self.config.autosave_enabled:
                self._autosave_timer.start(self.config.debounce_ms)
            return
        self._update_title()
        if not self.config.autosave_enabled:
            self._set_badge("● 未保存（自動保存オフ）", "editing")
            return
        self._set_badge("● 編集中...", "editing")
        self._autosave_timer.start(self.config.debounce_ms)

    def _on_doc_modified(self, doc: Document, modified: bool) -> None:
        self._refresh_tab_label(doc)
        if doc is not self._active_doc:
            return
        self._update_title()
        if doc.conflict:
            return
        if modified:
            if self.config.autosave_enabled:
                self._set_badge("● 編集中...", "editing")
            else:
                self._set_badge("● 未保存（自動保存オフ）", "editing")
        else:
            self._set_badge(doc.badge_text or "✓ 保存済み", doc.badge_kind or "saved")

    def _on_stdin_changed(self) -> None:
        self._stdin_timer.start()

    def _on_autosave_timeout(self) -> None:
        if not self.config.autosave_enabled:
            return
        for doc in list(self._documents.values()):
            if doc.is_modified and not doc.conflict:
                self.save_document(doc, reason="debounce")

    def _save_stdin(self, force: bool = False) -> None:
        text = self.stdin_edit.toPlainText()
        if not force and text == self._stdin_saved_text:
            return
        try:
            write_text_atomic(self.paths.stdin_file, text)
        except OSError as exc:
            log.warning("could not persist stdin: %s", exc)
            return
        self._stdin_saved_text = text

    def _doc_external_change(self, doc: Document) -> bool:
        if doc.path is None:
            return False
        return file_stamp(doc.path) != doc.stamp

    def _mark_conflict(self, doc: Document) -> None:
        if doc.conflict:
            return
        doc.conflict = True
        self._autosave_timer.stop()
        self._refresh_tab_label(doc)
        if doc is self._active_doc:
            self._refresh_active_ui()

    def save_document(self, doc: Document, reason: str = "manual", force: bool = False) -> bool:
        """Write one document to disk. Returns False when the write was skipped."""
        if reason in ("debounce", "focus_lost", "switch") and not self.config.autosave_enabled:
            return True
        if reason == "focus_lost" and not self.config.save_on_focus_lost:
            return True

        is_draft = doc.path is None
        target = self.paths.draft_file if is_draft else doc.path
        assert target is not None

        if not is_draft and not force and self._doc_external_change(doc):
            self._mark_conflict(doc)
            return False

        if not force and not doc.is_modified and target.is_file():
            if reason in ("debounce", "focus_lost", "switch", "run"):
                return True

        try:
            write_text_atomic(target, doc.editor.toPlainText())
        except OSError as exc:
            if doc is self._active_doc:
                self._set_badge("⚠ 保存に失敗しました", "error")
                self._show_error("保存できませんでした", f"{target}\n\n{exc}")
            else:
                self.statusBar().showMessage(
                    f"{doc.name}: 保存に失敗しました", 5000
                )
            return False

        if is_draft:
            doc.set_badge(
                f"✓ ドラフト保存済み ({stamp_time(file_stamp(target))})", "saved"
            )
        else:
            doc.stamp = file_stamp(doc.path)
            doc.set_badge(
                f"✓ 自動保存済み ({stamp_time(doc.stamp)})", "saved"
            )
        doc.conflict = False
        doc.editor.document().setModified(False)
        self._refresh_tab_label(doc)
        if doc is self._active_doc:
            self._refresh_active_ui()
        if doc.path is not None and doc.path == self.paths.snippets_file.resolve():
            self._load_snippets()
            self.statusBar().showMessage("スニペットを再読み込みしました", 2500)
        return True

    def save_now(self, reason: str = "manual", force: bool = False) -> bool:
        """Save the active document (compatibility helper for tests/callers)."""
        if self._active_doc is None:
            return False
        return self.save_document(self._active_doc, reason=reason, force=force)

    def save_as(self) -> bool:
        doc = self._active_doc
        if doc is None or self._running:
            return False
        start_dir = doc.path.parent if doc.path is not None else self._last_dir
        suggested = doc.path.name if doc.path is not None else "main.cpp"
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "名前を付けて保存",
            str(start_dir / suggested),
            SOURCE_FILTER,
        )
        if not filename:
            return False
        path = Path(filename).expanduser()
        if not path.suffix:
            path = path.with_suffix(".cpp")
        path = path.resolve()
        try:
            write_text_atomic(path, doc.editor.toPlainText())
        except OSError as exc:
            self._show_error("保存できませんでした", f"{path}\n\n{exc}")
            return False

        was_draft = doc.path is None
        doc.path = path
        doc.stamp = file_stamp(path)
        doc.conflict = False
        if doc.highlighter is None and self._is_cpp_like(path):
            doc.highlighter = CppHighlighter(doc.editor.document(), self._theme_name)
            doc.editor.set_diagnostic_lookup(doc.highlighter.diagnostic_at)
        doc.editor.document().setModified(False)
        doc.set_badge(f"✓ 自動保存済み ({stamp_time(doc.stamp)})", "saved")
        self._last_dir = path.parent
        if was_draft:
            try:
                self.paths.draft_file.unlink()
            except OSError:
                pass
        self._refresh_tab_label(doc)
        self._refresh_active_ui()
        self._update_run_availability()
        self._persist_session_state()
        return True

    def _manual_save(self) -> None:
        doc = self._active_doc
        if doc is None:
            return
        if doc.path is None:
            self.save_as()
            return
        if self._doc_external_change(doc):
            choice = self._ask_conflict_choice(doc)
            if choice == "overwrite":
                self.save_document(doc, reason="manual", force=True)
            elif choice == "reload":
                self.reload_from_disk(doc, confirm=True)
            return
        self.save_document(doc, reason="manual", force=True)

    def _ask_conflict_choice(self, doc: Document) -> str:
        box = QMessageBox(self)
        box.setWindowTitle("外部変更を検知")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("ファイルが外部で変更されています。")
        box.setInformativeText(
            f"{doc.path}\n\nエディターの内容で上書きするか、"
            "外部の変更を再読み込みしてください。"
        )
        overwrite = box.addButton(
            "現在の内容で上書き", QMessageBox.ButtonRole.DestructiveRole
        )
        reload_button = box.addButton(
            "外部の変更を再読み込み", QMessageBox.ButtonRole.AcceptRole
        )
        box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is overwrite:
            return "overwrite"
        if clicked is reload_button:
            return "reload"
        return "cancel"

    def _on_reload_clicked(self) -> None:
        self.reload_from_disk(self._active_doc, confirm=True)

    def _on_overwrite_clicked(self) -> None:
        if self._active_doc is None:
            return
        self.save_document(self._active_doc, reason="manual", force=True)

    def reload_from_disk(self, doc: Document | None = None, confirm: bool = True) -> bool:
        doc = doc or self._active_doc
        if doc is None or doc.path is None:
            return False
        if not doc.path.is_file():
            self._show_error("読み込めません", f"ファイルが見つかりません:\n{doc.path}")
            return False
        if confirm and doc.is_modified:
            answer = QMessageBox.question(
                self,
                "外部の変更を再読み込み",
                "エディターの未保存の変更は破棄されます。再読み込みしますか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        try:
            text = read_viewable_text(doc.path)
        except (OSError, BinaryFileError, FileTooLargeError) as exc:
            self._show_error("読み込めません", f"{doc.path}\n\n{exc}")
            return False
        doc.editor.setPlainText(text)
        doc.editor.document().setModified(False)
        doc.stamp = file_stamp(doc.path)
        doc.conflict = False
        doc.set_badge(f"✓ 再読み込み済み ({stamp_time(doc.stamp)})", "saved")
        self._refresh_tab_label(doc)
        self._refresh_active_ui()
        return True

    def _refresh_external_state(self) -> None:
        if not self._ui_ready:
            return
        for doc in list(self._documents.values()):
            if doc.path is not None and self._doc_external_change(doc):
                self._mark_conflict(doc)

    # ------------------------------------------------------------------
    # file operations
    # ------------------------------------------------------------------
    def _open_dialog(self) -> None:
        if self._running:
            return
        start_dir = self._last_dir
        if self._active_doc is not None and self._active_doc.path is not None:
            start_dir = self._active_doc.path.parent
        filename, _ = QFileDialog.getOpenFileName(
            self, "ファイルを開く", str(start_dir), SOURCE_FILTER
        )
        if filename:
            self.open_file(Path(filename))

    def _open_folder_dialog(self) -> None:
        if self._running:
            return
        start = self._folder if self._folder is not None else self._last_dir
        directory = QFileDialog.getExistingDirectory(
            self, "フォルダを開く", str(start)
        )
        if directory:
            self._set_folder(Path(directory))

    def open_folder(self, path: Path) -> bool:
        """Open a folder in the sidebar (used by the CLI entry point)."""
        return self._set_folder(path)

    def _set_folder(self, path: Path, persist: bool = True) -> bool:
        path = Path(path).expanduser()
        if not path.is_dir():
            self._show_error("開けません", f"フォルダが見つかりません:\n{path}")
            return False
        path = path.resolve()
        self._folder = path
        self._last_dir = path
        self.sidebar.set_folder(path)
        if not self._sidebar_action.isChecked():
            self._sidebar_action.setChecked(True)
        problem = load_problem(path)
        if problem is not None:
            self._set_problem(problem, path)
        elif self._problem_dir != path:
            self._set_problem(None, None)
        if persist:
            self._persist_session_state()
        return True

    def open_file(
        self,
        path: Path,
        *,
        activate: bool = True,
        quiet: bool = False,
        persist: bool = True,
    ) -> bool:
        if self._running:
            return False
        path = Path(path).expanduser().resolve()

        existing = self._find_document(path)
        if existing is not None:
            if activate:
                self.tabs.setCurrentWidget(existing.editor)
                if self._active_doc is not existing:
                    self._active_doc = existing
                    self._refresh_active_ui()
            return True

        if not path.is_file():
            if not quiet:
                self._show_error("開けません", f"ファイルが見つかりません:\n{path}")
            return False

        try:
            text = read_viewable_text(path)
        except (BinaryFileError, FileTooLargeError) as exc:
            if quiet:
                self.statusBar().showMessage(f"{path.name}: {exc}", 5000)
            else:
                self._show_error("開けません", f"{path}\n\n{exc}")
            return False
        except OSError as exc:
            if not quiet:
                self._show_error("開けません", f"{path}\n\n{exc}")
            return False

        stamp = file_stamp(path)
        self._create_document(
            path,
            text,
            stamp=stamp,
            badge_text=f"✓ 読み込み済み ({stamp_time(stamp)})",
            badge_kind="saved",
            activate=activate,
        )
        self._last_dir = path.parent
        if persist:
            self._persist_session_state()
        return True

    def new_file(self) -> None:
        if self._running:
            return
        existing = next(
            (doc for doc in self._documents.values() if doc.path is None), None
        )
        if existing is not None:
            self.tabs.setCurrentWidget(existing.editor)
            existing.editor.setFocus()
            return

        template_text, template_cursor = render_template(
            load_template(self.paths.template_file)
        )
        doc = self._create_document(
            None,
            template_text,
            badge_text="○ 新規ファイル",
            badge_kind="muted",
        )
        cursor = doc.editor.textCursor()
        cursor.setPosition(max(0, min(template_cursor, len(template_text))))
        doc.editor.setTextCursor(cursor)
        doc.editor.setFocus()
        self._persist_session_state()

    def _on_tree_file(self, filename: str) -> None:
        self.open_file(Path(filename), quiet=True)

    def _on_editor_file_dropped(self, filename: str) -> None:
        self.open_file(Path(filename))

    def _on_tab_close_requested(self, index: int) -> None:
        doc = self._document_at(index)
        if doc is not None:
            self.close_document(doc)

    def _close_current_tab(self) -> None:
        if self._active_doc is not None:
            self.close_document(self._active_doc)

    def close_document(self, doc: Document) -> bool:
        if doc.is_modified:
            if not self.save_document(doc, reason="close"):
                if not doc.conflict:
                    return False
                choice = self._ask_tab_close_conflict(doc)
                if choice == "overwrite":
                    if not self.save_document(doc, reason="close", force=True):
                        return False
                elif choice != "discard":
                    return False

        if doc is self._active_doc:
            self._active_doc = None
        if self._lint_target is doc:
            self._lint_timer.stop()
            self._lint_target = None
        index = self.tabs.indexOf(doc.editor)
        if index >= 0:
            self.tabs.removeTab(index)
        self._documents.pop(doc.editor, None)
        doc.editor.deleteLater()

        if doc.path is None:
            try:
                self.paths.draft_file.unlink()
            except OSError:
                pass

        if self._last_run_doc is doc:
            self._last_run_doc = None
        self._show_editor_page()
        self._refresh_active_ui()
        self._update_run_availability()
        self._persist_session_state()
        return True

    def _ask_tab_close_conflict(self, doc: Document) -> str:
        box = QMessageBox(self)
        box.setWindowTitle("外部変更を検知")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"{doc.name} は外部で変更されています。")
        box.setInformativeText("タブを閉じる前にどうしますか？")
        overwrite = box.addButton(
            "現在の内容で上書きして閉じる", QMessageBox.ButtonRole.DestructiveRole
        )
        discard = box.addButton(
            "変更を破棄して閉じる", QMessageBox.ButtonRole.DestructiveRole
        )
        box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is overwrite:
            return "overwrite"
        if clicked is discard:
            return "discard"
        return "cancel"

    # ------------------------------------------------------------------
    # sidebar / tabs navigation
    # ------------------------------------------------------------------
    def _toggle_sidebar(self, visible: bool) -> None:
        if visible:
            self.sidebar.show()
            total = max(700, self.root_splitter.width())
            self.root_splitter.setSizes(
                [self._sidebar_width, max(420, total - self._sidebar_width)]
            )
        else:
            sizes = self.root_splitter.sizes()
            if sizes and sizes[0] > 40:
                self._sidebar_width = sizes[0]
            self.sidebar.hide()

    def _next_tab(self) -> None:
        count = self.tabs.count()
        if count > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % count)

    def _prev_tab(self) -> None:
        count = self.tabs.count()
        if count > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() - 1) % count)

    # ------------------------------------------------------------------
    # problem import & sample cases
    # ------------------------------------------------------------------
    def _sync_receiver(self) -> None:
        if not self.config.receiver_enabled:
            self._receiver.stop()
            return
        port = self.config.receiver_port
        if self._receiver.running and self._receiver.port == port:
            return
        self._receiver.stop()
        if not self._receiver.start(port):
            log.debug("problem receiver could not bind port %s", port)

    def _sync_browser_detection(self) -> None:
        if self.config.browser_detection and os.name == "nt":
            if not self._browser_timer.isActive():
                self._browser_timer.start()
        else:
            self._browser_timer.stop()
            self._detected_problem_url = None
            self._last_browser_key = None
            self._browser_retry_count = 0

    def _poll_browser(self) -> None:
        info = foreground_window_info()
        if info is None:
            return
        executable, title = info
        kind = browser_kind_for_process(executable)
        if kind is None:
            return
        key = (executable.lower(), title)
        if key == self._last_browser_key:
            if self._detected_problem_url is not None or self._browser_retry_count >= 3:
                return
            self._browser_retry_count += 1
        else:
            self._last_browser_key = key
            self._browser_retry_count = 0
        self._detected_problem_url = find_problem_url_in_history(kind, title)
        if self._detected_problem_url is None:
            self._browser_retry_count += 1
        else:
            self._browser_retry_count = 0

    def _apply_detected_problem(self) -> None:
        url = self._detected_problem_url
        if not url:
            return
        self._detected_problem_url = None
        if self._problem is not None and self._problem.url == url:
            return
        self._on_problem_received(url)

    def _on_problem_received(self, url: str) -> None:
        self._handle_incoming_problem(url, None)

    def _on_problem_html_received(self, url: str, html: str) -> None:
        self._handle_incoming_problem(url, html)

    def _handle_incoming_problem(self, url: str, html: str | None) -> None:
        canonical = canonical_problem_url(url) or url
        if self._problem is not None and self._problem.url == canonical:
            self.statusBar().showMessage(
                "すでに同じ問題を読み込み済みです", 3000
            )
            return
        if self._import_worker is not None and self._import_worker.isRunning():
            if self._import_worker.url == canonical:
                return
        if self._running or self._sample_running or (
            self._import_worker is not None and self._import_worker.isRunning()
        ):
            self._pending_problem = (canonical, html)
            self._set_status("問題を検出しました（実行完了後に読み込みます）", "info")
            return
        self.import_problem_url(canonical, html=html)

    def _process_pending_problem(self) -> None:
        if self._pending_problem is None:
            return
        if self._running or self._sample_running:
            return
        if self._import_worker is not None and self._import_worker.isRunning():
            return
        url, html = self._pending_problem
        self._pending_problem = None
        self.import_problem_url(url, html=html)

    def _open_problem_import_dialog(self) -> None:
        if self._import_worker is not None and self._import_worker.isRunning():
            return
        clipboard = QApplication.clipboard().text().strip()
        prefill = clipboard if canonical_problem_url(clipboard) else ""
        url, ok = QInputDialog.getText(
            self,
            "問題をインポート",
            "AtCoder / Codeforces の問題 URL:",
            text=prefill,
        )
        if ok and url.strip():
            self.import_problem_url(url)

    def import_problem_url(self, url: str, html: str | None = None) -> bool:
        if self._running or self._sample_running:
            self._set_status("実行中は問題をインポートできません", "warn")
            return False
        canonical = canonical_problem_url(url)
        if canonical is None:
            self._show_error(
                "インポートできません",
                "AtCoder または Codeforces の問題 URL を入力してください。\n"
                "例: https://atcoder.jp/contests/abc123/tasks/abc123_a",
            )
            return False
        if self._import_worker is not None and self._import_worker.isRunning():
            return False
        self._set_status(
            "問題を読み込み中..." if html else "問題を取得中...", "info"
        )
        worker = ProblemFetchWorker(canonical, html, parent=self)
        worker.completed.connect(self._on_problem_fetched)
        worker.failed.connect(self._on_problem_fetch_failed)
        self._import_worker = worker
        worker.start()
        return True

    def _finish_import_worker(self) -> None:
        worker = self._import_worker
        if worker is not None:
            worker.wait(2000)
            worker.deleteLater()
            self._import_worker = None

    def _on_problem_fetched(self, problem: Problem) -> None:
        self._finish_import_worker()
        self._apply_problem_import(problem)

    def _on_problem_fetch_failed(self, message: str) -> None:
        self._finish_import_worker()
        self._set_status("問題を取得できませんでした", "error")
        self._show_error("問題を取得できませんでした", message)
        self._process_pending_problem()

    def _apply_problem_import(self, problem: Problem) -> Path:
        directory = self.paths.problems_dir / problem.platform / problem.slug
        save_problem(directory, problem)
        solution = directory / "main.cpp"
        if not solution.is_file():
            template_text, _cursor = render_template(
                load_template(self.paths.template_file)
            )
            write_text_atomic(solution, template_text)
        self._set_folder(directory)
        self.open_file(solution)
        self._set_status(
            f"問題をインポートしました: {problem.title}（{len(problem.samples)} ケース）",
            "ok",
        )
        self._process_pending_problem()
        return directory

    def _set_problem(self, problem: Problem | None, directory: Path | None) -> None:
        self._problem = problem
        self._problem_dir = Path(directory) if directory is not None else None
        self._sample_outcomes.clear()
        self._sample_detail.clear()
        if problem is None or not problem.samples:
            self._sample_group.hide()
            self._sample_table.setRowCount(0)
            self._update_sample_controls()
            return
        self._sample_group.show()
        limits = f"\n{problem.limit_text}" if problem.limit_text else ""
        self._problem_label.setText(
            f"{problem.title}（{len(problem.samples)} ケース）{limits}"
        )
        self._problem_label.setToolTip(f"{problem.url}\n{problem.limit_text}".strip())
        self._sample_table.setRowCount(len(problem.samples))
        for row, sample in enumerate(problem.samples):
            name_item = QTableWidgetItem(sample.name)
            name_item.setToolTip(
                f"入力:\n{sample.input}\n\n期待出力:\n{sample.output}"
            )
            verdict_item = QTableWidgetItem("—")
            verdict_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            time_item = QTableWidgetItem("")
            time_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._sample_table.setItem(row, 0, name_item)
            self._sample_table.setItem(row, 1, verdict_item)
            self._sample_table.setItem(row, 2, time_item)
        self._sample_table.clearSelection()
        self._update_sample_controls()

    def _update_sample_controls(self) -> None:
        has_problem = self._problem is not None and bool(self._problem.samples)
        self._sample_run_button.setEnabled(
            has_problem and not self._sample_running and not self._running
        )
        self._sample_stop_button.setVisible(self._sample_running)
        self._sample_stop_button.setEnabled(self._sample_running)
        self._sample_table.setEnabled(not self._sample_running)

    def _verdict_color(self, verdict: str) -> QColor:
        if verdict == VERDICT_AC:
            kind = "ok"
        elif verdict in (VERDICT_CE, VERDICT_ERROR, "WA", "RE", "OLE"):
            kind = "error"
        elif verdict == "TLE":
            kind = "warn"
        else:
            kind = "muted"
        return QColor(status_color(self._theme_name, kind))

    def _on_sample_case_finished(self, outcome: CaseOutcome) -> None:
        self._sample_outcomes[outcome.index] = outcome
        verdict_item = self._sample_table.item(outcome.index, 1)
        time_item = self._sample_table.item(outcome.index, 2)
        if verdict_item is not None:
            verdict_item.setText(outcome.verdict)
            verdict_item.setForeground(QBrush(self._verdict_color(outcome.verdict)))
        if time_item is not None:
            time_item.setText(
                f"{outcome.elapsed_ms} ms"
                if outcome.verdict != VERDICT_CE and outcome.verdict != VERDICT_ERROR
                else ""
            )
        if self._sample_table.currentRow() < 0:
            self._sample_table.selectRow(outcome.index)
        elif self._sample_table.currentRow() == outcome.index:
            self._show_sample_detail(outcome.index)

    def _on_sample_selection_changed(self) -> None:
        row = self._sample_table.currentRow()
        if row >= 0:
            self._show_sample_detail(row)
        else:
            self._sample_detail.clear()

    def _show_sample_detail(self, row: int) -> None:
        if self._problem is None or not (0 <= row < len(self._problem.samples)):
            self._sample_detail.clear()
            return
        sample = self._problem.samples[row]
        parts = [f"入力:\n{sample.input}", f"期待出力:\n{sample.output}"]
        outcome = self._sample_outcomes.get(row)
        if outcome is not None:
            header = f"判定: {outcome.verdict}"
            if outcome.verdict not in (VERDICT_CE, VERDICT_ERROR):
                header += f"（{outcome.elapsed_ms} ms）"
            parts.insert(0, header)
            if outcome.stdout:
                parts.append(f"実際の出力:\n{outcome.stdout}")
            if outcome.verdict in (VERDICT_CE, VERDICT_ERROR) and outcome.stderr:
                parts.append(f"エラー:\n{outcome.stderr}")
            elif outcome.stderr.strip():
                parts.append(f"stderr:\n{outcome.stderr}")
            if outcome.message and outcome.verdict != VERDICT_CE:
                parts.append(outcome.message)
            diff = output_diff(outcome.stdout, outcome.expected)
            if diff:
                parts.append(f"差分:\n{diff}")
        self._sample_detail.setPlainText("\n\n".join(parts))

    def _start_sample_run(self) -> None:
        if self._problem is None or not self._problem.samples:
            return
        if self._running or self._sample_running or self._sample_worker is not None:
            return
        target = self._run_target_doc()
        if target is None:
            self._set_status("C++ ソースファイルが開かれていません", "warn")
            return
        if not self._flush_before_run(target):
            return
        source = target.path or self.paths.draft_file
        if target.path is not None:
            workdir = target.path.parent
        else:
            workdir = self._folder or self.paths.root
        flags = tuple(self._effective_compiler_flags())
        try:
            source_bytes = source.read_bytes()
        except OSError:
            source_bytes = b""
        selection = self._pch_selection(source_bytes, flags)
        pch_dir = self.paths.pch_dir if selection is not None else None
        slim_pch = selection[1] if selection is not None else False
        if selection is None:
            self._schedule_pch_warmup(self._active_doc, 100)
        timeout_ms = self.config.timeout_ms
        if self._problem.time_limit_ms:
            timeout_ms = max(100, self._problem.time_limit_ms)
        request = RunRequest(
            compiler=self.config.compiler_command,
            flags=flags,
            source=source,
            binary=self.paths.temp_binary,
            workdir=workdir,
            timeout_ms=timeout_ms,
            pch_dir=pch_dir,
            slim_pch=slim_pch,
            cache_dir=(
                self.paths.cache_dir if self.config.cache_binaries else None
            ),
        )

        self._sample_outcomes.clear()
        self._sample_detail.clear()
        for row in range(self._sample_table.rowCount()):
            verdict_item = self._sample_table.item(row, 1)
            time_item = self._sample_table.item(row, 2)
            if verdict_item is not None:
                verdict_item.setText("—")
                verdict_item.setData(Qt.ItemDataRole.ForegroundRole, None)
            if time_item is not None:
                time_item.setText("")
        self._sample_table.clearSelection()

        self._lint_timer.stop()
        self._lint_pending = False
        if self._lint_worker is not None and self._lint_worker.isRunning():
            self._lint_worker.request_cancel()

        self._sample_running = True
        self._update_sample_controls()
        self._update_run_availability()
        self._set_status("サンプルを実行中...", "info")
        self._time_value.setText("計測中...")
        self.output_edit.clear()

        worker = SampleRunWorker(
            request,
            self._problem.samples,
            timeout_ms=timeout_ms,
            parent=self,
            absolute_error=self._problem.absolute_error,
            relative_error=self._problem.relative_error,
        )
        worker.case_finished.connect(self._on_sample_case_finished)
        worker.completed.connect(self._on_samples_finished)
        self._sample_worker = worker
        worker.start()

    def _stop_sample_run(self) -> None:
        if not self._sample_running or self._sample_worker is None:
            return
        self._sample_worker.request_cancel()
        self._sample_stop_button.setEnabled(False)
        self._set_status("サンプル停止中...", "info")

    def _on_samples_finished(self, outcomes: object) -> None:
        worker = self._sample_worker
        if worker is not None:
            worker.wait(2000)
            worker.deleteLater()
            self._sample_worker = None
        self._sample_running = False
        self._update_sample_controls()
        self._update_run_availability()

        results: list[CaseOutcome] = (
            list(outcomes) if isinstance(outcomes, list) else list(worker.outcomes if worker is not None else [])
        )
        if not results:
            self._set_status("サンプル実行を中断しました", "muted")
            self._process_pending_problem()
            return
        total_samples = len(self._problem.samples) if self._problem else len(results)
        if any(item.verdict == "中断" for item in results) and len(results) < total_samples:
            self._set_status("サンプル実行を中断しました", "muted")
            self._process_pending_problem()
            return

        first = results[0]
        compile_failed = (
            len(results) == 1
            and first.elapsed_ms == 0
            and first.verdict in (VERDICT_CE, VERDICT_ERROR)
        )
        if compile_failed:
            if first.verdict == VERDICT_CE:
                self._set_status("CE（コンパイルエラー）", "error")
                self._time_value.setText(f"—（コンパイル {first.compile_ms} ms）")
            else:
                self._set_status("エラー", "error")
                self._time_value.setText(f"—（コンパイル {first.compile_ms} ms）")
            if first.status == STATUS_CE:
                text = first.stderr.rstrip("\r\n")
                self.output_edit.setPlainText(
                    "=== コンパイルエラー ===\n" + (text or "(エラー出力なし)")
                )
            else:
                self.output_edit.setPlainText(first.message or first.stderr)
            self._sample_detail.setPlainText(
                (first.stderr or first.message).strip()
            )
            self._process_pending_problem()
            return

        total = total_samples
        ac_count = sum(1 for item in results if item.verdict == VERDICT_AC)
        counts: dict[str, int] = {}
        for item in results:
            if item.verdict != VERDICT_AC:
                counts[item.verdict] = counts.get(item.verdict, 0) + 1
        elapsed = [item.elapsed_ms for item in results if item.verdict not in (VERDICT_CE, VERDICT_ERROR)]
        if ac_count == total and len(results) == total:
            self._set_status(f"サンプル: {ac_count}/{total} AC", "ok")
        else:
            detail = " ".join(f"{key}×{value}" for key, value in counts.items())
            self._set_status(
                f"サンプル: AC {ac_count}/{total}" + (f"（{detail}）" if detail else ""),
                "error",
            )
        if elapsed:
            self._time_value.setText(f"{max(elapsed)} ms（最大）")
        self._process_pending_problem()

    # ------------------------------------------------------------------
    # live syntax checking
    # ------------------------------------------------------------------
    def _schedule_lint(
        self, doc: Document | None = None, delay: int | None = None
    ) -> None:
        if not self.config.live_lint:
            return
        doc = doc or self._active_doc
        if doc is None or not self._is_cpp_like(doc.path):
            return
        self._lint_target = doc
        self._lint_timer.start(700 if delay is None else max(0, delay))

    def _request_lint(self) -> None:
        if not self.config.live_lint:
            return
        doc = self._active_doc
        if doc is None or not self._is_cpp_like(doc.path):
            return
        if self._lint_worker is not None and self._lint_worker.isRunning():
            self._lint_pending = True
            return

        text = doc.editor.toPlainText()
        if len(text) > 1_000_000:
            return
        revision = doc.editor.document().revision()
        if revision == doc.lint_revision:
            self._update_lint_status()
            return

        if doc.path is not None:
            cwd = doc.path.parent
        else:
            cwd = self._folder or self.paths.root
        flags = self._effective_compiler_flags()
        selection = self._pch_selection(text.encode("utf-8"), flags)
        request = LintRequest(
            compiler=self.config.compiler_command,
            flags=tuple(flags),
            text=text,
            cwd=cwd,
            pch_include_dir=selection[0] if selection is not None else None,
        )
        worker = LintWorker(request, self)
        worker.completed.connect(
            lambda result, d=doc, r=revision: self._on_lint_finished(d, r, result)
        )
        self._lint_worker = worker
        self._lint_target = doc
        worker.start()

    def _on_lint_finished(
        self, doc: Document, revision: int, result: LintResult
    ) -> None:
        worker = self._lint_worker
        if worker is not None:
            worker.wait(2000)
            worker.deleteLater()
            self._lint_worker = None

        if (
            self.config.live_lint
            and not result.cancelled
            and result.error is None
            and self._documents.get(doc.editor) is doc
            and doc.editor.document().revision() == revision
        ):
            doc.diagnostics = list(result.diagnostics)
            doc.lint_revision = revision
            if doc.highlighter is not None:
                doc.highlighter.set_diagnostics(doc.diagnostics)
            doc.editor.reset_diagnostic_tooltip()
        elif result.error and not result.cancelled:
            log.debug("syntax check unavailable: %s", result.error)

        if doc is self._active_doc:
            self._update_lint_status()

        if self._lint_pending:
            self._lint_pending = False
            self._schedule_lint(self._active_doc, 50)

    def _update_lint_status(self) -> None:
        if not hasattr(self, "_lint_status"):
            return
        doc = self._active_doc
        diagnostics = doc.diagnostics if doc is not None else []
        if not self.config.live_lint or not diagnostics:
            self._lint_status.hide()
            self._lint_status.setText("")
            self._lint_status.setToolTip("")
            return

        errors = sum(1 for item in diagnostics if item.is_error)
        warnings = len(diagnostics) - errors
        parts = []
        if errors:
            parts.append(f"✖ {errors} エラー")
        if warnings:
            parts.append(f"⚠ {warnings} 警告")
        self._lint_status.setText("  ".join(parts))
        color = status_color(self._theme_name, "error" if errors else "warn")
        self._lint_status.setStyleSheet(
            "QPushButton#lintStatus {"
            f" color: {color};"
            " border: none; background: transparent;"
            " padding: 0 10px; font-weight: 600;"
            "}"
        )
        lines = [
            f"{item.line}:{item.column}  {'エラー' if item.is_error else '警告'}: {item.message}"
            for item in diagnostics[:15]
        ]
        if len(diagnostics) > 15:
            lines.append(f"... 他 {len(diagnostics) - 15} 件")
        lines.append("クリックで次のエラーへ移動")
        self._lint_status.setToolTip("\n".join(lines))
        self._lint_status.show()

    def _jump_to_diagnostic(self) -> None:
        doc = self._active_doc
        if doc is None or not doc.diagnostics:
            return
        index = self._lint_jump_index % len(doc.diagnostics)
        self._lint_jump_index = (index + 1) % len(doc.diagnostics)
        item = doc.diagnostics[index]
        block = doc.editor.document().findBlockByNumber(max(0, item.line - 1))
        if not block.isValid():
            return
        cursor = QTextCursor(block)
        offset = min(max(0, item.column - 1), max(0, len(block.text()) - 1))
        cursor.setPosition(block.position() + offset)
        doc.editor.setTextCursor(cursor)
        doc.editor.centerCursor()
        doc.editor.setFocus()

    # ------------------------------------------------------------------
    # PCH warmup
    # ------------------------------------------------------------------
    def _pch_selection(
        self, data: bytes, flags: list[str] | tuple[str, ...]
    ) -> tuple[Path, bool] | None:
        """Return ``(include_dir, slim_used)`` for a ready PCH, or ``None``."""
        if not self.config.use_pch:
            return None
        if not source_bytes_uses_bits_header(data) or not source_supports_pch(data):
            return None
        flags_tuple = tuple(flags)
        slim = self.config.slim_pch and not source_uses_heavy_headers(data)
        compiler = self.config.compiler_command
        if pch_ready(compiler, flags_tuple, self.paths.pch_dir, slim=slim):
            include_dir, _gch, _resolved = pch_paths(
                compiler, flags_tuple, self.paths.pch_dir, slim=slim
            )
            return include_dir, slim
        if slim and pch_ready(
            compiler, flags_tuple, self.paths.pch_dir, slim=False
        ):
            include_dir, _gch, _resolved = pch_paths(
                compiler, flags_tuple, self.paths.pch_dir, slim=False
            )
            return include_dir, False
        return None

    def _pch_plan_for_text(
        self, data: bytes, flags: tuple[str, ...]
    ) -> tuple[bool, str] | None:
        """Return ``(slim, pch_key)`` if a PCH would be used for *data*."""
        if not self.config.use_pch:
            return None
        if not source_bytes_uses_bits_header(data) or not source_supports_pch(data):
            return None
        slim = self.config.slim_pch and not source_uses_heavy_headers(data)
        _include_dir, gch, _resolved = pch_paths(
            self.config.compiler_command, flags, self.paths.pch_dir, slim=slim
        )
        return slim, str(gch)

    def _schedule_pch_warmup(self, doc: Document | None = None, delay: int = 1200) -> None:
        if not self.config.use_pch:
            return
        doc = doc or self._active_doc
        if doc is None or not self._is_cpp_like(doc.path):
            return
        if self._pch_worker is not None and self._pch_worker.isRunning():
            return
        flags = tuple(self._effective_compiler_flags())
        plan = self._pch_plan_for_text(doc.editor.toPlainText().encode("utf-8"), flags)
        if plan is None:
            return
        slim, key = plan
        if self._pch_failed_key == key:
            return
        if pch_ready(self.config.compiler_command, flags, self.paths.pch_dir, slim=slim):
            return
        if not self._pch_timer.isActive():
            self._pch_timer.start(delay)

    def _start_pch_warmup(self) -> None:
        if not self.config.use_pch:
            return
        doc = self._active_doc
        if doc is None or not self._is_cpp_like(doc.path):
            return
        if self._pch_worker is not None:
            return
        flags = tuple(self._effective_compiler_flags())
        plan = self._pch_plan_for_text(doc.editor.toPlainText().encode("utf-8"), flags)
        if plan is None:
            return
        slim, key = plan
        if self._pch_failed_key == key:
            return
        if pch_ready(self.config.compiler_command, flags, self.paths.pch_dir, slim=slim):
            return
        self._pch_current_key = key
        worker = PchWorker(
            self.config.compiler_command,
            flags,
            self.paths.pch_dir,
            self,
            slim=slim,
        )
        worker.completed.connect(self._on_pch_finished)
        self._pch_worker = worker
        worker.start()

    def _on_pch_finished(self, ok: bool) -> None:
        worker = self._pch_worker
        if worker is not None:
            worker.wait(2000)
            worker.deleteLater()
            self._pch_worker = None
        if ok:
            self._pch_failed_key = None
        elif self._pch_current_key is not None:
            self._pch_failed_key = self._pch_current_key
        if ok and self.config.use_pch:
            self.statusBar().showMessage(
                "PCH を準備しました（次回のコンパイルが速くなります）", 3000
            )
        if self.config.use_pch:
            self._schedule_pch_warmup(self._active_doc, 200)

    # ------------------------------------------------------------------
    # running
    # ------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._running

    @property
    def conflict(self) -> bool:
        return bool(self._active_doc and self._active_doc.conflict)

    def currentPath(self) -> Path | None:
        return self._active_doc.path if self._active_doc is not None else None

    def _is_compilable(self, doc: Document | None) -> bool:
        if doc is None:
            return False
        if doc.path is None:
            return True
        return doc.path.suffix.lower() in COMPILABLE_SUFFIXES

    @staticmethod
    def _is_cpp_like(path: Path | None) -> bool:
        if path is None:
            return True
        return path.suffix.lower() in CPP_SUFFIXES

    def _run_target_doc(self) -> Document | None:
        doc = self._active_doc
        if self._is_compilable(doc):
            self._last_run_doc = doc
            return doc
        last = self._last_run_doc
        if last is not None and self._documents.get(last.editor) is last:
            if self._is_compilable(last):
                return last
        for candidate in self._documents.values():
            if self._is_compilable(candidate):
                self._last_run_doc = candidate
                return candidate
        return None

    def _update_run_availability(self) -> None:
        if not hasattr(self, "_run_action"):
            return
        if self._running:
            return
        target = self._run_target_doc()
        available = target is not None and not self._sample_running
        self._run_action.setEnabled(available)
        self._run_button.setEnabled(available)
        if target is not None:
            self._run_button.setToolTip(
                f"コンパイル＆実行 (Ctrl+Enter) — 対象: {target.name}"
            )
        else:
            self._run_button.setToolTip("C++ ソースファイルが開かれていません")

    def _on_run_button_clicked(self) -> None:
        if self._running:
            self._stop_run()
        else:
            self._start_run()

    def _flush_before_run(self, target: Document) -> bool:
        self._autosave_timer.stop()
        for doc in (target, self._active_doc):
            if doc is None:
                continue
            if not doc.is_modified and doc is not target:
                continue
            if not self.save_document(doc, reason="run"):
                if doc is self._active_doc and doc.conflict:
                    QMessageBox.warning(
                        self,
                        "実行できません",
                        "ファイルが外部で変更されているため、自動保存を一時停止しています。\n"
                        "「再読み込み」または「上書き」で解決してから実行してください。",
                    )
                else:
                    self.statusBar().showMessage(
                        f"{doc.name} を保存できませんでした", 5000
                    )
                return False
        self._save_stdin()
        return True

    def _start_run(self) -> None:
        if self._running or self._worker is not None or self._sample_running:
            return
        target = self._run_target_doc()
        if target is None:
            self._set_status("C++ ソースファイルが開かれていません", "warn")
            return
        if target.path is None and not target.editor.toPlainText().strip():
            self._set_status("ソースコードが空です", "warn")
            return
        if not self._flush_before_run(target):
            return

        source = target.path or self.paths.draft_file
        if target.path is not None:
            workdir = target.path.parent
        else:
            workdir = self._folder or self.paths.root
        flags = tuple(self._effective_compiler_flags())
        try:
            source_bytes = source.read_bytes()
        except OSError:
            source_bytes = b""
        selection = self._pch_selection(source_bytes, flags)
        pch_dir = None
        slim_pch = False
        if selection is not None:
            pch_dir = self.paths.pch_dir
            slim_pch = selection[1]
        else:
            self._schedule_pch_warmup(self._active_doc, 100)
        request = RunRequest(
            compiler=self.config.compiler_command,
            flags=flags,
            source=source,
            binary=self.paths.temp_binary,
            workdir=workdir,
            stdin_text=self.stdin_edit.toPlainText(),
            timeout_ms=self.config.timeout_ms,
            pch_dir=pch_dir,
            slim_pch=slim_pch,
            cache_dir=(
                self.paths.cache_dir if self.config.cache_binaries else None
            ),
        )

        # Stop competing syntax checks before starting the real compile.
        self._lint_timer.stop()
        self._lint_pending = False
        if self._lint_worker is not None and self._lint_worker.isRunning():
            self._lint_worker.request_cancel()

        self._running = True
        self._last_run_doc = target
        self._set_running_ui(True)
        self._set_status("コンパイル中...", "info")
        self._time_value.setText("計測中...")
        self.output_edit.clear()

        worker = RunWorker(request, self)
        worker.stage_changed.connect(self._on_stage_changed)
        worker.completed.connect(self._on_run_finished)
        self._worker = worker
        worker.start()

    def _stop_run(self) -> None:
        if not self._running or self._worker is None:
            return
        self._worker.request_cancel()
        self._set_status("停止中...", "info")

    def _on_stage_changed(self, stage: str) -> None:
        if not self._running:
            return
        if stage == "pch":
            self._set_status("PCH を準備中...（初回のみ）", "info")
        elif stage == "compile":
            self._set_status("コンパイル中...", "info")
        elif stage == "run":
            self._set_status("実行中...", "info")

    def _set_running_ui(self, running: bool) -> None:
        if running:
            self._run_button.setText("⏹ 停止 (Esc)")
            self._run_button.setObjectName("stopButton")
            self._run_button.setEnabled(True)
        else:
            self._run_button.setText("▶ コンパイル＆実行 (Ctrl+Enter)")
            self._run_button.setObjectName("runButton")
        self._run_button.style().unpolish(self._run_button)
        self._run_button.style().polish(self._run_button)

        self._new_action.setEnabled(not running)
        self._open_action.setEnabled(not running)
        self._folder_action.setEnabled(not running)
        self._save_as_action.setEnabled(not running)
        self._run_action.setEnabled(not running)
        self._stop_action.setEnabled(running)
        if not running:
            self._update_run_availability()
        self._update_sample_controls()

    def _on_run_finished(self, result: RunResult) -> None:
        worker = self._worker
        if worker is not None:
            worker.wait(2000)
            worker.deleteLater()
            self._worker = None

        self._running = False
        self._set_running_ui(False)
        self._render_result(result)
        self._process_pending_problem()

    def _render_result(self, result: RunResult) -> None:
        labels = {
            STATUS_OK: ("正常終了", "ok"),
            STATUS_CE: ("CE（コンパイルエラー）", "error"),
            STATUS_RE: ("RE（実行時エラー）", "error"),
            STATUS_TLE: ("TLE（実行時間超過）", "warn"),
            STATUS_OLE: ("出力過多", "warn"),
            STATUS_CANCELLED: ("キャンセル", "muted"),
            STATUS_ERROR: ("エラー", "error"),
        }
        label, kind = labels.get(result.status, (result.status, "muted"))
        if result.status in (STATUS_OK, STATUS_RE) and result.exit_code is not None:
            label = f"{label} / Exit: {result.exit_code}"
        self._set_status(label, kind)
        self._status_value.setToolTip(result.message or "")

        if result.status == STATUS_CE:
            self._time_value.setText(f"—（コンパイル {result.compile_ms} ms）")
        elif result.status == STATUS_ERROR and result.elapsed_ms == 0:
            self._time_value.setText(f"—（コンパイル {result.compile_ms} ms）")
        elif result.cache_hit:
            self._time_value.setText(
                f"{result.elapsed_ms} ms（キャッシュ使用・コンパイル 0 ms）"
            )
        else:
            self._time_value.setText(
                f"{result.elapsed_ms} ms（コンパイル {result.compile_ms} ms）"
            )

        self.output_edit.setPlainText(self._format_output(result))
        cursor = self.output_edit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.output_edit.setTextCursor(cursor)

    def _format_output(self, result: RunResult) -> str:
        parts: list[str] = []
        if result.status == STATUS_CE:
            parts.append("=== コンパイルエラー ===")
        if result.stdout:
            parts.append(result.stdout.rstrip("\r\n"))
        if result.stderr:
            if parts and parts[-1] != "":
                parts.append("")
            if result.status != STATUS_CE:
                parts.append("=== 標準エラー出力 (stderr) ===")
            parts.append(result.stderr.rstrip("\r\n"))
        if result.status == STATUS_CE and not result.stderr:
            parts.append("(コンパイラからのエラー出力はありません)")
        if result.status in (STATUS_TLE, STATUS_OLE, STATUS_CANCELLED) and result.message:
            if parts:
                parts.append("")
            parts.append(f"[{result.message}]")
        if result.status == STATUS_ERROR:
            parts.append(result.message or "実行に失敗しました。")
        if not parts:
            parts.append("(出力なし)")
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # edit actions (dispatch to the focused editor / stdin / output)
    # ------------------------------------------------------------------
    def _do_undo(self) -> None:
        widget = self._focused_text_widget()
        if widget is not None:
            widget.undo()

    def _do_redo(self) -> None:
        widget = self._focused_text_widget()
        if widget is not None:
            widget.redo()

    def _do_cut(self) -> None:
        widget = self._focused_text_widget()
        if widget is not None:
            widget.cut()

    def _do_copy(self) -> None:
        widget = self._focused_text_widget()
        if widget is not None:
            widget.copy()

    def _do_paste(self) -> None:
        widget = self._focused_text_widget()
        if widget is not None:
            widget.paste()

    def _do_select_all(self) -> None:
        widget = self._focused_text_widget()
        if widget is not None:
            widget.selectAll()

    def _toggle_comment(self) -> None:
        widget = self._focused_text_widget()
        if isinstance(widget, CodeEditor):
            widget.toggle_comment()

    # ------------------------------------------------------------------
    # snippets
    # ------------------------------------------------------------------
    def _load_snippets(self) -> None:
        self._snippets = load_snippets(self.paths.snippets_file)
        self._snippet_map = {
            snippet.prefix: snippet for snippet in self._snippets
        }

    def _expand_snippet_prefix(self, editor) -> bool:
        if not self._snippet_map:
            return False
        cursor = editor.textCursor()
        if cursor.hasSelection():
            return False
        text = cursor.block().text()
        position = cursor.positionInBlock()
        if position < len(text) and (
            text[position].isalnum() or text[position] == "_"
        ):
            return False
        start = position
        while start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
            start -= 1
        if start == position:
            return False
        snippet = self._snippet_map.get(text[start:position])
        if snippet is None:
            return False
        cursor.setPosition(cursor.block().position() + start)
        cursor.setPosition(
            cursor.block().position() + position,
            QTextCursor.MoveMode.KeepAnchor,
        )
        cursor.removeSelectedText()
        editor.setTextCursor(cursor)
        insert_snippet(editor, snippet)
        return True

    def _open_snippet_palette(self) -> None:
        editor = self.editor
        focused = QApplication.focusWidget()
        if isinstance(focused, CodeEditor):
            editor = focused
        if editor is None:
            self.statusBar().showMessage(
                "スニペットを挿入するエディターがありません", 3000
            )
            return
        self._load_snippets()
        dialog = SnippetPalette(self._snippets, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            snippet = dialog.selected_snippet()
            if snippet is not None:
                insert_snippet(editor, snippet)

    def _open_snippet_file(self) -> None:
        ensure_snippets_file(self.paths.snippets_file)
        self.open_file(self.paths.snippets_file)

    # ------------------------------------------------------------------
    # new-file template
    # ------------------------------------------------------------------
    def _sync_template_document(self, text: str) -> None:
        template_path = self.paths.template_file.resolve()
        template_doc = self._find_document(template_path)
        if template_doc is None:
            return
        if template_doc.editor.toPlainText() != text:
            template_doc.editor.setPlainText(text)
        template_doc.editor.document().setModified(False)
        template_doc.conflict = False
        if template_path.is_file():
            template_doc.stamp = file_stamp(template_path)
            template_doc.set_badge(
                f"✓ テンプレート保存済み ({stamp_time(template_doc.stamp)})",
                "saved",
            )
        self._refresh_tab_label(template_doc)
        if template_doc is self._active_doc:
            self._refresh_active_ui()

    def _save_current_as_template(self) -> bool:
        doc = self._active_doc
        if doc is None:
            self._set_status("テンプレートとして保存する内容がありません", "warn")
            return False
        text = doc.editor.toPlainText()
        try:
            save_template(self.paths.template_file, text)
        except OSError as exc:
            self._show_error(
                "テンプレートを保存できませんでした",
                f"{self.paths.template_file}\n\n{exc}",
            )
            return False
        self._sync_template_document(text)
        self._set_status("新規ファイル用テンプレートを保存しました", "ok")
        return True

    def _open_template_file(self) -> None:
        ensure_template_file(self.paths.template_file)
        self.open_file(self.paths.template_file)

    def _reset_template(self) -> bool:
        try:
            save_template(self.paths.template_file, DEFAULT_TEMPLATE)
        except OSError as exc:
            self._show_error(
                "テンプレートを保存できませんでした",
                f"{self.paths.template_file}\n\n{exc}",
            )
            return False
        self._sync_template_document(DEFAULT_TEMPLATE)
        self._set_status("テンプレートを既定に戻しました", "ok")
        return True

    # ------------------------------------------------------------------
    # git libraries
    # ------------------------------------------------------------------
    def _reload_libraries(self) -> None:
        self._libraries = (
            library_list(self.config) if self.config.libraries_enabled else []
        )

    def _update_library_menu(self) -> None:
        enabled = self.config.libraries_enabled
        self._library_menu.menuAction().setVisible(enabled)
        for action in (
            self._library_add_action,
            self._library_manage_action,
            self._library_update_action,
            self._library_view_action,
            self._library_palette_action,
        ):
            action.setEnabled(enabled)

    def _effective_compiler_flags(self) -> list[str]:
        flags = list(self.config.compiler_flags)
        if not self.config.libraries_enabled:
            return flags
        seen: set[str] = set()
        for library in self._libraries:
            root = include_root(self.paths, library)
            if root is None:
                continue
            key = str(root)
            if key in seen:
                continue
            seen.add(key)
            flags.extend(["-I", key])
        return flags

    def _add_library(self) -> None:
        if not self.config.libraries_enabled:
            return
        dialog = AddLibraryDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        library = dialog.library()
        if library is None:
            return
        if any(existing.name == library.name for existing in self._libraries):
            QMessageBox.warning(
                self, "名前が重複", f"{library.name} はすでに登録されています。"
            )
            return

        result = sync_with_progress(self, library, self.paths)
        if not result.ok:
            QMessageBox.critical(self, "取得に失敗", result.message)
            return

        library = Library(
            library.url,
            library.name,
            result.branch,
            library.include_dir or result.include_dir,
        )
        self.config.set_libraries(
            [library_to_dict(item) for item in self._libraries + [library]]
        )
        self.config.save()
        self._reload_libraries()
        self._update_compiler_label()
        self.statusBar().showMessage(result.message, 4000)
        self._refresh_library_viewer()

    def _manage_libraries(self) -> None:
        if not self.config.libraries_enabled:
            return
        dialog = LibraryManagerDialog(self.config, self.paths, self)
        dialog.exec()
        self._reload_libraries()
        self._update_compiler_label()
        self._refresh_library_viewer()

    def _update_libraries(self) -> None:
        if not self.config.libraries_enabled:
            return
        if not self._libraries:
            QMessageBox.information(
                self, "ライブラリ", "ライブラリが登録されていません。"
            )
            return

        updated: list[Library] = []
        failures: list[str] = []
        for library in self._libraries:
            result = sync_with_progress(self, library, self.paths)
            if result.ok:
                updated.append(
                    Library(
                        library.url,
                        library.name,
                        result.branch,
                        library.include_dir or result.include_dir,
                    )
                )
            else:
                updated.append(library)
                failures.append(f"{library.name}: {result.message}")

        self.config.set_libraries([library_to_dict(item) for item in updated])
        self.config.save()
        self._reload_libraries()
        self._update_compiler_label()
        self._refresh_library_viewer()
        if failures:
            QMessageBox.warning(
                self,
                "一部のライブラリを更新できませんでした",
                "\n\n".join(failures),
            )
        else:
            self.statusBar().showMessage("ライブラリを更新しました", 3000)

    def _open_library_palette(self) -> None:
        if not self.config.libraries_enabled:
            return
        editor = self.editor
        focused = QApplication.focusWidget()
        if isinstance(focused, CodeEditor):
            editor = focused
        if editor is None:
            self.statusBar().showMessage(
                "include を挿入するエディターがありません", 3000
            )
            return

        headers = load_headers(self.paths, self._libraries)
        if not headers:
            QMessageBox.information(
                self,
                "ライブラリ",
                "利用できるヘッダがありません。\n"
                "「ライブラリを追加」または「更新」を行ってください。",
            )
            return

        dialog = LibraryPalette(headers, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            header = dialog.selected_header()
            if header is not None:
                self._insert_library_header(editor, header)

    def _insert_library_header(self, editor, header) -> str:
        doc = self._active_doc
        if doc is not None and not self._is_cpp_like(doc.path):
            message = "C++ ファイルではありません"
        elif insert_include(editor, header):
            message = f"{include_line(header)} を挿入しました"
        else:
            message = "すでに include されています"
        self.statusBar().showMessage(message, 3000)
        return message

    def _open_library_viewer(self) -> None:
        if not self.config.libraries_enabled:
            return
        headers = load_headers(self.paths, self._libraries)
        if not headers:
            QMessageBox.information(
                self,
                "ライブラリ",
                "利用できるヘッダがありません。\n"
                "「ライブラリを追加」または「更新」を行ってください。",
            )
            return

        if self._library_viewer is None:
            self._library_viewer = LibraryViewer(
                headers,
                on_insert=self._insert_header_from_viewer,
                on_open=self._open_header_from_viewer,
                theme=self._theme_name,
                font_family=self.config.font_family,
                font_size=max(8, self.config.font_size - 2),
                tab_width=self.config.tab_width,
                ligatures=self.config.ligatures,
                parent=self,
            )
            self._library_viewer.setWindowIcon(build_icon())
        else:
            self._library_viewer.reload(headers)
            self._library_viewer.apply_theme(self._theme_name)
            self._library_viewer.apply_font(
                self.config.font_family,
                max(8, self.config.font_size - 2),
                self.config.tab_width,
                self.config.ligatures,
            )
        self._library_viewer.show()
        self._library_viewer.raise_()
        self._library_viewer.activateWindow()

    def _insert_header_from_viewer(self, header) -> str:
        editor = self.editor
        if editor is None:
            message = "エディターが開かれていません"
            self.statusBar().showMessage(message, 3000)
            return message
        return self._insert_library_header(editor, header)

    def _open_header_from_viewer(self, header) -> str:
        if self.open_file(header.path):
            message = f"{header.relative} をタブで開きました"
        else:
            message = "ファイルを開けませんでした"
        self.statusBar().showMessage(message, 3000)
        return message

    def _refresh_library_viewer(self) -> None:
        if self._library_viewer is None:
            return
        self._library_viewer.reload(load_headers(self.paths, self._libraries))

    # ------------------------------------------------------------------
    # misc UI actions
    # ------------------------------------------------------------------
    def _paste_stdin(self) -> None:
        text = QApplication.clipboard().text()
        if text:
            self.stdin_edit.setPlainText(text)

    def _clear_stdin(self) -> None:
        self.stdin_edit.clear()

    def _copy_output(self) -> None:
        text = self.output_edit.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.config, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            dialog.apply_to_config()
            self._apply_config()
            self._refresh_active_ui()
            self.statusBar().showMessage("設定を保存しました", 2500)

    def _edit_timeout(self) -> None:
        value, ok = QInputDialog.getInt(
            self,
            "実行タイムアウト",
            "タイムアウト (ms):",
            self.config.timeout_ms,
            100,
            600_000,
            100,
        )
        if ok:
            self.config.timeout_ms = value
            self.config.save()
            self._update_compiler_label()

    def _set_profile(self, debug: bool) -> None:
        self._set_profile_kind("debug" if debug else "release")

    def _set_profile_kind(self, kind: str) -> None:
        if kind == "debug":
            flags = list(DEBUG_FLAGS)
        elif kind == "fast":
            flags = list(FAST_FLAGS)
        else:
            flags = list(RELEASE_FLAGS)
        if tuple(self.config.compiler_flags) == tuple(flags):
            self._update_profile_checks()
            return
        self.config.compiler_flags = flags
        self.config.save()
        self._update_compiler_label()
        self._update_profile_checks()
        self._schedule_pch_warmup(self._active_doc, 200)

    def _set_theme(self, name: str) -> None:
        name = name if name in ("dark", "light") else DEFAULT_THEME
        if name == self._theme_name:
            self._update_theme_checks()
            return
        self._theme_name = name
        self.config.theme = name
        self.config.save()
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, name)
        for doc in self._documents.values():
            doc.editor.set_theme(name)
            if doc.highlighter is not None:
                doc.highlighter.set_theme(name)
        if self._library_viewer is not None:
            self._library_viewer.apply_theme(name)
        self._update_theme_checks()
        self._refresh_active_ui()
        if self._status_value.text():
            self._set_status(self._status_value.text(), self._status_kind)

    def _show_shortcuts(self) -> None:
        QMessageBox.information(self, "ショートカット一覧", SHORTCUT_HELP)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            f"{APP_NAME} について",
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p>競技プログラミング用のローカル実行エディターです。</p>"
            "<p>完全オフラインで動作し、編集中のコードは自動的に保存されます。</p>"
            f"<p>データ: {self.paths.root}</p>",
        )

    def _show_error(self, title: str, text: str) -> None:
        QMessageBox.critical(self, title, text)

    def _confirm(self, title: str, text: str) -> bool:
        answer = QMessageBox.question(
            self,
            title,
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    # ------------------------------------------------------------------
    # window events
    # ------------------------------------------------------------------
    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().changeEvent(event)
        if event.type() != QEvent.Type.ActivationChange or not self._ui_ready:
            return
        if self.isActiveWindow():
            self._refresh_external_state()
            self._apply_detected_problem()
        else:
            self._autosave_timer.stop()
            if self.config.autosave_enabled and self.config.save_on_focus_lost:
                for doc in list(self._documents.values()):
                    if doc.is_modified:
                        self.save_document(doc, reason="focus_lost")
            self._save_stdin()

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API
        mime = event.mimeData()
        if mime.hasUrls() and any(
            url.isLocalFile()
            and Path(url.toLocalFile()).suffix.lower() in SOURCE_SUFFIXES
            for url in mime.urls()
        ):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API
        for url in event.mimeData().urls():
            if url.isLocalFile():
                path = Path(url.toLocalFile())
                if path.is_file() and path.suffix.lower() in SOURCE_SUFFIXES:
                    event.acceptProposedAction()
                    self.open_file(path)
                    return
        super().dropEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.request_cancel()
            if not worker.wait(5000):
                QMessageBox.warning(
                    self,
                    "終了できません",
                    "実行中のプロセスを停止できませんでした。"
                    "少し待ってからもう一度終了してください。",
                )
                event.ignore()
                return
            self._worker = None
            worker.deleteLater()

        self._autosave_timer.stop()
        self._stdin_timer.stop()
        self._lint_timer.stop()
        self._pch_timer.stop()
        self._browser_timer.stop()
        self._receiver.stop()

        pch_worker = self._pch_worker
        if pch_worker is not None and pch_worker.isRunning():
            pch_worker.request_cancel()
            pch_worker.wait(3000)
            self._pch_worker = None

        lint_worker = self._lint_worker
        if lint_worker is not None and lint_worker.isRunning():
            lint_worker.request_cancel()
            lint_worker.wait(2000)
            self._lint_worker = None

        sample_worker = self._sample_worker
        if sample_worker is not None and sample_worker.isRunning():
            sample_worker.request_cancel()
            sample_worker.wait(3000)
            self._sample_worker = None

        import_worker = self._import_worker
        if import_worker is not None and import_worker.isRunning():
            import_worker.wait(1000)
            self._import_worker = None

        conflicted: list[Document] = []
        for doc in list(self._documents.values()):
            if not doc.is_modified:
                continue
            if not self.save_document(doc, reason="close"):
                conflicted.append(doc)

        if conflicted:
            names = "\n".join(f"・{doc.name}" for doc in conflicted)
            box = QMessageBox(self)
            box.setWindowTitle("外部変更を検知")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText("外部で変更されたファイルがあります。")
            box.setInformativeText(
                f"{names}\n\n現在の内容で上書きして終了しますか？"
            )
            overwrite = box.addButton(
                "上書きして終了", QMessageBox.ButtonRole.DestructiveRole
            )
            discard = box.addButton(
                "保存せず終了", QMessageBox.ButtonRole.DestructiveRole
            )
            box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is overwrite:
                for doc in conflicted:
                    if not self.save_document(doc, reason="close", force=True):
                        if not self._confirm(
                            "終了",
                            f"{doc.name} を保存できませんでした。それでも終了しますか？",
                        ):
                            event.ignore()
                            return
            elif clicked is not discard:
                event.ignore()
                return

        self._save_stdin()
        self._save_session()
        super().closeEvent(event)
