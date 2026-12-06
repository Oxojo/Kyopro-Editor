from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

import pytest

from kyopro_editor.runner import (
    STATUS_CE,
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_RE,
    STATUS_TLE,
    RunRequest,
    ensure_pch,
    execute,
    run_process,
    source_uses_bits_header,
)

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ is required")

FLAGS = ("-std=c++20", "-O2", "-Wall", "-Wextra")

SUM_PROGRAM = """
#include <iostream>
int main() {
    int n;
    if (!(std::cin >> n)) return 0;
    long long total = 0;
    for (int i = 0; i < n; ++i) {
        long long x;
        std::cin >> x;
        total += x;
    }
    std::cout << total << "\\n";
    return 0;
}
"""


def make_request(tmp_path, source_text: str, *, stdin_text: str = "", timeout_ms: int = 3000):
    source = tmp_path / "main.cpp"
    source.write_text(source_text, encoding="utf-8")
    return RunRequest(
        compiler="g++",
        flags=FLAGS,
        source=source,
        binary=tmp_path / "bin" / "main.exe",
        workdir=tmp_path,
        stdin_text=stdin_text,
        timeout_ms=timeout_ms,
    )


def test_accepts_valid_program_with_stdin(tmp_path):
    request = make_request(tmp_path, SUM_PROGRAM, stdin_text="3\n1 2 3\n")
    result = execute(request)
    assert result.status == STATUS_OK, result.stderr
    assert result.exit_code == 0
    assert result.stdout.strip() == "6"
    assert result.compile_ms >= 0
    assert result.elapsed_ms >= 0


def test_compile_error(tmp_path):
    request = make_request(tmp_path, "int main() { this is not c++ }\n")
    result = execute(request)
    assert result.status == STATUS_CE
    assert result.stderr.strip()
    assert "コンパイル" in result.message or result.stderr


def test_non_zero_exit_is_runtime_error(tmp_path):
    request = make_request(tmp_path, "int main() { return 3; }\n")
    result = execute(request)
    assert result.status == STATUS_RE
    assert result.exit_code == 3


def test_timeout_kills_process_and_reports_tle(tmp_path):
    request = make_request(
        tmp_path,
        "int main() { for (;;) {} }\n",
        timeout_ms=500,
    )
    started = time.perf_counter()
    result = execute(request)
    wall_ms = (time.perf_counter() - started) * 1000
    assert result.status == STATUS_TLE
    assert 300 <= result.elapsed_ms < 3000
    assert wall_ms < 20_000


def test_stop_during_run(tmp_path):
    request = make_request(
        tmp_path,
        '#include <chrono>\n#include <thread>\nint main() { std::this_thread::sleep_for(std::chrono::seconds(30)); }\n',
        timeout_ms=20_000,
    )
    cancel = threading.Event()
    run_started = threading.Event()

    def on_stage(stage: str) -> None:
        if stage == "run":
            run_started.set()

    holder: dict = {}

    def worker() -> None:
        holder["result"] = execute(request, cancel, on_stage)

    thread = threading.Thread(target=worker)
    thread.start()
    assert run_started.wait(30), "program never started"
    time.sleep(0.2)
    cancel.set()
    thread.join(timeout=20)
    assert not thread.is_alive()

    assert holder["result"].status == STATUS_CANCELLED
    assert holder["result"].elapsed_ms < 10_000


def test_missing_compiler(tmp_path):
    request = RunRequest(
        compiler="this-compiler-does-not-exist",
        flags=(),
        source=tmp_path / "main.cpp",
        binary=tmp_path / "bin" / "main.exe",
        workdir=tmp_path,
    )
    request.source.write_text("int main(){}\n", encoding="utf-8")
    result = execute(request)
    assert result.status == STATUS_ERROR
    assert "見つかりません" in result.message


def test_output_overflow_guard(tmp_path):
    source = tmp_path / "spam.py"
    source.write_text("import sys\nsys.stdout.write('x' * 500000)\n", encoding="utf-8")
    import sys

    outcome = run_process(
        [sys.executable, str(source)],
        cwd=tmp_path,
        timeout_s=30,
        cancel=threading.Event(),
        max_output=1000,
    )
    assert outcome.overflow is True
    assert len(outcome.stdout) <= 1000


def test_source_uses_bits_header_detection(tmp_path):
    included = tmp_path / "a.cpp"
    included.write_text("#include <bits/stdc++.h>\nint main(){}\n", encoding="utf-8")
    assert source_uses_bits_header(included) is True

    spaced = tmp_path / "b.cpp"
    spaced.write_text(
        '#  include   "bits/stdc++.h"\nint main(){}\n', encoding="utf-8"
    )
    assert source_uses_bits_header(spaced) is True

    commented = tmp_path / "c.cpp"
    commented.write_text(
        "// #include <bits/stdc++.h>\nint main(){}\n", encoding="utf-8"
    )
    assert source_uses_bits_header(commented) is False

    plain = tmp_path / "d.cpp"
    plain.write_text("int main(){}\n", encoding="utf-8")
    assert source_uses_bits_header(plain) is False


def test_pch_is_built_and_reused(tmp_path):
    pch_dir = tmp_path / "pch"
    cancel = threading.Event()

    header = ensure_pch("g++", FLAGS, pch_dir, cancel)
    assert header is not None
    gch = Path(str(header) + ".gch")
    assert gch.is_file()
    assert gch.stat().st_size > 0
    first_mtime = gch.stat().st_mtime_ns

    again = ensure_pch("g++", FLAGS, pch_dir, cancel)
    assert again == header
    assert gch.stat().st_mtime_ns == first_mtime


def test_execute_uses_pch(tmp_path):
    from dataclasses import replace

    request = make_request(
        tmp_path,
        "#include <bits/stdc++.h>\nint main() { return 0; }\n",
    )
    pch_dir = tmp_path / "pch"
    request = replace(request, pch_dir=pch_dir)

    result = execute(request)
    assert result.status == STATUS_OK, result.stderr
    assert any(pch_dir.glob("*.gch"))
