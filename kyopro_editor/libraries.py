"""Optional Git-backed C++ library support.

A library is a git repository whose ``main`` branch is mirrored into
``~/.kyopro_editor/libraries/<name>``. Headers can then be searched from a
palette and inserted as ``#include`` lines; their include root is passed to
g++ (both for running and for live syntax checking).
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEventLoop, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .config import Config
from .editor import CodeEditor
from .fsutil import BinaryFileError, FileTooLargeError, read_viewable_text
from .highlighter import CppHighlighter
from .paths import AppPaths

log = logging.getLogger(__name__)

HEADER_SUFFIXES = {".hpp", ".hh", ".hxx", ".h", ".inl"}
GIT_TIMEOUT_S = 300
MAX_HEADERS = 5000
PREVIEW_BYTES = 16000


@dataclass(frozen=True)
class Library:
    url: str
    name: str
    branch: str = "main"
    include_dir: str = ""


@dataclass(frozen=True)
class LibraryHeader:
    library: str
    relative: str
    path: Path


@dataclass
class SyncResult:
    ok: bool
    message: str = ""
    branch: str = "main"
    include_dir: str = ""


# ----------------------------------------------------------------------
# paths & index
# ----------------------------------------------------------------------
def sanitize_name(value: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip(".-")
    return name or "library"


def library_name_from_url(url: str) -> str:
    base = url.rstrip("/\\").split("/")[-1].split("\\")[-1]
    if base.endswith(".git"):
        base = base[:-4]
    return sanitize_name(base)


def library_from_dict(entry: dict) -> Library | None:
    url = str(entry.get("url", "")).strip()
    name = sanitize_name(str(entry.get("name", "")).strip())
    if not url:
        return None
    return Library(
        url=url,
        name=name,
        branch=str(entry.get("branch", "main")).strip() or "main",
        include_dir=str(entry.get("include_dir", "")).strip(),
    )


def library_to_dict(library: Library) -> dict[str, str]:
    return {
        "url": library.url,
        "name": library.name,
        "branch": library.branch,
        "include_dir": library.include_dir,
    }


def library_list(config: Config) -> list[Library]:
    libraries = []
    for entry in config.libraries:
        library = library_from_dict(entry)
        if library is not None:
            libraries.append(library)
    return libraries


def library_dir(paths: AppPaths, library: Library) -> Path:
    return paths.libraries_dir / sanitize_name(library.name)


def detect_include_subdir(clone_dir: Path) -> str:
    for name in ("include", "library", "src"):
        if (clone_dir / name).is_dir():
            return name
    return ""


def _safe_include_dir(value: str) -> str:
    value = value.strip().replace("\\", "/").strip("/")
    if not value or ".." in value.split("/"):
        return ""
    return value


def include_root(paths: AppPaths, library: Library) -> Path | None:
    clone = library_dir(paths, library)
    if not clone.is_dir():
        return None
    sub = _safe_include_dir(library.include_dir) or detect_include_subdir(clone)
    root = clone / sub if sub else clone
    return root if root.is_dir() else None


def load_headers(paths: AppPaths, libraries: list[Library]) -> list[LibraryHeader]:
    headers: list[LibraryHeader] = []
    for library in libraries:
        root = include_root(paths, library)
        if root is None:
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [name for name in dirnames if name != ".git"]
            for filename in filenames:
                path = Path(dirpath) / filename
                if path.suffix.lower() not in HEADER_SUFFIXES:
                    continue
                try:
                    relative = path.relative_to(root).as_posix()
                except ValueError:
                    continue
                headers.append(LibraryHeader(library.name, relative, path))
                if len(headers) >= MAX_HEADERS:
                    return sorted(
                        headers, key=lambda h: (h.library.lower(), h.relative.lower())
                    )
    return sorted(headers, key=lambda h: (h.library.lower(), h.relative.lower()))


def include_line(header: LibraryHeader) -> str:
    return f"#include <{header.relative}>"


def include_insert_plan(text: str, line: str) -> tuple[int, str] | None:
    """Where to insert ``line`` (after existing includes), or None if present."""
    target = line.strip()
    for existing in text.splitlines():
        if existing.strip() == target:
            return None

    offset = 0
    last_include_end = -1
    for current in text.splitlines(keepends=True):
        if current.strip().startswith("#include"):
            last_include_end = offset + len(current)
        offset += len(current)

    if last_include_end >= 0:
        position = last_include_end
        prefix = (
            ""
            if position > 0 and text[position - 1] == "\n"
            else "\n"
        )
    else:
        position = 0
        prefix = ""
    return position, prefix + target + "\n"


def insert_include(editor, header: LibraryHeader) -> bool:
    plan = include_insert_plan(editor.toPlainText(), include_line(header))
    if plan is None:
        return False
    position, insertion = plan
    cursor = QTextCursor(editor.document())
    cursor.setPosition(position)
    cursor.beginEditBlock()
    cursor.insertText(insertion)
    cursor.endEditBlock()
    editor.ensureCursorVisible()
    return True


# ----------------------------------------------------------------------
# git sync
# ----------------------------------------------------------------------
def _run_git(arguments: list[str]) -> tuple[bool, str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": GIT_TIMEOUT_S,
        "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(arguments, **kwargs)
    except FileNotFoundError:
        return False, "git が見つかりません。"
    except subprocess.TimeoutExpired:
        return False, "git の処理がタイムアウトしました。"
    except OSError as exc:
        return False, f"git を実行できませんでした: {exc}"
    output = ((completed.stdout or "") + (completed.stderr or "")).strip()
    return completed.returncode == 0, output


def _clone(git: str, library: Library, destination: Path, branch: str) -> tuple[bool, str]:
    return _run_git(
        [
            git,
            "clone",
            "--depth",
            "1",
            "--branch",
            branch,
            "--single-branch",
            library.url,
            str(destination),
        ]
    )


def sync_library(library: Library, paths: AppPaths) -> SyncResult:
    """Clone or fast-reset the library's branch into the managed directory."""
    git = shutil.which("git")
    if not git:
        return SyncResult(
            False,
            "git が見つかりません。Git for Windows などをインストールして PATH を通してください。",
        )

    destination = library_dir(paths, library)
    if destination.parent != paths.libraries_dir:
        return SyncResult(False, "ライブラリの保存先が不正です。")

    branch = library.branch or "main"
    if (destination / ".git").is_dir():
        _run_git(
            [git, "-C", str(destination), "remote", "set-url", "origin", library.url]
        )
        ok, output = _run_git(
            [git, "-C", str(destination), "fetch", "--depth", "1", "origin", branch]
        )
        if not ok:
            return SyncResult(
                False,
                f"{branch} ブランチの取得に失敗しました。\n{output[-1200:]}",
                branch,
            )
        ok, output = _run_git(
            [git, "-C", str(destination), "reset", "--hard", "FETCH_HEAD"]
        )
        if not ok:
            return SyncResult(
                False,
                f"チェックアウトに失敗しました。\n{output[-1200:]}",
                branch,
            )
        used_branch = branch
    else:
        if destination.exists():
            shutil.rmtree(destination, ignore_errors=True)
        try:
            paths.libraries_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return SyncResult(False, f"保存先を作成できません: {exc}", branch)

        used_branch = branch
        ok, output = _clone(git, library, destination, branch)
        if not ok and branch == "main":
            # Some repositories still use master.
            shutil.rmtree(destination, ignore_errors=True)
            ok, output = _clone(git, library, destination, "master")
            if ok:
                used_branch = "master"
        if not ok:
            shutil.rmtree(destination, ignore_errors=True)
            return SyncResult(
                False,
                f"リポジトリを取得できませんでした。\n{output[-1200:]}",
                used_branch,
            )

    detected = library.include_dir or detect_include_subdir(destination)
    return SyncResult(
        True,
        f"{library.name} ({used_branch}) を取得しました",
        used_branch,
        detected,
    )


class _SyncWorker(QThread):
    completed = Signal(object)

    def __init__(self, library: Library, paths: AppPaths, parent=None) -> None:
        super().__init__(parent)
        self.library = library
        self.paths = paths

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            result = sync_library(self.library, self.paths)
        except Exception as exc:  # pragma: no cover - defensive
            result = SyncResult(False, f"同期中にエラーが発生しました: {exc}")
        self.completed.emit(result)


def sync_with_progress(
    parent, library: Library, paths: AppPaths
) -> SyncResult:
    progress = QProgressDialog(
        f"{library.name} を取得しています...", "", 0, 0, parent
    )
    progress.setWindowTitle("Git ライブラリ")
    progress.setCancelButton(None)
    progress.setWindowModality(Qt.WindowModality.ApplicationModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)

    result_holder: dict[str, SyncResult] = {}
    loop = QEventLoop()
    worker = _SyncWorker(library, paths)
    worker.completed.connect(lambda result: result_holder.setdefault("result", result))
    worker.completed.connect(lambda _result: loop.quit())
    progress.show()
    worker.start()
    loop.exec()
    worker.wait(5000)
    progress.close()
    return result_holder.get("result", SyncResult(False, "同期に失敗しました。"))


# ----------------------------------------------------------------------
# dialogs
# ----------------------------------------------------------------------
class AddLibraryDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Git ライブラリを追加")
        self.setMinimumWidth(560)
        self._library: Library | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.url_edit = QLineEdit(self)
        self.url_edit.setPlaceholderText(
            "https://github.com/Oxojo/cp-library.git"
        )
        layout.addWidget(QLabel("リポジトリ URL またはローカルパス", self))
        layout.addWidget(self.url_edit)

        self.branch_edit = QLineEdit("main", self)
        layout.addWidget(QLabel("ブランチ", self))
        layout.addWidget(self.branch_edit)

        self.include_edit = QLineEdit(self)
        self.include_edit.setPlaceholderText(
            "自動（include / library / リポジトリ直下）"
        )
        layout.addWidget(QLabel("include ディレクトリ（任意）", self))
        layout.addWidget(self.include_edit)

        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("URL から自動")
        layout.addWidget(QLabel("保存名（任意）", self))
        layout.addWidget(self.name_edit)

        note = QLabel(
            "取得先: ~/.kyopro_editor/libraries/<保存名>\n"
            "main ブランチを取得し、#include 挿入と -I を自動設定します。",
            self,
        )
        note.setObjectName("caption")
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("追加")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            QMessageBox.warning(self, "入力不足", "リポジトリ URL を入力してください。")
            return
        branch = self.branch_edit.text().strip() or "main"
        name = sanitize_name(
            self.name_edit.text().strip() or library_name_from_url(url)
        )
        include_dir = self.include_edit.text().strip().strip("/\\")
        self._library = Library(url, name, branch, include_dir)
        self.accept()

    def library(self) -> Library | None:
        return self._library


class LibraryManagerDialog(QDialog):
    def __init__(self, config: Config, paths: AppPaths, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ライブラリの管理")
        self.setMinimumSize(680, 420)
        self._config = config
        self._paths = paths
        self._libraries = library_list(config)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.list_widget = QListWidget(self)
        layout.addWidget(self.list_widget, 1)

        self.details = QLabel("", self)
        self.details.setObjectName("caption")
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.details)

        buttons = QHBoxLayout()
        add_button = QPushButton("追加...", self)
        update_button = QPushButton("更新", self)
        remove_button = QPushButton("削除", self)
        folder_button = QPushButton("フォルダを開く", self)
        close_button = QPushButton("閉じる", self)
        add_button.clicked.connect(self._on_add)
        update_button.clicked.connect(self._on_update)
        remove_button.clicked.connect(self._on_remove)
        folder_button.clicked.connect(self._on_open_folder)
        close_button.clicked.connect(self.accept)
        buttons.addWidget(add_button)
        buttons.addWidget(update_button)
        buttons.addWidget(remove_button)
        buttons.addWidget(folder_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self.list_widget.currentRowChanged.connect(self._update_details)
        self._refresh()

    # ------------------------------------------------------------------
    def _refresh(self) -> None:
        self.list_widget.clear()
        for library in self._libraries:
            item = QListWidgetItem(
                f"{library.name}  ({library.branch})"
            )
            item.setToolTip(library.url)
            item.setData(Qt.ItemDataRole.UserRole, library)
            self.list_widget.addItem(item)
        if self._libraries:
            self.list_widget.setCurrentRow(0)
        self._update_details()

    def _selected(self) -> Library | None:
        item = self.list_widget.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _update_details(self, *_args) -> None:
        library = self._selected()
        if library is None:
            self.details.setText("ライブラリが登録されていません。")
            return
        destination = library_dir(self._paths, library)
        root = include_root(self._paths, library)
        self.details.setText(
            f"URL: {library.url}\n"
            f"保存先: {destination}\n"
            f"include: {root if root is not None else '（未取得）'}"
        )

    def _save(self) -> None:
        self._config.set_libraries(
            [library_to_dict(library) for library in self._libraries]
        )
        self._config.save()

    def _on_add(self) -> None:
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

        result = sync_with_progress(self, library, self._paths)
        if not result.ok:
            QMessageBox.critical(self, "取得に失敗", result.message)
            return
        library = Library(
            url=library.url,
            name=library.name,
            branch=result.branch,
            include_dir=library.include_dir or result.include_dir,
        )
        self._libraries.append(library)
        self._save()
        self._refresh()

    def _on_update(self) -> None:
        library = self._selected()
        if library is None:
            return
        result = sync_with_progress(self, library, self._paths)
        if not result.ok:
            QMessageBox.critical(self, "更新に失敗", result.message)
            return
        index = self._libraries.index(library)
        self._libraries[index] = Library(
            url=library.url,
            name=library.name,
            branch=result.branch,
            include_dir=library.include_dir or result.include_dir,
        )
        self._save()
        self._refresh()
        QMessageBox.information(self, "更新完了", result.message)

    def _on_remove(self) -> None:
        library = self._selected()
        if library is None:
            return
        answer = QMessageBox.question(
            self,
            "ライブラリを削除",
            f"{library.name} を削除しますか？\n"
            "取得済みのローカルファイルも削除されます。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._libraries.remove(library)
        self._save()
        shutil.rmtree(library_dir(self._paths, library), ignore_errors=True)
        self._refresh()

    def _on_open_folder(self) -> None:
        library = self._selected()
        if library is None:
            return
        destination = library_dir(self._paths, library)
        if not destination.is_dir():
            QMessageBox.information(
                self, "未取得", "このライブラリはまだ取得されていません。"
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(destination)))


class LibraryPalette(QDialog):
    """Searchable header picker."""

    def __init__(self, headers: list[LibraryHeader], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ライブラリから挿入")
        self.setMinimumSize(680, 500)
        self._headers = list(headers)
        self._preview_cache: dict[Path, str] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("ヘッダ名 / パス / ライブラリ名で検索")
        self.search_edit.setClearButtonEnabled(True)
        layout.addWidget(self.search_edit)

        self.list_widget = QListWidget(self)
        layout.addWidget(self.list_widget, 1)

        self.path_label = QLabel("", self)
        self.path_label.setObjectName("caption")
        layout.addWidget(self.path_label)

        self.preview = QPlainTextEdit(self)
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(180)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(10)
        self.preview.setFont(font)
        layout.addWidget(self.preview)

        hint = QLabel(
            "選択すると #include 行を既存の include 群の下に挿入します。"
            "-I は実行・構文チェックに自動設定されます。",
            self,
        )
        hint.setObjectName("caption")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("挿入")
        self._ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self._accept_selected)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.search_edit.textChanged.connect(self._filter)
        self.search_edit.returnPressed.connect(self._accept_selected)
        self.list_widget.itemDoubleClicked.connect(
            lambda _item: self._accept_selected()
        )
        self.list_widget.currentRowChanged.connect(self._update_preview)

        self._filter("")
        self.search_edit.setFocus()

    def selected_header(self) -> LibraryHeader | None:
        item = self.list_widget.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _filter(self, text: str) -> None:
        query = text.strip().lower()
        self.list_widget.clear()
        for header in self._headers:
            haystack = f"{header.library} {header.relative}".lower()
            if query and query not in haystack:
                continue
            item = QListWidgetItem(f"{header.library}  —  {header.relative}")
            item.setData(Qt.ItemDataRole.UserRole, header)
            item.setToolTip(str(header.path))
            self.list_widget.addItem(item)
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)
        self._update_preview()
        self._ok_button.setEnabled(self.list_widget.count() > 0)

    def _update_preview(self) -> None:
        header = self.selected_header()
        if header is None:
            self.path_label.setText("")
            self.preview.clear()
            return
        self.path_label.setText(str(header.path))
        preview = self._preview_cache.get(header.path)
        if preview is None:
            preview = _read_preview(header.path)
            self._preview_cache[header.path] = preview
        self.preview.setPlainText(preview)

    def _accept_selected(self) -> None:
        if self.selected_header() is not None:
            self.accept()


class LibraryViewer(QDialog):
    """Non-modal window for browsing fetched library headers."""

    def __init__(
        self,
        headers: list[LibraryHeader],
        *,
        on_insert,
        on_open,
        theme: str = "dark",
        font_family: str = "Cascadia Code",
        font_size: int = 12,
        tab_width: int = 4,
        ligatures: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("ライブラリビューア")
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setModal(False)
        self.resize(1080, 720)
        self._headers = list(headers)
        self._on_insert = on_insert
        self._on_open = on_open
        self._theme = theme

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("ヘッダ名 / パス / ライブラリ名で検索")
        self.search_edit.setClearButtonEnabled(True)
        layout.addWidget(self.search_edit)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        splitter.addWidget(self.tree)

        right = QWidget(self)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)
        self.path_label = QLabel("ヘッダを選択してください", right)
        self.path_label.setObjectName("caption")
        self.path_label.setWordWrap(True)
        right_layout.addWidget(self.path_label)

        self.editor = CodeEditor(right)
        self.editor.setReadOnly(True)
        self.editor.setAcceptDrops(False)
        self.editor.set_editor_font(
            font_family, font_size, tab_width, ligatures=ligatures
        )
        self.editor.set_theme(theme)
        self.highlighter = CppHighlighter(self.editor.document(), theme)
        right_layout.addWidget(self.editor, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([320, 760])
        layout.addWidget(splitter, 1)

        bottom = QHBoxLayout()
        self.status_label = QLabel("", self)
        self.status_label.setObjectName("caption")
        bottom.addWidget(self.status_label, 1)
        insert_button = QPushButton("include を挿入", self)
        insert_button.clicked.connect(self._insert_selected)
        open_button = QPushButton("エディターで開く", self)
        open_button.clicked.connect(self._open_selected)
        close_button = QPushButton("閉じる", self)
        close_button.clicked.connect(self.close)
        bottom.addWidget(insert_button)
        bottom.addWidget(open_button)
        bottom.addWidget(close_button)
        layout.addLayout(bottom)

        self.search_edit.textChanged.connect(self._filter)
        self.tree.currentItemChanged.connect(self._on_current_changed)
        self.tree.itemDoubleClicked.connect(self._on_double_clicked)
        self._build_tree()
        self.search_edit.setFocus()

    # ------------------------------------------------------------------
    def _build_tree(self) -> None:
        selected = self._selected_header()
        selected_path = str(selected.path) if selected is not None else ""
        self.tree.clear()

        counts: dict[str, int] = {}
        for header in self._headers:
            counts[header.library] = counts.get(header.library, 0) + 1

        groups: dict[str, QTreeWidgetItem] = {}
        for header in self._headers:
            group = groups.get(header.library)
            if group is None:
                group = QTreeWidgetItem(
                    [f"{header.library} ({counts[header.library]})"]
                )
                font = group.font(0)
                font.setBold(True)
                group.setFont(0, font)
                group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                group.setExpanded(True)
                self.tree.addTopLevelItem(group)
                groups[header.library] = group
            item = QTreeWidgetItem([header.relative])
            item.setData(0, Qt.ItemDataRole.UserRole, header)
            item.setToolTip(0, str(header.path))
            group.addChild(item)

        self.tree.expandAll()
        self._filter(self.search_edit.text())
        if selected_path:
            self._select_path(selected_path)
        if self._selected_header() is None:
            first = self._first_visible_header_item()
            if first is not None:
                self.tree.setCurrentItem(first)

    def _selected_header(self) -> LibraryHeader | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        return item.data(0, Qt.ItemDataRole.UserRole)

    def _first_visible_header_item(self) -> QTreeWidgetItem | None:
        for index in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(index)
            if group.isHidden():
                continue
            for child_index in range(group.childCount()):
                child = group.child(child_index)
                if not child.isHidden():
                    return child
        return None

    def _select_path(self, path: str) -> None:
        for index in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(index)
            for child_index in range(group.childCount()):
                child = group.child(child_index)
                header = child.data(0, Qt.ItemDataRole.UserRole)
                if header is not None and str(header.path) == path:
                    self.tree.setCurrentItem(child)
                    self.tree.scrollToItem(child)
                    return

    def _filter(self, text: str) -> None:
        query = text.strip().lower()
        current = self.tree.currentItem()
        for index in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(index)
            visible = 0
            for child_index in range(group.childCount()):
                child = group.child(child_index)
                header = child.data(0, Qt.ItemDataRole.UserRole)
                haystack = f"{header.library} {header.relative}".lower()
                match = not query or query in haystack
                child.setHidden(not match)
                if match:
                    visible += 1
            group.setHidden(visible == 0)
            if query and visible:
                group.setExpanded(True)

        if current is not None and current.isHidden():
            first = self._first_visible_header_item()
            self.tree.setCurrentItem(first)
        if self._first_visible_header_item() is None:
            self.path_label.setText("該当するヘッダがありません")
            self.editor.clear()
            self.status_label.setText("")

    def _on_current_changed(self, current, _previous) -> None:
        header = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        if header is None:
            self.path_label.setText("ヘッダを選択してください")
            self.editor.clear()
            self.status_label.setText("")
            return
        try:
            text = read_viewable_text(header.path)
        except (OSError, BinaryFileError, FileTooLargeError) as exc:
            text = f"（表示できません: {exc}）"
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.editor.setTextCursor(cursor)
        self.editor.verticalScrollBar().setValue(0)
        self.path_label.setText(str(header.path))
        self.path_label.setToolTip(str(header.path))
        self.status_label.setText(include_line(header))

    def _on_double_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        if item.data(0, Qt.ItemDataRole.UserRole) is not None:
            self._open_selected()

    def _insert_selected(self) -> None:
        header = self._selected_header()
        if header is None:
            return
        message = self._on_insert(header)
        if message:
            self.status_label.setText(message)

    def _open_selected(self) -> None:
        header = self._selected_header()
        if header is None:
            return
        message = self._on_open(header)
        if message:
            self.status_label.setText(message)

    # ------------------------------------------------------------------
    def reload(self, headers: list[LibraryHeader]) -> None:
        self._headers = list(headers)
        self._build_tree()

    def apply_theme(self, name: str) -> None:
        self._theme = name
        self.editor.set_theme(name)
        self.highlighter.set_theme(name)

    def apply_font(
        self, family: str, size: int, tab_width: int, ligatures: bool = True
    ) -> None:
        self.editor.set_editor_font(
            family, size, tab_width, ligatures=ligatures
        )


def _read_preview(path: Path) -> str:
    try:
        data = path.read_bytes()[:PREVIEW_BYTES]
    except OSError as exc:
        return f"（読み込めません: {exc}）"
    for encoding in ("utf-8-sig", "cp932"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        return text
    return data.decode("utf-8", errors="replace")
