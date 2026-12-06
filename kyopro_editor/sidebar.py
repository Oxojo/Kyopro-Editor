"""Folder tree sidebar (Sublime-style FOLDERS panel)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDir, QModelIndex, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileSystemModel,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)


class FolderSidebar(QWidget):
    file_clicked = Signal(str)
    open_folder_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self._folder: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget(self)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(10, 8, 6, 0)
        header_layout.setSpacing(4)

        self._title = QLabel("FOLDERS", header)
        self._title.setObjectName("sidebarTitle")
        header_layout.addWidget(self._title, 1)

        self._open_button = QToolButton(header)
        self._open_button.setText("📂")
        self._open_button.setToolTip("別のフォルダを開く")
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.clicked.connect(self.open_folder_requested)
        header_layout.addWidget(self._open_button)

        self._refresh_button = QToolButton(header)
        self._refresh_button.setText("⟳")
        self._refresh_button.setToolTip("ツリーを再読み込み")
        self._refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_button.clicked.connect(self.refresh)
        header_layout.addWidget(self._refresh_button)
        layout.addWidget(header)

        self._path_label = QLabel("フォルダ未選択", self)
        self._path_label.setObjectName("sidebarPath")
        self._path_label.setMaximumHeight(22)
        layout.addWidget(self._path_label)

        self._model = QFileSystemModel(self)
        self._model.setFilter(
            QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot | QDir.Filter.Hidden
        )
        self._model.setReadOnly(True)
        self._model.setRootPath("")

        self._view = QTreeView(self)
        self._view.setObjectName("folderTree")
        self._view.setModel(self._model)
        self._view.setHeaderHidden(True)
        self._view.setAnimated(False)
        self._view.setUniformRowHeights(True)
        self._view.setIndentation(14)
        self._view.setIconSize(QSize(16, 16))
        self._view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._view.setExpandsOnDoubleClick(True)
        self._view.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._view.setSortingEnabled(True)
        self._view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        for column in range(1, self._model.columnCount()):
            self._view.setColumnHidden(column, True)
        self._view.clicked.connect(self._on_clicked)
        self._view.activated.connect(self._on_activated)

        self._empty = QWidget(self)
        empty_layout = QVBoxLayout(self._empty)
        empty_layout.setContentsMargins(14, 24, 14, 14)
        empty_layout.setSpacing(10)
        hint = QLabel("フォルダを開くと\nファイル一覧が表示されます", self._empty)
        hint.setObjectName("sidebarEmpty")
        hint.setWordWrap(True)
        empty_layout.addWidget(hint)
        open_button = QPushButton("フォルダを開く", self._empty)
        open_button.setObjectName("ghostButton")
        open_button.clicked.connect(self.open_folder_requested)
        empty_layout.addWidget(open_button)
        empty_layout.addStretch(1)

        self._stack = QStackedWidget(self)
        self._stack.addWidget(self._empty)
        self._stack.addWidget(self._view)
        layout.addWidget(self._stack, 1)

    # ------------------------------------------------------------------
    @property
    def folder(self) -> Path | None:
        return self._folder

    def set_folder(self, path: Path) -> bool:
        path = Path(path).expanduser()
        if not path.is_dir():
            return False
        path = path.resolve()
        self._folder = path
        self._model.setRootPath(str(path))
        self._view.setRootIndex(self._model.index(str(path)))
        self._path_label.setText(path.name or str(path))
        self._path_label.setToolTip(str(path))
        self._open_button.setVisible(True)
        self._refresh_button.setVisible(True)
        self._stack.setCurrentWidget(self._view)
        return True

    def clear(self) -> None:
        self._folder = None
        self._path_label.setText("フォルダ未選択")
        self._path_label.setToolTip("")
        self._stack.setCurrentWidget(self._empty)

    def refresh(self) -> None:
        if self._folder is None:
            return
        self._model.setRootPath("")
        self._model.setRootPath(str(self._folder))
        self._view.setRootIndex(self._model.index(str(self._folder)))

    def focus_tree(self) -> None:
        self._view.setFocus()

    def reveal(self, path: Path) -> None:
        """Select a file in the tree (used when its tab becomes active)."""
        if self._folder is None:
            return
        try:
            target = Path(path).resolve()
        except OSError:
            return
        if not target.is_relative_to(self._folder):
            return
        index = self._model.index(str(target))
        if not index.isValid():
            return
        parents = []
        parent = index.parent()
        while parent.isValid():
            parents.append(parent)
            parent = parent.parent()
        for item in reversed(parents):
            self._view.expand(item)
        self._view.setCurrentIndex(index)
        self._view.scrollTo(index)

    # ------------------------------------------------------------------
    def _on_clicked(self, index: QModelIndex) -> None:
        info = self._model.fileInfo(index)
        if info.isFile():
            self.file_clicked.emit(info.absoluteFilePath())

    def _on_activated(self, index: QModelIndex) -> None:
        info = self._model.fileInfo(index)
        if info.isFile():
            self.file_clicked.emit(info.absoluteFilePath())
