from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PySide6.QtGui import QTextCursor

from kyopro_editor.config import Config
from kyopro_editor.editor import CodeEditor
from kyopro_editor.libraries import (
    Library,
    LibraryHeader,
    LibraryPalette,
    detect_include_subdir,
    include_insert_plan,
    include_line,
    include_root,
    insert_include,
    library_dir,
    library_name_from_url,
    load_headers,
    sanitize_name,
    sync_library,
    sync_with_progress,
)
from kyopro_editor.main_window import MainWindow
from kyopro_editor.paths import AppPaths


def dispose_window(window) -> None:
    window._autosave_timer.stop()
    window._stdin_timer.stop()
    window._lint_timer.stop()
    window._pch_timer.stop()
    pch_worker = window._pch_worker
    if pch_worker is not None and pch_worker.isRunning():
        pch_worker.request_cancel()
        pch_worker.wait(3000)
    lint_worker = window._lint_worker
    if lint_worker is not None and lint_worker.isRunning():
        lint_worker.request_cancel()
        lint_worker.wait(3000)
    window.deleteLater()


def test_name_helpers():
    assert library_name_from_url("https://github.com/Oxojo/cp-library.git") == "cp-library"
    assert library_name_from_url("C:\\work\\my-lib") == "my-lib"
    assert sanitize_name("my lib!") == "my-lib"
    assert sanitize_name("...") == "library"


def test_include_dir_detection(tmp_path):
    library_path = tmp_path / "lib"
    (library_path / "include").mkdir(parents=True)
    assert detect_include_subdir(library_path) == "include"

    other = tmp_path / "other"
    (other / "library").mkdir(parents=True)
    assert detect_include_subdir(other) == "library"

    plain = tmp_path / "plain"
    plain.mkdir()
    assert detect_include_subdir(plain) == ""


def test_include_root_and_header_scan(tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    library = Library("url", "lib1", "main", "")
    clone = library_dir(paths, library)
    (clone / "library" / "sub").mkdir(parents=True)
    (clone / "library" / "a.hpp").write_text("// a\n", encoding="utf-8")
    (clone / "library" / "sub" / "b.h").write_text("// b\n", encoding="utf-8")
    (clone / "library" / "notes.txt").write_text("x\n", encoding="utf-8")
    (clone / "verify").mkdir()
    (clone / "verify" / "test.cpp").write_text("int main(){}\n", encoding="utf-8")

    root = include_root(paths, library)
    assert root == (clone / "library").resolve() or root == clone / "library"

    headers = load_headers(paths, [library])
    assert sorted(header.relative for header in headers) == ["a.hpp", "sub/b.h"]
    assert include_line(headers[0]) in (
        "#include <a.hpp>",
        "#include <sub/b.h>",
    )

    explicit_root = Library("url", "lib1", "main", ".")
    assert include_root(paths, explicit_root) == clone


def test_include_insert_plan():
    text = "#include <bits/stdc++.h>\n#include <vector>\n\nint main() {}\n"
    plan = include_insert_plan(text, "#include <foo.hpp>")
    assert plan is not None
    position, insertion = plan
    assert position == len("#include <bits/stdc++.h>\n#include <vector>\n")
    assert insertion == "#include <foo.hpp>\n"

    no_includes = include_insert_plan("int main() {}\n", "#include <foo.hpp>")
    assert no_includes == (0, "#include <foo.hpp>\n")

    at_eof = include_insert_plan("#include <a>", "#include <b>")
    assert at_eof == (len("#include <a>"), "\n#include <b>\n")

    duplicate = include_insert_plan(
        "#include <a>\n#include <foo.hpp>\n", "#include <foo.hpp>"
    )
    assert duplicate is None


def test_insert_include_in_editor(qapp):
    editor = CodeEditor()
    try:
        editor.setPlainText("#include <a>\n\nint main() {}\n")
        cursor = editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        editor.setTextCursor(cursor)

        header = LibraryHeader("lib", "foo/bar.hpp", Path("bar.hpp"))
        assert insert_include(editor, header) is True
        assert (
            editor.toPlainText()
            == "#include <a>\n#include <foo/bar.hpp>\n\nint main() {}\n"
        )
        assert insert_include(editor, header) is False
    finally:
        editor.deleteLater()


def test_palette_filters_library_headers(qapp, tmp_path):
    path = tmp_path / "FenwickTree.hpp"
    path.write_text("// fenwick\n", encoding="utf-8")
    headers = [
        LibraryHeader("cp-library", "structure/FenwickTree.hpp", path),
        LibraryHeader("cp-library", "math/modint.hpp", path),
    ]
    dialog = LibraryPalette(headers)
    try:
        assert dialog.list_widget.count() == 2
        dialog.search_edit.setText("fenwick")
        assert dialog.list_widget.count() == 1
        selected = dialog.selected_header()
        assert selected is not None
        assert selected.relative == "structure/FenwickTree.hpp"
        assert "fenwick" in dialog.preview.toPlainText()

        dialog.search_edit.setText("no-such-header")
        assert dialog.list_widget.count() == 0
    finally:
        dialog.deleteLater()


def test_config_libraries_defaults_and_sanitizing(tmp_path):
    paths = AppPaths(tmp_path / "home")
    config = Config(paths)
    assert config.libraries_enabled is False
    assert config.libraries == []

    config.libraries_enabled = True
    config.set_libraries(
        [
            {
                "url": "https://example.com/a.git",
                "name": "a",
                "branch": "main",
                "include_dir": "include",
            },
            {"url": "", "name": "bad"},
            {"url": "https://example.com/a.git", "name": "a"},
            {"url": "https://example.com/b.git", "name": "b", "branch": ""},
        ]
    )
    config.save()

    reloaded = Config.load(paths)
    assert reloaded.libraries_enabled is True
    libraries = reloaded.libraries
    assert [entry["name"] for entry in libraries] == ["a", "b"]
    assert libraries[0]["include_dir"] == "include"
    assert libraries[1]["branch"] == "main"


def test_effective_compiler_flags_follow_toggle(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    config = Config(paths)
    window = MainWindow(paths, config)
    try:
        library = Library("url", "testlib", "main", "library")
        clone = library_dir(paths, library)
        (clone / "library").mkdir(parents=True)
        config.set_libraries(
            [
                {
                    "url": library.url,
                    "name": library.name,
                    "branch": library.branch,
                    "include_dir": library.include_dir,
                }
            ]
        )

        config.libraries_enabled = False
        window._reload_libraries()
        assert "-I" not in window._effective_compiler_flags()
        assert window._library_menu.menuAction().isVisible() is False
        assert window._library_palette_action.isEnabled() is False

        config.libraries_enabled = True
        window._reload_libraries()
        window._update_library_menu()
        flags = window._effective_compiler_flags()
        assert "-I" in flags
        assert str(clone / "library") in flags
        assert window._library_menu.menuAction().isVisible() is True
        assert window._library_palette_action.isEnabled() is True
    finally:
        dispose_window(window)


def _git(*args, cwd=None):
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _commit(repo: Path, message: str) -> None:
    _git("add", "-A", cwd=repo)
    _git(
        "-c",
        "user.email=test@example.com",
        "-c",
        "user.name=Tester",
        "commit",
        "-m",
        message,
        cwd=repo,
    )


needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
needs_gpp = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ is required")


@needs_git
def test_sync_library_clones_and_updates(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    _git("init", "-b", "main", cwd=source)
    (source / "library").mkdir()
    header = source / "library" / "a.hpp"
    header.write_text("// v1\n", encoding="utf-8")
    _commit(source, "v1")

    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    library = Library(str(source), "testlib", "main", "")

    result = sync_library(library, paths)
    assert result.ok, result.message
    assert result.branch == "main"
    assert result.include_dir == "library"

    clone_header = library_dir(paths, library) / "library" / "a.hpp"
    assert clone_header.read_text(encoding="utf-8") == "// v1\n"

    header.write_text("// v2\n", encoding="utf-8")
    _commit(source, "v2")
    result = sync_library(library, paths)
    assert result.ok, result.message
    assert clone_header.read_text(encoding="utf-8") == "// v2\n"


@needs_git
def test_sync_library_falls_back_to_master(tmp_path):
    source = tmp_path / "source-master"
    source.mkdir()
    _git("init", "-b", "master", cwd=source)
    (source / "include").mkdir()
    (source / "include" / "x.hpp").write_text("// x\n", encoding="utf-8")
    _commit(source, "x")

    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    library = Library(str(source), "masterlib", "main", "")

    result = sync_library(library, paths)
    assert result.ok, result.message
    assert result.branch == "master"
    assert result.include_dir == "include"


def test_main_window_inserts_library_include(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    window = MainWindow(paths, Config(paths))
    try:
        window.new_file()
        window.editor.setPlainText(
            "#include <bits/stdc++.h>\n\nint main() { return 0; }\n"
        )
        header = LibraryHeader("lib", "math/modint.hpp", tmp_path / "modint.hpp")

        window._insert_library_header(window.editor, header)
        text = window.editor.toPlainText()
        assert "#include <math/modint.hpp>" in text
        assert text.index("#include <math/modint.hpp>") < text.index(
            "int main()"
        )

        window._insert_library_header(window.editor, header)
        assert text.count("#include <math/modint.hpp>") == 1
    finally:
        dispose_window(window)


@needs_git
def test_sync_with_progress(qapp, tmp_path):
    source = tmp_path / "progress-source"
    source.mkdir()
    _git("init", "-b", "main", cwd=source)
    (source / "library").mkdir()
    (source / "library" / "p.hpp").write_text("// p\n", encoding="utf-8")
    _commit(source, "p")

    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    library = Library(str(source), "progresslib", "main", "")

    result = sync_with_progress(None, library, paths)
    assert result.ok, result.message
    assert (library_dir(paths, library) / "library" / "p.hpp").is_file()


def test_library_viewer_shows_header_and_uses_callbacks(qapp, tmp_path):
    from kyopro_editor.libraries import LibraryViewer

    path_a = tmp_path / "a.hpp"
    path_a.write_text("// alpha\n", encoding="utf-8")
    path_b = tmp_path / "b.hpp"
    path_b.write_text("// beta\n", encoding="utf-8")
    headers = [
        LibraryHeader("lib", "a.hpp", path_a),
        LibraryHeader("lib", "b.hpp", path_b),
    ]

    calls: list[tuple[str, str]] = []

    def on_insert(header):
        calls.append(("insert", header.relative))
        return "inserted!"

    def on_open(header):
        calls.append(("open", header.relative))
        return "opened!"

    viewer = LibraryViewer(
        headers,
        on_insert=on_insert,
        on_open=on_open,
        theme="dark",
        font_family="Consolas",
        font_size=11,
        tab_width=4,
    )
    try:
        assert viewer.tree.topLevelItemCount() == 1
        group = viewer.tree.topLevelItem(0)
        assert group.childCount() == 2
        assert "alpha" in viewer.editor.toPlainText()

        viewer._insert_selected()
        assert calls[-1] == ("insert", "a.hpp")
        assert "inserted!" in viewer.status_label.text()

        viewer._open_selected()
        assert calls[-1] == ("open", "a.hpp")
        assert "opened!" in viewer.status_label.text()

        viewer.search_edit.setText("b.hpp")
        assert group.isHidden() is False
        assert "beta" in viewer.editor.toPlainText()

        viewer.search_edit.setText("no-such-header")
        assert group.isHidden() is True

        viewer.apply_theme("light")
        viewer.apply_font("Consolas", 12, 4)
    finally:
        viewer.deleteLater()


@needs_git
@needs_gpp
def test_compiles_against_synced_library(qapp, tmp_path):
    import time

    source = tmp_path / "sum-source"
    source.mkdir()
    _git("init", "-b", "main", cwd=source)
    (source / "library").mkdir()
    (source / "library" / "sum.hpp").write_text(
        "#pragma once\ninline int add(int a, int b) { return a + b; }\n",
        encoding="utf-8",
    )
    _commit(source, "sum")

    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    library = Library(str(source), "sumlib", "main", "")
    result = sync_library(library, paths)
    assert result.ok, result.message

    config = Config(paths)
    config.libraries_enabled = True
    config.set_libraries(
        [
            {
                "url": library.url,
                "name": library.name,
                "branch": result.branch,
                "include_dir": result.include_dir,
            }
        ]
    )
    config.save()

    main_source = tmp_path / "main.cpp"
    main_source.write_text(
        "#include <iostream>\n#include <sum.hpp>\n"
        "int main() { std::cout << add(2, 3) << '\\n'; }\n",
        encoding="utf-8",
    )

    window = MainWindow(paths, config)
    try:
        window.open_file(main_source)
        window.stdin_edit.setPlainText("")
        window._start_run()
        deadline = time.time() + 60
        while window.running and time.time() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()

        assert not window.running
        assert "正常終了" in window._status_value.text()
        assert window.output_edit.toPlainText().strip() == "5"

        window._open_library_viewer()
        assert window._library_viewer is not None
        assert window._library_viewer.tree.topLevelItemCount() >= 1
        window._library_viewer.close()
    finally:
        dispose_window(window)
