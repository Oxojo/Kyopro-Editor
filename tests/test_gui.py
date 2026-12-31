from __future__ import annotations

import os
import shutil
import time

import pytest

from kyopro_editor.config import Config
from kyopro_editor.fsutil import write_text_atomic
from kyopro_editor.main_window import MainWindow
from kyopro_editor.paths import AppPaths

needs_gpp = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ is required")

SUM_PROGRAM = """#include <iostream>
int main() {
    int n;
    std::cin >> n;
    long long total = 0;
    for (int i = 0; i < n; ++i) {
        long long x;
        std::cin >> x;
        total += x;
    }
    std::cout << total << "\\n";
}
"""


def dispose_window(win: MainWindow) -> None:
    win._autosave_timer.stop()
    win._stdin_timer.stop()
    win._lint_timer.stop()
    win._pch_timer.stop()
    pch_worker = win._pch_worker
    if pch_worker is not None and pch_worker.isRunning():
        pch_worker.request_cancel()
        pch_worker.wait(3000)
    worker = win._lint_worker
    if worker is not None and worker.isRunning():
        worker.request_cancel()
        worker.wait(3000)
    sample_worker = win._sample_worker
    if sample_worker is not None and sample_worker.isRunning():
        sample_worker.request_cancel()
        sample_worker.wait(3000)
    import_worker = win._import_worker
    if import_worker is not None and import_worker.isRunning():
        import_worker.wait(2000)
    win.deleteLater()


@pytest.fixture()
def window(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    config = Config(paths)
    win = MainWindow(paths, config)
    yield win
    dispose_window(win)


def replace_editor_text(window: MainWindow, text: str) -> None:
    """Simulate a user editing: setPlainText() would reset the modified flag."""
    window.editor.selectAll()
    window.editor.insertPlainText(text)


def test_new_file_uses_template_and_saves_draft(window):
    window.new_file()
    assert "#include <bits/stdc++.h>" in window.editor.toPlainText()
    assert "\tios::sync_with_stdio" in window.editor.toPlainText()
    assert window.currentPath() is None

    text = "#include <iostream>\nint main() { return 0; }\n"
    replace_editor_text(window, text)
    assert window.editor.document().isModified()
    assert window.save_now(reason="debounce") is True
    assert window.paths.draft_file.read_text(encoding="utf-8") == text


def test_new_file_uses_saved_template_and_marker(window):
    from kyopro_editor.templates import save_template

    template = "// my template\nint main() {\n\t$0\n}\n"
    save_template(window.paths.template_file, template)
    window.new_file()
    assert window.editor.toPlainText() == "// my template\nint main() {\n\t\n}\n"
    assert window.editor.textCursor().position() == template.index("$0")


def test_save_current_as_template_and_reset(window, tmp_path):
    from kyopro_editor.templates import DEFAULT_TEMPLATE, load_template

    source = tmp_path / "main.cpp"
    code = "// saved-template\nint main() { return 0; }\n"
    write_text_atomic(source, code)
    assert window.open_file(source) is True
    assert window._save_current_as_template() is True
    assert load_template(window.paths.template_file) == code

    # The template tab, if open, is kept in sync with the saved content.
    window._open_template_file()
    assert window.currentPath() == window.paths.template_file.resolve()
    window.open_file(source)
    assert window._save_current_as_template() is True
    template_doc = window._find_document(window.paths.template_file)
    assert template_doc is not None
    assert template_doc.editor.toPlainText() == code

    assert window._reset_template() is True
    assert load_template(window.paths.template_file) == DEFAULT_TEMPLATE
    assert template_doc.editor.toPlainText() == DEFAULT_TEMPLATE


def test_import_problem_uses_saved_template(window, tmp_path):
    from kyopro_editor.problems import Problem, SampleCase
    from kyopro_editor.templates import save_template

    save_template(window.paths.template_file, "// problem template\nint main() { $0 }\n")
    problem = Problem(
        platform="atcoder",
        url="https://atcoder.jp/contests/abc999/tasks/abc999_a",
        title="A - Template",
        slug="abc999_a",
        samples=(SampleCase("Sample 1", "", ""),),
    )
    directory = window._apply_problem_import(problem)
    assert (directory / "main.cpp").read_text(encoding="utf-8") == (
        "// problem template\nint main() {  }\n"
    )


def test_open_then_autosave_writes_file(window, tmp_path):
    source = tmp_path / "main.cpp"
    write_text_atomic(source, "int main() { return 0; }\n")

    assert window.open_file(source) is True
    assert window.currentPath() == source
    assert window.config.last_opened_file == str(source)

    replace_editor_text(window, "int main() { return 1; }\n")
    assert window.save_now(reason="debounce") is True
    assert source.read_text(encoding="utf-8") == "int main() { return 1; }\n"


def test_external_change_pauses_autosave_until_resolved(window, tmp_path):
    source = tmp_path / "main.cpp"
    write_text_atomic(source, "int main() { return 0; }\n")
    assert window.open_file(source) is True

    replace_editor_text(window, "int main() { return 7; }\n")

    # Simulate another editor writing the file behind our back.
    write_text_atomic(source, "int main() { return 9; }\n")
    future = time.time() + 30
    os.utime(source, (future, future))

    assert window.save_now(reason="debounce") is False
    assert window.conflict is True
    assert source.read_text(encoding="utf-8") == "int main() { return 9; }\n"

    window._on_overwrite_clicked()
    assert window.conflict is False
    assert source.read_text(encoding="utf-8") == "int main() { return 7; }\n"


def test_stdin_and_session_are_persisted(window, tmp_path):
    window.stdin_edit.setPlainText("5\n1 2 3 4 5\n")
    window._save_stdin()
    assert window.paths.stdin_file.read_text(encoding="utf-8") == "5\n1 2 3 4 5\n"

    source = tmp_path / "session.cpp"
    write_text_atomic(source, "int main() {}\n")
    window.open_file(source)
    window._save_session()

    reloaded = Config.load(window.paths)
    assert reloaded.last_opened_file == str(source)
    assert reloaded.window_width >= 800


def test_session_restore(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    source = tmp_path / "restored.cpp"
    write_text_atomic(source, "int main() { return 42; }\n")
    write_text_atomic(paths.stdin_file, "hello\n")

    config = Config(paths)
    config.last_opened_file = str(source)
    config.save()

    win = MainWindow(paths, Config.load(paths))
    try:
        assert win.currentPath() == source
        assert "return 42" in win.editor.toPlainText()
        assert win.stdin_edit.toPlainText() == "hello\n"
    finally:
        dispose_window(win)


def test_draft_is_restored_on_next_launch(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()

    first = MainWindow(paths, Config(paths))
    try:
        first.new_file()
        replace_editor_text(first, "int main() { return 11; }\n")
        assert first.save_now(reason="debounce") is True
        assert first.config.last_opened_file == ""
        first._save_session()
    finally:
        dispose_window(first)

    second = MainWindow(paths, Config.load(paths))
    try:
        assert second.currentPath() is None
        assert "return 11" in second.editor.toPlainText()
        assert second.editor.document().isModified() is False
    finally:
        dispose_window(second)


def test_format_output_for_each_status(window):
    from kyopro_editor.runner import RunResult

    ce = window._format_output(
        RunResult(status="CE", compile_ms=120, stderr="main.cpp:1: error: nope")
    )
    assert ce.startswith("=== コンパイルエラー ===")
    assert "error: nope" in ce

    tle = window._format_output(
        RunResult(status="TLE", elapsed_ms=3000, stdout="partial", message="実行時間が上限 (3000 ms) を超えたため強制終了しました")
    )
    assert "partial" in tle
    assert "実行時間が上限" in tle

    empty = window._format_output(RunResult(status="OK", exit_code=0))
    assert empty == "(出力なし)"

    error = window._format_output(RunResult(status="ERROR", message="コマンドが見つかりません: g++"))
    assert "コマンドが見つかりません" in error


def test_edit_actions_dispatch_to_last_focused_text_widget(window):
    window.new_file()
    window.stdin_edit.setPlainText("stdin text")
    window._last_text_focus = window.stdin_edit
    window._do_select_all()
    assert window.stdin_edit.textCursor().hasSelection()
    assert not window.editor.textCursor().hasSelection()


def test_folder_tree_and_multiple_tabs(window, tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    main_cpp = folder / "main.cpp"
    main_cpp.write_text("int main() { return 0; }\n", encoding="utf-8")
    input_txt = folder / "input.txt"
    input_txt.write_text("1 2 3\n", encoding="utf-8")

    assert window._set_folder(folder) is True
    assert window.sidebar.folder == folder.resolve()

    assert window.open_file(main_cpp) is True
    assert window.open_file(input_txt) is True
    assert window.tabs.count() == 2
    assert window.active_doc.path.name == "input.txt"

    # A non-C++ tab is viewable, but the run target falls back to the .cpp tab.
    assert window._run_target_doc().path == main_cpp.resolve()

    window.tabs.setCurrentIndex(0)
    assert window.active_doc.path == main_cpp.resolve()
    assert window.editor.toPlainText().startswith("int main")

    assert window.close_document(window.active_doc) is True
    assert window.tabs.count() == 1
    assert window.active_doc.path.name == "input.txt"


def test_sidebar_click_opens_a_file(window, tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    source = folder / "sub" / "main.cpp"
    source.parent.mkdir()
    source.write_text("int main() { return 0; }\n", encoding="utf-8")

    window._set_folder(folder)
    index = window.sidebar._model.index(str(source))
    assert index.isValid()
    window.sidebar._on_clicked(index)

    assert window.tabs.count() == 1
    assert window.active_doc.path == source.resolve()
    assert window.sidebar._view.currentIndex() == index


def test_binary_file_is_rejected(window, tmp_path):
    binary = tmp_path / "data.bin"
    binary.write_bytes(b"\x00\x01\x02\x03")
    assert window.open_file(binary, quiet=True) is False
    assert window.tabs.count() == 0


def test_only_one_untitled_tab_is_created(window):
    window.new_file()
    window.new_file()
    assert window.tabs.count() == 1
    assert window.active_doc.path is None


def test_run_is_disabled_without_a_cpp_document(window, tmp_path):
    text_file = tmp_path / "input.txt"
    text_file.write_text("hello\n", encoding="utf-8")
    window.open_file(text_file)
    assert window._run_target_doc() is None
    assert window._run_button.isEnabled() is False

    window.new_file()
    assert window._run_target_doc() is not None
    assert window._run_button.isEnabled() is True


def test_sidebar_can_be_toggled(window):
    assert window.sidebar.isHidden() is False
    window._sidebar_action.setChecked(False)
    assert window.sidebar.isHidden() is True
    window._sidebar_action.setChecked(True)
    assert window.sidebar.isHidden() is False


def test_theme_switch_updates_editors(window):
    window.new_file()
    window._set_theme("light")
    assert window.config.theme == "light"
    assert window._theme_name == "light"
    assert "#fbfbfd" in window.editor.styleSheet()

    window._set_theme("dark")
    assert window.config.theme == "dark"
    assert "#282c34" in window.editor.styleSheet()


def test_session_restores_folder_and_open_tabs(qapp, tmp_path):
    paths = AppPaths(tmp_path / "home")
    paths.ensure()
    folder = tmp_path / "proj"
    folder.mkdir()
    a = folder / "a.cpp"
    b = folder / "b.cpp"
    c = folder / "input.txt"
    for path, text in ((a, "int main(){return 1;}\n"), (b, "int main(){return 2;}\n"), (c, "42\n")):
        path.write_text(text, encoding="utf-8")

    first = MainWindow(paths, Config(paths))
    try:
        first._set_folder(folder)
        first.open_file(a)
        first.open_file(b)
        first.open_file(c)
        first.tabs.setCurrentWidget(first._find_document(b).editor)
        first._save_session()
    finally:
        dispose_window(first)

    second = MainWindow(paths, Config.load(paths))
    try:
        assert second.sidebar.folder == folder.resolve()
        assert second.tabs.count() == 3
        assert second.active_doc.path == b.resolve()
        assert "return 2" in second.active_doc.editor.toPlainText()
    finally:
        dispose_window(second)


def test_cli_target_accepts_files_and_folders(qapp, tmp_path):
    from kyopro_editor.app import _first_existing_target

    folder = tmp_path / "contest"
    folder.mkdir()
    source = tmp_path / "main.cpp"
    source.write_text("int main(){}\n", encoding="utf-8")

    assert _first_existing_target([str(folder)]) == folder
    assert _first_existing_target([str(source)]) == source
    assert _first_existing_target(["--flag", "missing"]) is None


def test_tab_move_keeps_close_buttons_attached(window, tmp_path):
    from PySide6.QtWidgets import QTabBar

    paths = []
    for name in ("a.cpp", "b.cpp", "c.cpp"):
        path = tmp_path / name
        path.write_text("int main(){}\n", encoding="utf-8")
        paths.append(path)
        window.open_file(path)

    bar = window.tabs.tabBar()
    bar.moveTab(0, 2)
    for index in range(window.tabs.count()):
        assert bar.tabButton(index, QTabBar.ButtonPosition.RightSide) is not None

    # The close button at index 2 must still belong to the moved a.cpp tab.
    bar.tabButton(2, QTabBar.ButtonPosition.RightSide).click()
    assert window.tabs.count() == 2
    assert all(doc.path.name != "a.cpp" for doc in window.documents)


@needs_gpp
def test_run_uses_cpp_tab_while_a_text_file_is_active(qapp, window, tmp_path):
    source = tmp_path / "solve.cpp"
    source.write_text(SUM_PROGRAM, encoding="utf-8")
    text_file = tmp_path / "input.txt"
    text_file.write_text("3\n1 2 3\n", encoding="utf-8")

    window.open_file(source)
    window.open_file(text_file)
    assert window.active_doc.path == text_file.resolve()

    window.stdin_edit.setPlainText("3\n1 2 3\n")
    window._start_run()

    deadline = time.time() + 60
    while window.running and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()

    assert not window.running
    assert "正常終了" in window._status_value.text()
    assert window.output_edit.toPlainText().strip() == "6"


def wait_for_lint(qapp, window, timeout=60):
    deadline = time.time() + timeout
    while window._lint_worker is not None and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert window._lint_worker is None


@needs_gpp
def test_live_lint_marks_and_clears_errors(qapp, window):
    from PySide6.QtCore import Qt

    window.new_file()
    window._lint_timer.stop()
    replace_editor_text(window, "int main() { int x = ; }\n")
    window._request_lint()
    wait_for_lint(qapp, window)

    doc = window.active_doc
    assert doc.diagnostics
    assert any(item.is_error for item in doc.diagnostics)
    assert doc.highlighter is not None
    assert window._lint_status.isHidden() is False
    assert "エラー" in window._lint_status.text()

    # Squiggles must not wipe the syntax colours.
    formats = list(doc.editor.document().firstBlock().layout().formats())
    assert any(
        item.format.foreground().style() != Qt.BrushStyle.NoBrush
        for item in formats
    )

    # Hovering the squiggle must resolve to its diagnostic.
    from PySide6.QtGui import QTextCursor

    error_item = next(item for item in doc.diagnostics if item.is_error)
    block = doc.editor.document().findBlockByNumber(error_item.line - 1)
    probe = QTextCursor(block)
    probe.setPosition(block.position() + max(0, error_item.column - 1))
    rect = doc.editor.cursorRect(probe)
    assert doc.editor.diagnostic_at(rect.center()) is not None

    # ... and produce a tooltip with the compiler message.
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QApplication, QToolTip

    pos = rect.center()
    help_event = QHelpEvent(
        QEvent.Type.ToolTip,
        pos,
        doc.editor.viewport().mapToGlobal(pos),
    )
    QApplication.sendEvent(doc.editor.viewport(), help_event)
    assert "エラー" in QToolTip.text()
    assert error_item.message in QToolTip.text()

    replace_editor_text(window, "int main() { return 0; }\n")
    window._lint_timer.stop()
    window._request_lint()
    wait_for_lint(qapp, window)

    assert doc.diagnostics == []
    assert window._lint_status.isHidden() is True


@needs_gpp
def test_live_lint_can_be_disabled(qapp, window):
    window.new_file()
    window._lint_timer.stop()
    replace_editor_text(window, "int main() { int x = ; }\n")
    window._request_lint()
    wait_for_lint(qapp, window)
    assert window.active_doc.diagnostics

    window.config.live_lint = False
    window._apply_config()
    assert window.active_doc.diagnostics == []
    assert window._lint_status.isHidden() is True


def test_indent_setting_is_applied_to_editors(window):
    window.new_file()
    assert window.editor.indent_with_tabs is True

    window.config.indent_with_tabs = False
    window._apply_config()
    assert window.editor.indent_with_tabs is False

    window.config.indent_with_tabs = True
    window._apply_config()
    assert window.editor.indent_with_tabs is True


def test_pch_warmup_is_scheduled_for_bits_header(window):
    window._pch_timer.stop()
    window.new_file()
    window._schedule_pch_warmup(window.active_doc)
    assert window._pch_timer.isActive()
    window._pch_timer.stop()


def test_run_shortcut_is_ctrl_enter(window):
    shortcuts = [sequence.toString() for sequence in window._run_action.shortcuts()]
    assert shortcuts
    assert all("F5" not in shortcut for shortcut in shortcuts)
    assert any("Ctrl" in shortcut for shortcut in shortcuts)
    assert "Ctrl+Enter" in window._run_button.text()
    assert "F5" not in window._run_button.text()


def test_save_with_run_reason_skips_unchanged_files(window, tmp_path, monkeypatch):
    import kyopro_editor.main_window as main_window_module

    source = tmp_path / "main.cpp"
    write_text_atomic(source, "int main() { return 0; }\n")
    assert window.open_file(source) is True
    window.stdin_edit.setPlainText("hello\n")
    window._save_stdin()

    writes: list[object] = []
    original_write = main_window_module.write_text_atomic

    def tracking_write(path, text):
        writes.append(path)
        original_write(path, text)

    monkeypatch.setattr(main_window_module, "write_text_atomic", tracking_write)
    assert window._flush_before_run(window.active_doc) is True
    assert writes == []

    # An external modification must still be detected for "run".
    source.write_text("int main() { return 9; }\n", encoding="utf-8")
    future = time.time() + 30
    os.utime(source, (future, future))
    assert window.save_document(window.active_doc, reason="run") is False
    assert window.conflict is True


@needs_gpp
def test_run_pipeline_updates_ui(qapp, window):
    window.new_file()
    replace_editor_text(window, SUM_PROGRAM)
    window.stdin_edit.setPlainText("3\n1 2 3\n")

    window._start_run()
    deadline = time.time() + 60
    while window.running and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()

    assert not window.running
    assert "正常終了" in window._status_value.text()
    assert window.output_edit.toPlainText().strip() == "6"
    assert "ms" in window._time_value.text()


def test_import_problem_creates_folder_and_sample_panel(qapp, window, tmp_path):
    from kyopro_editor.problems import Problem, SampleCase, load_problem

    problem = Problem(
        platform="atcoder",
        url="https://atcoder.jp/contests/abc123/tasks/abc123_a",
        title="A - Test",
        slug="abc123_a",
        samples=(
            SampleCase("Sample 1", "1 2", "3"),
            SampleCase("Sample 2", "4 5", "9"),
        ),
        time_limit_ms=2000,
        memory_limit_mb=1024,
    )
    directory = window._apply_problem_import(problem)
    assert directory == window.paths.problems_dir / "atcoder" / "abc123_a"
    assert (directory / "main.cpp").is_file()
    assert load_problem(directory) == problem
    assert window.currentPath() == (directory / "main.cpp").resolve()
    assert window._problem == problem
    assert window._sample_group.isHidden() is False
    assert window._sample_table.rowCount() == 2
    assert window._sample_table.item(0, 0).text() == "Sample 1"

    # Re-importing keeps an existing solution file.
    (directory / "main.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
    window._apply_problem_import(problem)
    assert (directory / "main.cpp").read_text(encoding="utf-8") == "int main() { return 0; }\n"


def test_import_problem_with_html_skips_network(qapp, window, monkeypatch):
    import kyopro_editor.problems as problems_module

    def fail_fetch(*_args, **_kwargs):
        raise AssertionError("fetch_problem should not be called when HTML is given")

    monkeypatch.setattr(problems_module, "fetch_problem", fail_fetch)
    html = (
        "<html><head><title>A - Logged In - AtCoder</title></head><body>"
        '<div id="task-statement">'
        "<p>Time Limit: 2 sec / Memory Limit: 1024 MB</p>"
        "<h3>Sample Input 1</h3><pre>1 2</pre>"
        "<h3>Sample Output 1</h3><pre>3</pre>"
        "</div></body></html>"
    )
    url = "https://atcoder.jp/contests/abc123/tasks/abc123_a"
    assert window.import_problem_url(url, html=html) is True
    deadline = time.time() + 10
    while window._import_worker is not None and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert window._problem is not None
    assert window._problem.title == "A - Logged In"
    assert window._problem.samples[0].output == "3"
    assert window._problem.url == url
    assert window.currentPath().parent == window.paths.problems_dir / "atcoder" / "abc123_a"

    # The receiver path with HTML works the same way.
    window._set_problem(None, None)
    window._on_problem_html_received(url, html)
    deadline = time.time() + 10
    while window._import_worker is not None and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert window._problem.title == "A - Logged In"


def test_import_problem_worker_and_invalid_url(qapp, window, monkeypatch):
    import kyopro_editor.problems as problems_module
    from kyopro_editor.problems import Problem, SampleCase

    problem = Problem(
        platform="codeforces",
        url="https://codeforces.com/problemset/problem/1234/A",
        title="A. Add",
        slug="1234A",
        samples=(SampleCase("Sample 1", "1 2", "3"),),
    )
    monkeypatch.setattr(problems_module, "fetch_problem", lambda url: problem)
    assert window.import_problem_url(problem.url) is True
    deadline = time.time() + 10
    while window._import_worker is not None and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert window._problem == problem
    assert window.currentPath() is not None
    assert window.currentPath().parent == window.paths.problems_dir / "codeforces" / "1234A"

    errors = []
    monkeypatch.setattr(window, "_show_error", lambda title, text: errors.append((title, text)))
    assert window.import_problem_url("https://example.com/not-a-problem") is False
    assert errors


def test_browser_detection_flows_into_import(window, monkeypatch):
    import kyopro_editor.main_window as main_window_module

    url = "https://atcoder.jp/contests/abc123/tasks/abc123_a"
    monkeypatch.setattr(
        main_window_module,
        "foreground_window_info",
        lambda: ("chrome.exe", "A - Sum - AtCoder - Google Chrome"),
    )
    monkeypatch.setattr(
        main_window_module,
        "find_problem_url_in_history",
        lambda kind, title: url if kind == "chrome" else None,
    )
    window._poll_browser()
    assert window._detected_problem_url == url
    received = []
    monkeypatch.setattr(window, "_on_problem_received", received.append)
    window._apply_detected_problem()
    assert received == [url]


@needs_gpp
def test_sample_run_reports_ac_and_wa(qapp, window):
    from kyopro_editor.problems import Problem, SampleCase, save_problem

    problem = Problem(
        platform="atcoder",
        url="https://atcoder.jp/contests/abc123/tasks/abc123_a",
        title="A - Sum",
        slug="abc123_a",
        samples=(
            SampleCase("Sample 1", "1 2", "3"),
            SampleCase("Sample 2", "2 3", "99"),
        ),
        time_limit_ms=2000,
        memory_limit_mb=1024,
    )
    directory = window.paths.problems_dir / "atcoder" / "abc123_a"
    save_problem(directory, problem)
    write_text_atomic(
        directory / "main.cpp",
        "#include <iostream>\nint main(){ int a,b; std::cin>>a>>b; std::cout<<a+b<<'\\n'; }\n",
    )
    assert window._set_folder(directory) is True
    assert window.open_file(directory / "main.cpp") is True
    assert window._problem == problem
    assert window._sample_table.rowCount() == 2

    window._start_sample_run()
    deadline = time.time() + 60
    while time.time() < deadline and (
        window._sample_running or window._sample_worker is not None
    ):
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()

    assert window._sample_running is False
    assert window._sample_outcomes[0].verdict == "AC"
    assert window._sample_outcomes[1].verdict == "WA"
    assert window._sample_table.item(0, 1).text() == "AC"
    assert window._sample_table.item(1, 1).text() == "WA"
    assert "AC 1/2" in window._status_value.text()
    assert "WA" in window._status_value.text()


@needs_gpp
def test_sample_run_accepts_newline_separated_output(qapp, window):
    from kyopro_editor.problems import Problem, SampleCase, save_problem

    problem = Problem(
        platform="atcoder",
        url="https://atcoder.jp/contests/abc123/tasks/abc123_a",
        title="A - Whitespace",
        slug="abc123_a",
        samples=(SampleCase("Sample 1", "", "1 2 3"),),
    )
    directory = window.paths.problems_dir / "atcoder" / "abc123_a"
    save_problem(directory, problem)
    write_text_atomic(
        directory / "main.cpp",
        '#include <iostream>\nint main(){ std::cout << "1\\n2\\n3\\n"; }\n',
    )
    assert window._set_folder(directory) is True
    assert window.open_file(directory / "main.cpp") is True

    window._start_sample_run()
    deadline = time.time() + 60
    while time.time() < deadline and (
        window._sample_running or window._sample_worker is not None
    ):
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert window._sample_outcomes[0].verdict == "AC"


@needs_gpp
def test_sample_run_uses_error_tolerance(qapp, window):
    from kyopro_editor.problems import Problem, SampleCase, save_problem

    problem = Problem(
        platform="atcoder",
        url="https://atcoder.jp/contests/abc449/tasks/abc449_a",
        title="A - Pi",
        slug="abc449_a",
        samples=(
            SampleCase("Sample 1", "2", "3.141592653589793"),
            SampleCase("Sample 2", "7", "38.48451000647496"),
        ),
        time_limit_ms=2000,
        memory_limit_mb=1024,
        absolute_error=1e-6,
        relative_error=1e-6,
    )
    directory = window.paths.problems_dir / "atcoder" / "abc449_a"
    save_problem(directory, problem)
    write_text_atomic(
        directory / "main.cpp",
        "#include <bits/stdc++.h>\n"
        "using namespace std;\n"
        "int main(){ double d; cin >> d; cout << fixed << setprecision(9) << d * d * 3.141592653589793 / 4.0 << '\\n'; }\n",
    )
    assert window._set_folder(directory) is True
    assert window.open_file(directory / "main.cpp") is True
    assert window._problem.absolute_error == 1e-6
    assert "許容誤差" in window._problem_label.text()

    window._start_sample_run()
    deadline = time.time() + 60
    while time.time() < deadline and (
        window._sample_running or window._sample_worker is not None
    ):
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()

    assert window._sample_outcomes[0].verdict == "AC"
    assert window._sample_outcomes[1].verdict == "AC"
    assert window._status_value.text().startswith("サンプル: 2/2 AC")


@needs_gpp
def test_run_pipeline_uses_binary_cache_on_second_run(qapp, window):
    window.new_file()
    replace_editor_text(window, SUM_PROGRAM)
    window.stdin_edit.setPlainText("3\n1 2 3\n")

    def run_and_wait() -> None:
        window._start_run()
        deadline = time.time() + 60
        while window.running and time.time() < deadline:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert not window.running

    run_and_wait()
    assert "正常終了" in window._status_value.text()
    assert window.output_edit.toPlainText().strip() == "6"

    window.stdin_edit.setPlainText("2\n10 20\n")
    run_and_wait()
    assert "正常終了" in window._status_value.text()
    assert window.output_edit.toPlainText().strip() == "30"
    assert "キャッシュ使用" in window._time_value.text()
