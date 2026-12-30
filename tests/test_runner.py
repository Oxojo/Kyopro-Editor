from __future__ import annotations

import os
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
    cache_binary_path,
    compiler_family,
    ensure_pch,
    execute,
    parse_depfile,
    pch_flags,
    pch_paths,
    pch_ready,
    prune_binary_cache,
    run_process,
    source_supports_pch,
    source_uses_bits_header,
    source_uses_heavy_headers,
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

    include_dir = ensure_pch("g++", FLAGS, pch_dir, cancel)
    assert include_dir is not None
    expected_dir, gch, _resolved = pch_paths("g++", FLAGS, pch_dir)
    assert include_dir == expected_dir
    assert gch == include_dir / "bits" / "stdc++.h.gch"
    assert gch.is_file()
    assert gch.stat().st_size > 0
    assert pch_ready("g++", FLAGS, pch_dir) is True
    first_mtime = gch.stat().st_mtime_ns

    again = ensure_pch("g++", FLAGS, pch_dir, cancel)
    assert again == include_dir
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
    assert any(pch_dir.rglob("*.gch"))


def test_pch_flags_are_normalized_and_paths_differ_by_family(tmp_path):
    assert pch_flags(
        ("-std=c++20", "-O2", "-Wall", "-Wextra", "-I", "C:/lib", "-DLOCAL")
    ) == ("-std=c++20", "-O2", "-DLOCAL")
    assert compiler_family("g++") == "gcc"
    assert compiler_family("clang++") == "clang"
    gcc_dir, gcc_file, _ = pch_paths("g++", FLAGS, tmp_path)
    clang_dir, clang_file, _ = pch_paths("clang++", FLAGS, tmp_path)
    assert gcc_file.name == "stdc++.h.gch"
    assert clang_file.name == "stdc++.h.pch"
    assert gcc_dir != clang_dir
    slim_dir, slim_file, _ = pch_paths("g++", FLAGS, tmp_path, slim=True)
    assert slim_dir.name.endswith("-slim")
    assert slim_dir != gcc_dir
    assert slim_file.name == "stdc++.h.gch"


def test_source_supports_pch_and_heavy_header_detection():
    plain = b"#include <bits/stdc++.h>\nint main() {}\n"
    assert source_supports_pch(plain) is True
    assert source_uses_heavy_headers(plain) is False
    with_comment = b"// hello\n/* block */\n#include <bits/stdc++.h>\nint main() {}\n"
    assert source_supports_pch(with_comment) is True
    macro_first = b"#define X 1\n#include <bits/stdc++.h>\nint main() {}\n"
    assert source_supports_pch(macro_first) is False
    other_include = b"#include <iostream>\n#include <bits/stdc++.h>\n"
    assert source_supports_pch(other_include) is False
    heavy = b"#include <bits/stdc++.h>\nint main(){ auto t = std::chrono::seconds(1); }\n"
    assert source_uses_heavy_headers(heavy) is True


def test_parse_depfile_handles_continuations_and_escaped_spaces():
    text = "main.o: main.cpp C:/work/a\\ b.hpp \\\n C:/work/c.hpp\r\n"
    assert parse_depfile(text) == ["main.cpp", "C:/work/a b.hpp", "C:/work/c.hpp"]


def test_slim_pch_builds_and_compiles(tmp_path):
    pch_dir = tmp_path / "pch"
    cancel = threading.Event()
    include_dir = ensure_pch("g++", FLAGS, pch_dir, cancel, slim=True)
    assert include_dir is not None
    assert pch_ready("g++", FLAGS, pch_dir, slim=True) is True
    _dir, slim_gch, _ = pch_paths("g++", FLAGS, pch_dir, slim=True)
    assert slim_gch.is_file()

    request = make_request(
        tmp_path,
        '#include <bits/stdc++.h>\nusing namespace std;\nint main(){ vector<int> v{2,1}; sort(v.begin(), v.end()); cout << v[0]; }\n',
    )
    from dataclasses import replace

    request = replace(request, pch_dir=pch_dir, slim_pch=True)
    result = execute(request)
    assert result.status == STATUS_OK, result.stderr
    assert result.stdout.strip() == "1"


def test_slim_pch_falls_back_for_heavy_headers(tmp_path):
    pch_dir = tmp_path / "pch"
    cancel = threading.Event()
    assert ensure_pch("g++", FLAGS, pch_dir, cancel, slim=True) is not None
    request = make_request(
        tmp_path,
        "#include <bits/stdc++.h>\nint main(){ auto d = std::chrono::milliseconds(5); return d.count() == 5 ? 0 : 1; }\n",
    )
    from dataclasses import replace

    request = replace(request, pch_dir=pch_dir, slim_pch=True)
    result = execute(request)
    assert result.status == STATUS_OK, result.stderr
    assert pch_ready("g++", FLAGS, pch_dir, slim=False) is True


def test_binary_cache_hits_and_reuses_stdin(tmp_path):
    cache_dir = tmp_path / "cache"
    request = make_request(tmp_path, SUM_PROGRAM, stdin_text="3\n1 2 3\n")
    from dataclasses import replace

    request = replace(request, cache_dir=cache_dir)
    first = execute(request)
    assert first.status == STATUS_OK, first.stderr
    assert first.cache_hit is False
    assert list(cache_dir.glob("*.json"))

    second = execute(replace(request, stdin_text="2\n10 20\n"))
    assert second.status == STATUS_OK, second.stderr
    assert second.cache_hit is True
    assert second.compile_ms == 0
    assert second.stdout.strip() == "30"


def test_binary_cache_invalidates_when_local_header_changes(tmp_path):
    cache_dir = tmp_path / "cache"
    header = tmp_path / "value.hpp"
    header.write_text("#define VALUE 1\n", encoding="utf-8")
    source = '#include "value.hpp"\n#include <iostream>\nint main(){ std::cout << VALUE; }\n'
    request = make_request(tmp_path, source)
    from dataclasses import replace

    request = replace(request, cache_dir=cache_dir)
    first = execute(request)
    assert first.status == STATUS_OK, first.stderr
    assert first.stdout.strip() == "1"
    assert first.cache_hit is False

    time.sleep(0.02)
    header.write_text("#define VALUE 2\n", encoding="utf-8")
    second = execute(request)
    assert second.status == STATUS_OK, second.stderr
    assert second.cache_hit is False
    assert second.stdout.strip() == "2"


def test_binary_cache_lru_prunes_old_entries(tmp_path):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    for index in range(4):
        key = f"key{index}"
        meta = cache_dir / f"{key}.json"
        binary = cache_binary_path(cache_dir, key)
        meta.write_text("{}", encoding="utf-8")
        binary.write_text("bin", encoding="utf-8")
        stamp = 1_000_000_000 + index * 10
        os.utime(meta, (stamp, stamp))
        os.utime(binary, (stamp, stamp))
    prune_binary_cache(cache_dir, keep=2, keep_key="key0")
    names = {p.name for p in cache_dir.iterdir()}
    assert "key0.json" in names and "key3.json" in names
    assert "key1.json" not in names and "key2.json" not in names
