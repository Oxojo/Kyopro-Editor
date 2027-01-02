from __future__ import annotations

import json

import pytest

import urllib.error

from kyopro_editor.problems import (
    Problem,
    ProblemError,
    SampleCase,
    _parse_error_tolerances,
    canonical_problem_url,
    detect_platform,
    fetch_problem,
    fetch_url_candidates,
    judge_result,
    load_problem,
    normalize_output,
    output_diff,
    outputs_match,
    parse_problem,
    save_problem,
)
from kyopro_editor.runner import (
    STATUS_CE,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_RE,
    STATUS_TLE,
    RunResult,
)

ATCODER_HTML = """\
<html>
<head><title>A - Sum Test - AtCoder</title></head>
<body>
<div id="task-statement">
  <span class="lang">English</span>
  <p>Time Limit: 2 sec / Memory Limit: 1024 MB</p>
  <section>
    <h3>Sample Input 1</h3>
    <pre>1 2
</pre>
    <h3>Sample Output 1</h3>
    <pre>3
</pre>
  </section>
  <section>
    <h3>Sample Input 2</h3>
    <pre>10 20 &lt;x&gt;
</pre>
    <h3>Sample Output 2</h3>
    <pre>30 &lt;x&gt;
</pre>
  </section>
  <span class="lang">Japanese</span>
  <p>実行時間制限: 2 sec / メモリ制限: 1024 MB</p>
  <section>
    <h3>入力例 1</h3>
    <pre>1 2
</pre>
    <h3>出力例 1</h3>
    <pre>3
</pre>
  </section>
</div>
</body>
</html>
"""

CODEFORCES_HTML = """\
<html>
<head><title>Problem - 1234A - Codeforces</title></head>
<body>
<div class="problem-statement">
  <div class="header">
    <div class="title">A. Add Numbers</div>
    <div class="time-limit"><div class="property-title">time limit per test</div>1 second</div>
    <div class="memory-limit"><div class="property-title">memory limit per test</div>256 megabytes</div>
  </div>
  <div class="sample-tests">
    <div class="section-title">Examples</div>
    <div class="sample-test">
      <div class="input"><div class="title">Input</div><pre>1 2
</pre></div>
      <div class="output"><div class="title">Output</div><pre>3
</pre></div>
      <div class="input"><div class="title">Input</div><pre>5 5
</pre></div>
      <div class="output"><div class="title">Output</div><pre>10
</pre></div>
    </div>
  </div>
  <div class="note"><div class="section-title">Note</div><p>Add them.</p></div>
</div>
</body>
</html>
"""


def test_canonical_problem_urls():
    assert (
        canonical_problem_url(
            "http://atcoder.jp/contests/abc123/tasks/abc123_a?lang=ja"
        )
        == "https://atcoder.jp/contests/abc123/tasks/abc123_a"
    )
    assert (
        canonical_problem_url("https://codeforces.com/contest/1234/problem/A")
        == "https://codeforces.com/problemset/problem/1234/A"
    )
    assert (
        canonical_problem_url("codeforces.com/problemset/problem/9/B2")
        == "https://codeforces.com/problemset/problem/9/B2"
    )
    assert canonical_problem_url("https://example.com/problem/1") is None
    assert canonical_problem_url("") is None
    assert detect_platform("https://atcoder.jp/contests/abc123/tasks/abc123_a") == "atcoder"
    assert detect_platform("https://codeforces.com/problemset/problem/1234/A") == "codeforces"


def test_parse_atcoder_problem_with_both_languages():
    problem = parse_problem(
        ATCODER_HTML, "https://atcoder.jp/contests/abc123/tasks/abc123_a"
    )
    assert problem.platform == "atcoder"
    assert problem.title == "A - Sum Test"
    assert problem.slug == "abc123_a"
    assert problem.url == "https://atcoder.jp/contests/abc123/tasks/abc123_a"
    assert problem.time_limit_ms == 2000
    assert problem.memory_limit_mb == 1024
    assert len(problem.samples) == 2
    assert problem.samples[0] == SampleCase("Sample 1", "1 2", "3")
    assert problem.samples[1] == SampleCase("Sample 2", "10 20 <x>", "30 <x>")


def test_parse_atcoder_without_task_statement_div_falls_back():
    html = "<h3>Sample Input 1</h3><pre>4 5</pre><h3>Sample Output 1</h3><pre>9</pre>"
    problem = parse_problem(html, "https://atcoder.jp/contests/abc1/tasks/abc1_a")
    assert len(problem.samples) == 1
    assert problem.samples[0].input == "4 5"
    assert problem.samples[0].output == "9"


def test_parse_atcoder_old_style_section_wrapper():
    html = (
        '<div id="task-statement"><div class="part"><h3>入力例 1</h3>\r\n'
        '<section>\r\n<pre class="prettyprint linenums">\r\n15\r\n10\r\n</pre>\r\n'
        "</section></div>\r\n"
        '<div class="part"><h3>出力例 1</h3>\r\n<section>\r\n'
        '<pre class="prettyprint linenums">\r\n5\r\n</pre>\r\n</section></div>'
        "</div>"
    )
    problem = parse_problem(html, "https://atcoder.jp/contests/abc001/tasks/abc001_1")
    assert len(problem.samples) == 1
    assert problem.samples[0].input == "15\n10"
    assert problem.samples[0].output == "5"


def test_fetch_url_candidates_keep_contest_url():
    assert fetch_url_candidates(
        "https://codeforces.com/contest/1234/problem/A"
    ) == [
        "https://codeforces.com/problemset/problem/1234/A",
        "https://codeforces.com/contest/1234/problem/A",
    ]
    assert fetch_url_candidates(
        "https://atcoder.jp/contests/abc123/tasks/abc123_a"
    ) == ["https://atcoder.jp/contests/abc123/tasks/abc123_a"]
    assert fetch_url_candidates(
        "https://atcoder.jp/contests/adt_all_20261231_2/tasks/abc319_a"
    ) == [
        "https://atcoder.jp/contests/adt_all_20261231_2/tasks/abc319_a",
        "https://atcoder.jp/contests/abc319/tasks/abc319_a",
    ]


def test_fetch_problem_falls_back_to_contest_url_during_contest(monkeypatch):
    requested: list[str] = []

    class _Headers:
        def get_content_charset(self):
            return "utf-8"

    class _Response:
        headers = _Headers()

        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self, _limit: int) -> bytes:
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout=0):
        url = request.full_url
        requested.append(url)
        if "problemset/problem" in url:
            # During a contest the problemset alias may be unavailable.
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return _Response(CODEFORCES_HTML.encode("utf-8"))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    problem = fetch_problem("https://codeforces.com/contest/1234/problem/A")
    assert problem.url == "https://codeforces.com/problemset/problem/1234/A"
    assert problem.title == "A. Add Numbers"
    assert requested == [
        "https://codeforces.com/problemset/problem/1234/A",
        "https://codeforces.com/contest/1234/problem/A",
    ]


def test_fetch_problem_falls_back_to_original_atcoder_task(monkeypatch):
    requested: list[str] = []
    original_html = (
        ATCODER_HTML.replace(
            "A - Sum Test - AtCoder", "A - Product - AtCoder"
        )
    )

    class _Headers:
        def get_content_charset(self):
            return "utf-8"

    class _Response:
        headers = _Headers()

        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self, _limit: int) -> bytes:
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout=0):
        url = request.full_url
        requested.append(url)
        if "adt_all_" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return _Response(original_html.encode("utf-8"))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    problem = fetch_problem(
        "https://atcoder.jp/contests/adt_all_20261231_2/tasks/abc319_a"
    )
    assert problem.url == (
        "https://atcoder.jp/contests/adt_all_20261231_2/tasks/abc319_a"
    )
    assert problem.slug == "abc319_a"
    assert problem.samples[0].output == "3"
    assert requested == [
        "https://atcoder.jp/contests/adt_all_20261231_2/tasks/abc319_a",
        "https://atcoder.jp/contests/abc319/tasks/abc319_a",
    ]


def test_fetch_problem_reports_unavailable_page(monkeypatch):
    def fake_urlopen(request, timeout=0):
        return _Response(b"<html><body>Just a moment...</body></html>")

    class _Headers:
        def get_content_charset(self):
            return "utf-8"

    class _Response:
        headers = _Headers()

        def __init__(self, body: bytes) -> None:
            self._body = body

        def read(self, _limit: int) -> bytes:
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ProblemError) as excinfo:
        fetch_problem("https://codeforces.com/contest/1234/problem/A")
    assert "取得できませんでした" in str(excinfo.value)


class _FakeHeaders:
    def get_content_charset(self):
        return "utf-8"


class _FakeResponse:
    headers = _FakeHeaders()

    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self, _limit: int) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _clear_cookie_env(monkeypatch) -> None:
    for env_name, file_env_name in (
        ("KYOPRO_EDITOR_ATCODER_COOKIE", "KYOPRO_EDITOR_ATCODER_COOKIE_FILE"),
        (
            "KYOPRO_EDITOR_CODEFORCES_COOKIE",
            "KYOPRO_EDITOR_CODEFORCES_COOKIE_FILE",
        ),
    ):
        monkeypatch.delenv(env_name, raising=False)
        monkeypatch.delenv(file_env_name, raising=False)


def test_fetch_problem_uses_cookie_env_only_for_target_host(monkeypatch):
    _clear_cookie_env(monkeypatch)
    monkeypatch.setenv(
        "KYOPRO_EDITOR_ATCODER_COOKIE", "Cookie: REVEL_SESSION=atcoder-secret"
    )
    monkeypatch.setenv(
        "KYOPRO_EDITOR_CODEFORCES_COOKIE", "JSESSIONID=cf-secret"
    )
    captured: list[tuple[str, str | None]] = []

    def fake_urlopen(request, timeout=0):
        headers = {key.lower(): value for key, value in request.header_items()}
        captured.append((request.full_url, headers.get("cookie")))
        if "atcoder.jp" in request.full_url:
            return _FakeResponse(ATCODER_HTML.encode("utf-8"))
        return _FakeResponse(CODEFORCES_HTML.encode("utf-8"))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    fetch_problem("https://atcoder.jp/contests/abc123/tasks/abc123_a")
    assert captured[-1] == (
        "https://atcoder.jp/contests/abc123/tasks/abc123_a",
        "REVEL_SESSION=atcoder-secret",
    )
    fetch_problem("https://codeforces.com/contest/1234/problem/A")
    assert captured[-1][1] == "JSESSIONID=cf-secret"
    assert "atcoder-secret" not in (captured[-1][1] or "")


def test_fetch_problem_cookie_file_and_not_leaked_on_error(monkeypatch, tmp_path):
    _clear_cookie_env(monkeypatch)
    cookie_file = tmp_path / "atcoder_cookie.txt"
    cookie_file.write_text("REVEL_SESSION=file-secret\n", encoding="utf-8")
    monkeypatch.setenv(
        "KYOPRO_EDITOR_ATCODER_COOKIE_FILE", str(cookie_file)
    )
    captured: list[tuple[str, str | None]] = []

    def fake_urlopen(request, timeout=0):
        headers = {key.lower(): value for key, value in request.header_items()}
        captured.append((request.full_url, headers.get("cookie")))
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ProblemError) as excinfo:
        fetch_problem("https://atcoder.jp/contests/abc123/tasks/abc123_a")
    assert captured[-1][1] == "REVEL_SESSION=file-secret"
    assert "file-secret" not in str(excinfo.value)
    assert "Cookie は送信しました" in str(excinfo.value)


def test_fetch_problem_accepts_bare_atcoder_cookie_value(monkeypatch):
    _clear_cookie_env(monkeypatch)
    monkeypatch.setenv("KYOPRO_EDITOR_ATCODER_COOKIE", "abc%2B123%3D")
    captured: list[str | None] = []

    def fake_urlopen(request, timeout=0):
        headers = {key.lower(): value for key, value in request.header_items()}
        captured.append(headers.get("cookie"))
        return _FakeResponse(ATCODER_HTML.encode("utf-8"))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    fetch_problem("https://atcoder.jp/contests/abc123/tasks/abc123_a")
    assert captured[-1] == "REVEL_SESSION=abc%2B123%3D"


def test_fetch_problem_hints_cookie_when_atcoder_login_required(monkeypatch):
    _clear_cookie_env(monkeypatch)

    def fake_urlopen(request, timeout=0):
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ProblemError) as excinfo:
        fetch_problem("https://atcoder.jp/contests/abc491/tasks/abc491_a")
    message = str(excinfo.value)
    assert "HTTP 404" in message
    assert "KYOPRO_EDITOR_ATCODER_COOKIE" in message
    assert "REVEL_SESSION" in message
    assert "ログインが必要" in message


def test_parse_codeforces_problem():
    problem = parse_problem(
        CODEFORCES_HTML, "https://codeforces.com/contest/1234/problem/A"
    )
    assert problem.platform == "codeforces"
    assert problem.title == "A. Add Numbers"
    assert problem.slug == "1234A"
    assert problem.url == "https://codeforces.com/problemset/problem/1234/A"
    assert problem.time_limit_ms == 1000
    assert problem.memory_limit_mb == 256
    assert [sample.input for sample in problem.samples] == ["1 2", "5 5"]
    assert [sample.output for sample in problem.samples] == ["3", "10"]


def test_parse_problem_errors_when_no_samples_and_bad_url():
    with pytest.raises(ProblemError):
        parse_problem("<html><body>no samples</body></html>", "https://atcoder.jp/contests/abc1/tasks/abc1_a")
    with pytest.raises(ProblemError):
        parse_problem(ATCODER_HTML, "https://example.com/x")


def test_parse_error_tolerances_from_statements():
    atcoder_html = (
        "<html><body>"
        "<p>真の解との絶対誤差または相対誤差が <var>10^{-6}</var> 以下のとき正解と判定される。</p>"
        "<p>Your answer is considered correct if the absolute or relative error "
        "from the true answer is at most <var>10^{-6}</var>.</p>"
        "</body></html>"
    )
    absolute, relative = _parse_error_tolerances(atcoder_html)
    assert absolute == pytest.approx(1e-6)
    assert relative == pytest.approx(1e-6)

    html_sup = "<p>Absolute or relative error should not exceed 10<sup>-6</sup>.</p>"
    absolute, relative = _parse_error_tolerances(html_sup)
    assert absolute == pytest.approx(1e-6)
    assert relative == pytest.approx(1e-6)

    html_abs = "<p>The absolute error must be at most 1e-9.</p>"
    assert _parse_error_tolerances(html_abs) == (pytest.approx(1e-9), None)

    html_rel = "<p>The relative error must not exceed 10^{-5}.</p>"
    absolute, relative = _parse_error_tolerances(html_rel)
    assert absolute is None
    assert relative == pytest.approx(1e-5)

    html_product = "<p>Absolute error must be at most 1.5 × 10^{-6}.</p>"
    absolute, _relative = _parse_error_tolerances(html_product)
    assert absolute == pytest.approx(1.5e-6)


def test_parse_atcoder_problem_extracts_tolerance():
    html = ATCODER_HTML.replace(
        "<p>Time Limit: 2 sec / Memory Limit: 1024 MB</p>",
        "<p>Time Limit: 2 sec / Memory Limit: 1024 MB</p>"
        "<p>Your answer is considered correct if the absolute or relative error "
        "is at most <var>10^{-6}</var>.</p>",
    )
    problem = parse_problem(html, "https://atcoder.jp/contests/abc123/tasks/abc123_a")
    assert problem.absolute_error == pytest.approx(1e-6)
    assert problem.relative_error == pytest.approx(1e-6)
    assert "許容誤差" in problem.limit_text


def test_parse_codeforces_problem_extracts_tolerance():
    html = CODEFORCES_HTML.replace(
        "<p>Add them.</p>",
        "<p>Your answer is considered correct if the absolute or relative error "
        "does not exceed 10<sup>-6</sup>.</p>",
    )
    problem = parse_problem(html, "https://codeforces.com/contest/1234/problem/A")
    assert problem.absolute_error == pytest.approx(1e-6)
    assert problem.relative_error == pytest.approx(1e-6)


def test_output_normalization_and_diff():
    assert normalize_output("1  \r\n2\t\n\n") == "1\n2"
    assert outputs_match("3\n", "3")
    assert outputs_match("1 2  \n3\n\n", "1 2\n3")
    assert output_diff("3", "4")
    assert not output_diff("3\n", "3")


def test_outputs_match_treats_any_whitespace_as_separator():
    # AtCoder / Codeforces token checkers accept spaces and newlines
    # interchangeably between tokens.
    assert outputs_match("1  2", "1 2")
    assert outputs_match("1\n2\n3", "1 2 3")
    assert outputs_match("3 4", "3\n4")
    assert outputs_match("3\n4", "3 4")
    assert outputs_match("1\t2\r\n3", "1 2\n3")
    assert outputs_match(" 3 \n\n", "3")
    assert not outputs_match("1 2", "1 3")
    assert not outputs_match("1 2", "1 2 3")
    assert not outputs_match("1 2 3", "1 2")
    assert not outputs_match("Yes No", "Yes\nNo\nExtra")
    assert not outputs_match("3.0", "3")


def test_outputs_match_with_tolerance():
    expected = "3.141592653589793"
    assert not outputs_match("3.141592654", expected)
    assert outputs_match(
        "3.141592654",
        expected,
        absolute_error=1e-6,
        relative_error=1e-6,
    )
    assert outputs_match(
        "3.14",
        expected,
        absolute_error=1e-2,
        relative_error=None,
    )
    assert not outputs_match(
        "3.14",
        expected,
        absolute_error=1e-6,
        relative_error=1e-6,
    )
    # Relative tolerance is scaled by max(1, |expected|).
    assert outputs_match(
        "1000000.5",
        "1000000",
        absolute_error=None,
        relative_error=1e-6,
    )
    assert not outputs_match(
        "1000002",
        "1000000",
        absolute_error=None,
        relative_error=1e-6,
    )
    # Non-numeric tokens must still match exactly, extra tokens are rejected.
    assert outputs_match(
        "3.0000001 Yes",
        "3\nYes\n",
        absolute_error=1e-6,
        relative_error=1e-6,
    )
    assert not outputs_match(
        "3\nNo\n",
        "3\nYes\n",
        absolute_error=1e-6,
        relative_error=1e-6,
    )
    assert not outputs_match(
        "3\nYes\nextra",
        "3\nYes",
        absolute_error=1e-6,
        relative_error=1e-6,
    )
    assert not outputs_match(
        "3.0",
        "3.0 4.0",
        absolute_error=1e-6,
        relative_error=1e-6,
    )


def test_judge_result_verdicts():
    sample = SampleCase("Sample 1", "1 2", "3")
    assert judge_result(0, RunResult(STATUS_OK, stdout="3\n", elapsed_ms=5), sample).verdict == "AC"
    assert judge_result(0, RunResult(STATUS_OK, stdout="4\n", elapsed_ms=5), sample).verdict == "WA"
    assert judge_result(0, RunResult(STATUS_TLE), sample).verdict == "TLE"
    assert judge_result(0, RunResult(STATUS_RE, exit_code=1), sample).verdict == "RE"
    assert judge_result(0, RunResult(STATUS_CE, stderr="err", compile_ms=10), sample).verdict == "CE"
    assert judge_result(0, RunResult(STATUS_ERROR, message="no g++"), sample).verdict == "ERR"

    pi_sample = SampleCase("Sample 1", "2", "3.141592653589793")
    actual = RunResult(STATUS_OK, stdout="3.141592654\n", elapsed_ms=5)
    assert judge_result(0, actual, pi_sample).verdict == "WA"
    assert (
        judge_result(
            0,
            actual,
            pi_sample,
            absolute_error=1e-6,
            relative_error=1e-6,
        ).verdict
        == "AC"
    )


def test_save_and_load_problem_roundtrip(tmp_path):
    problem = Problem(
        platform="atcoder",
        url="https://atcoder.jp/contests/abc123/tasks/abc123_a",
        title="A - Test",
        slug="abc123_a",
        samples=(SampleCase("Sample 1", "1 2", "3"),),
        time_limit_ms=2000,
        memory_limit_mb=1024,
        absolute_error=1e-6,
        relative_error=1e-6,
    )
    target = save_problem(tmp_path / "prob", problem)
    assert target.name == ".kyopro_tests.json"
    raw = json.loads(target.read_text(encoding="utf-8"))
    assert raw["samples"][0]["output"] == "3"
    assert raw["absolute_error"] == 1e-6
    assert raw["relative_error"] == 1e-6
    loaded = load_problem(tmp_path / "prob")
    assert loaded == problem
    assert load_problem(tmp_path / "missing") is None
