"""Problem statement import (AtCoder / Codeforces) and sample-case testing."""

from __future__ import annotations

import difflib
import html
import json
import math
import os
import re
import shutil
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .fsutil import write_text_atomic
from .runner import (
    STATUS_CANCELLED,
    STATUS_CE,
    STATUS_ERROR,
    STATUS_OLE,
    STATUS_OK,
    STATUS_RE,
    STATUS_TLE,
    RunRequest,
    RunResult,
    execute,
)

TESTS_FILENAME = ".kyopro_tests.json"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0 Safari/537.36 KyoproEditor/1.8"
)
MAX_PAGE_BYTES = 4 * 1024 * 1024
COOKIE_ENV_VARS: dict[str, tuple[str, str]] = {
    "atcoder": (
        "KYOPRO_EDITOR_ATCODER_COOKIE",
        "KYOPRO_EDITOR_ATCODER_COOKIE_FILE",
    ),
    "codeforces": (
        "KYOPRO_EDITOR_CODEFORCES_COOKIE",
        "KYOPRO_EDITOR_CODEFORCES_COOKIE_FILE",
    ),
}

VERDICT_AC = "AC"
VERDICT_WA = "WA"
VERDICT_TLE = "TLE"
VERDICT_RE = "RE"
VERDICT_CE = "CE"
VERDICT_OLE = "OLE"
VERDICT_ERROR = "ERR"
VERDICT_CANCELLED = "中断"


class ProblemError(Exception):
    """Raised when a page cannot be fetched or parsed."""


@dataclass(frozen=True)
class SampleCase:
    name: str
    input: str
    output: str


@dataclass(frozen=True)
class Problem:
    platform: str
    url: str
    title: str
    slug: str
    samples: tuple[SampleCase, ...]
    time_limit_ms: int | None = None
    memory_limit_mb: int | None = None
    absolute_error: float | None = None
    relative_error: float | None = None

    @property
    def limit_text(self) -> str:
        parts: list[str] = []
        if self.time_limit_ms:
            seconds = self.time_limit_ms / 1000.0
            parts.append(f"制限時間 {seconds:g} 秒")
        if self.memory_limit_mb:
            parts.append(f"メモリ {self.memory_limit_mb} MB")
        if self.absolute_error is not None and self.relative_error is not None:
            parts.append(f"許容誤差 {self.absolute_error:g}")
        elif self.absolute_error is not None:
            parts.append(f"絶対誤差 {self.absolute_error:g}")
        elif self.relative_error is not None:
            parts.append(f"相対誤差 {self.relative_error:g}")
        return " / ".join(parts)


@dataclass
class CaseOutcome:
    index: int
    verdict: str
    elapsed_ms: int = 0
    compile_ms: int = 0
    status: str = ""
    stdout: str = ""
    stderr: str = ""
    message: str = ""
    exit_code: int | None = None
    expected: str = ""
    input_text: str = ""


# ---------------------------------------------------------------------------
# HTML helpers
# ---------------------------------------------------------------------------


def _strip_tags(fragment: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", fragment)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text)


def _clean_pre(fragment: str) -> str:
    text = _strip_tags(fragment).replace("\r\n", "\n").replace("\r", "\n")
    return text.strip("\n")


def _plain_text(fragment: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", fragment)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t]+", " ", text)


def _parse_time_ms(value: str, unit: str) -> int:
    number = float(value)
    lowered = unit.lower()
    if lowered.startswith("ms") or lowered.startswith("milli") or lowered == "ミリ秒":
        return int(round(number))
    if lowered.startswith("min") or lowered == "分":
        return int(round(number * 60_000))
    return int(round(number * 1000))


def _memory_mb(value: str, unit: str) -> int:
    number = int(value)
    lowered = unit.lower()
    if lowered.startswith("g"):
        return number * 1024
    if lowered.startswith("k"):
        return max(1, number // 1024)
    return number


_SUPERSCRIPT_TRANSLATION = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
_TOLERANCE_TOKEN_RE = re.compile(
    r"10\s*\^\s*\{?\s*(?P<exp10>[+\-]?\s*\d+)\s*\}?"
    r"|(?P<mantissa>\d+(?:\.\d+)?|\.\d+)\s*[eE]\s*(?P<exp>[+\-]?\s*\d+)"
    r"|(?P<decimal>\d+\.\d+|\.\d+)"
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？])|(?<=[.!?])(?=\s)|\n+")


def _tolerance_text(html_text: str) -> str:
    text = re.sub(r"(?is)<sup[^>]*>(.*?)</sup>", r"^\1", html_text)
    text = _plain_text(text)
    text = text.translate(_SUPERSCRIPT_TRANSLATION)
    text = (
        text.replace("−", "-")
        .replace("–", "-")
        .replace("－", "-")
    )
    # Turn "1.5 × 10^-6" / "1.5 * 10^{-6}" into "1.5e-6".
    text = re.sub(
        r"(\d+(?:\.\d+)?|\.\d+)\s*[x×*]\s*10\s*\^\s*\{?\s*([+\-]?\s*\d+)\s*\}?",
        lambda m: f"{m.group(1)}e{m.group(2).replace(' ', '')}",
        text,
    )
    return text


def _parse_error_tolerances(
    html_text: str,
) -> tuple[float | None, float | None]:
    """Extract absolute/relative error tolerances from the statement text."""
    absolute: float | None = None
    relative: float | None = None
    text = _tolerance_text(html_text)
    for sentence in _SENTENCE_SPLIT_RE.split(text):
        if not sentence or not re.search(r"error|誤差", sentence, re.IGNORECASE):
            continue
        abs_keyword = bool(re.search(r"absolute|絶対", sentence, re.IGNORECASE))
        rel_keyword = bool(re.search(r"relative|相対", sentence, re.IGNORECASE))
        if not abs_keyword and not rel_keyword:
            continue
        scientific: list[float] = []
        decimals: list[float] = []
        for match in _TOLERANCE_TOKEN_RE.finditer(sentence):
            try:
                if match.group("exp10") is not None:
                    exponent = int(match.group("exp10").replace(" ", ""))
                    scientific.append(10.0 ** exponent)
                elif match.group("mantissa") is not None:
                    mantissa = match.group("mantissa")
                    exponent = int(match.group("exp").replace(" ", ""))
                    scientific.append(float(f"{mantissa}e{exponent}"))
                else:
                    decimals.append(float(match.group("decimal")))
            except (ValueError, OverflowError):
                continue
        tolerance: float | None = None
        for value in scientific:
            if 0.0 < value <= 1.0:
                tolerance = value
                break
        if tolerance is None:
            for value in decimals:
                if 0.0 < value < 0.1:
                    tolerance = value
                    break
        if tolerance is None:
            continue
        if abs_keyword and rel_keyword:
            if absolute is None:
                absolute = tolerance
            if relative is None:
                relative = tolerance
        elif abs_keyword:
            if absolute is None:
                absolute = tolerance
        else:
            if relative is None:
                relative = tolerance
        if absolute is not None and relative is not None:
            break
    return absolute, relative


# ---------------------------------------------------------------------------
# URL detection
# ---------------------------------------------------------------------------

_ATCODER_URL_RE = re.compile(
    r"^https?://(?:www\.)?atcoder\.jp/contests/(?P<contest>[A-Za-z0-9_-]+)/tasks/(?P<task>[A-Za-z0-9_.-]+)/?",
    re.IGNORECASE,
)
_CODEFORCES_URL_RE = re.compile(
    r"^https?://(?:www\.|m\.)?codeforces\.(?:com|russia\.ru)/(?:(?:problemset/problem)|(?:contest))/"
    r"(?P<contest>\d+)/(?:problem/)?(?P<index>[A-Za-z][A-Za-z0-9]*)/?",
    re.IGNORECASE,
)


def canonical_problem_url(url: str) -> str | None:
    """Normalize an AtCoder / Codeforces problem URL, or return ``None``."""
    value = (url or "").strip()
    if not value:
        return None
    if "://" not in value:
        value = "https://" + value
    match = _ATCODER_URL_RE.match(value)
    if match:
        contest = match.group("contest")
        task = match.group("task")
        return f"https://atcoder.jp/contests/{contest}/tasks/{task}"
    match = _CODEFORCES_URL_RE.match(value)
    if match:
        contest = match.group("contest")
        index = match.group("index").upper()
        return f"https://codeforces.com/problemset/problem/{contest}/{index}"
    return None


def detect_platform(url: str) -> str | None:
    canonical = canonical_problem_url(url)
    if canonical is None:
        return None
    if "atcoder.jp" in canonical:
        return "atcoder"
    if "codeforces.com" in canonical:
        return "codeforces"
    return None


def _problem_slug(url: str) -> str:
    match = _ATCODER_URL_RE.match(url)
    if match:
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", match.group("task"))
    match = _CODEFORCES_URL_RE.match(url)
    if match:
        return f"{match.group('contest')}{match.group('index').upper()}"
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", url)[-40:] or "problem"


# ---------------------------------------------------------------------------
# AtCoder parser
# ---------------------------------------------------------------------------

_ATCODER_SAMPLE_RE = re.compile(
    r"<h3[^>]*>(?P<heading>(?:(?!</h3>).)*?)</h3>\s*"
    r"(?:\s*<(?:div|section)[^>]*>\s*)*"
    r"<pre[^>]*>(?P<body>.*?)</pre>",
    re.IGNORECASE | re.DOTALL,
)
_ATCODER_HEADING_RE = re.compile(
    r"^(?:sample\s+input|sample\s+output|入力例|出力例)\s*(\d+)",
    re.IGNORECASE,
)
_ATCODER_TIME_RE = re.compile(
    r"(?:Time\s+Limit|実行時間制限)\s*[:：]\s*([0-9]+(?:\.[0-9]+)?)\s*"
    r"(ms|milliseconds?|sec(?:onds?)?|ミリ秒|秒)",
    re.IGNORECASE,
)
_ATCODER_MEMORY_RE = re.compile(
    r"(?:Memory\s+Limit|メモリ制限)\s*[:：]\s*([0-9]+)\s*(GiB|GB|MiB|MB|KiB|KB)",
    re.IGNORECASE,
)


def _parse_atcoder(html_text: str, url: str) -> Problem:
    statement_match = re.search(
        r'<div[^>]+id=["\']task-statement["\'][^>]*>(.*)',
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    statement = statement_match.group(1) if statement_match else html_text

    inputs: dict[int, str] = {}
    outputs: dict[int, str] = {}
    for match in _ATCODER_SAMPLE_RE.finditer(statement):
        heading = _plain_text(match.group("heading")).strip()
        heading_match = _ATCODER_HEADING_RE.match(heading)
        if not heading_match:
            continue
        index = int(heading_match.group(1))
        is_input = "input" in heading.lower() or heading.startswith("入力例")
        body = _clean_pre(match.group("body"))
        if is_input:
            inputs.setdefault(index, body)
        elif index not in outputs:
            outputs[index] = body
    indices = sorted(set(inputs) & set(outputs))
    if not indices:
        raise ProblemError("AtCoder の問題ページからサンプルケースを見つけられませんでした。")
    samples = tuple(
        SampleCase(f"Sample {index}", inputs[index], outputs[index])
        for index in indices
    )

    title = ""
    title_match = re.search(
        r"<title[^>]*>(.*?)</title>", html_text, re.IGNORECASE | re.DOTALL
    )
    if title_match:
        title = html.unescape(re.sub(r"\s+", " ", _strip_tags(title_match.group(1)))).strip()
        title = re.sub(r"\s*-\s*AtCoder\s*$", "", title, flags=re.IGNORECASE).strip()

    # Limits are usually shown just above the statement (outside it).
    text = _plain_text(html_text)
    time_match = _ATCODER_TIME_RE.search(text)
    time_limit_ms = (
        _parse_time_ms(time_match.group(1), time_match.group(2))
        if time_match
        else None
    )
    memory_match = _ATCODER_MEMORY_RE.search(text)
    memory_limit_mb = (
        _memory_mb(memory_match.group(1), memory_match.group(2))
        if memory_match
        else None
    )
    absolute_error, relative_error = _parse_error_tolerances(html_text)

    if not title:
        title = _problem_slug(url)
    return Problem(
        platform="atcoder",
        url=url,
        title=title,
        slug=_problem_slug(url),
        samples=samples,
        time_limit_ms=time_limit_ms,
        memory_limit_mb=memory_limit_mb,
        absolute_error=absolute_error,
        relative_error=relative_error,
    )


# ---------------------------------------------------------------------------
# Codeforces parser
# ---------------------------------------------------------------------------

_CF_BLOCK_RE = re.compile(
    r'<div[^>]+class=["\'][^"\']*\b(?P<kind>input|output)\b[^"\']*["\'][^>]*>'
    r".*?<pre[^>]*>(?P<body>.*?)</pre>",
    re.IGNORECASE | re.DOTALL,
)
_CF_TITLE_RE = re.compile(
    r'<div[^>]+class=["\']problem-statement["\'][^>]*>.*?'
    r'<div[^>]+class=["\']title["\'][^>]*>(?P<title>.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
_CF_TIME_RE = re.compile(
    r"time\s+limit\s+per\s+test\s*[:：]?\s*([0-9]+(?:\.[0-9]+)?)\s*"
    r"(milliseconds?|seconds?|ms|s)\b",
    re.IGNORECASE,
)
_CF_MEMORY_RE = re.compile(
    r"memory\s+limit\s+per\s+test\s*[:：]?\s*([0-9]+)\s*"
    r"(megabytes?|kilobytes?|gigabytes?|MB|KB|GB)\b",
    re.IGNORECASE,
)


def _parse_codeforces(html_text: str, url: str) -> Problem:
    start_match = re.search(
        r'<div[^>]+class=["\'][^"\']*\bsample-test\b[^"\']*["\'][^>]*>',
        html_text,
        re.IGNORECASE,
    )
    region = html_text
    if start_match:
        region = html_text[start_match.end():]
        end_match = re.search(
            r'<div[^>]+class=["\'][^"\']*\b(note|problem-statement)\b',
            region,
            re.IGNORECASE,
        )
        if end_match:
            region = region[: end_match.start()]

    samples: list[SampleCase] = []
    pending_input: str | None = None
    for match in _CF_BLOCK_RE.finditer(region):
        kind = match.group("kind").lower()
        body = _clean_pre(match.group("body"))
        if kind == "input":
            pending_input = body
        elif kind == "output" and pending_input is not None:
            samples.append(
                SampleCase(f"Sample {len(samples) + 1}", pending_input, body)
            )
            pending_input = None
    if not samples:
        raise ProblemError(
            "Codeforces の問題ページからサンプルケースを見つけられませんでした。"
        )

    title = ""
    title_match = _CF_TITLE_RE.search(html_text)
    if title_match:
        title = html.unescape(
            re.sub(r"\s+", " ", _strip_tags(title_match.group("title")))
        ).strip()
    if not title:
        fallback = re.search(
            r"<title[^>]*>(.*?)</title>", html_text, re.IGNORECASE | re.DOTALL
        )
        if fallback:
            title = html.unescape(_strip_tags(fallback.group(1))).strip()
            title = re.sub(r"\s*-\s*Codeforces\s*$", "", title, flags=re.IGNORECASE).strip()
    if not title:
        title = _problem_slug(url)

    text = _plain_text(html_text)
    time_match = _CF_TIME_RE.search(text)
    time_limit_ms = (
        _parse_time_ms(time_match.group(1), time_match.group(2))
        if time_match
        else None
    )
    memory_match = _CF_MEMORY_RE.search(text)
    memory_limit_mb = (
        _memory_mb(memory_match.group(1), memory_match.group(2))
        if memory_match
        else None
    )
    absolute_error, relative_error = _parse_error_tolerances(html_text)
    return Problem(
        platform="codeforces",
        url=url,
        title=title,
        slug=_problem_slug(url),
        samples=tuple(samples),
        time_limit_ms=time_limit_ms,
        memory_limit_mb=memory_limit_mb,
        absolute_error=absolute_error,
        relative_error=relative_error,
    )


def parse_problem(html_text: str, url: str) -> Problem:
    canonical = canonical_problem_url(url)
    if canonical is None:
        raise ProblemError("AtCoder または Codeforces の問題 URL ではありません。")
    if "atcoder.jp" in canonical:
        return _parse_atcoder(html_text, canonical)
    return _parse_codeforces(html_text, canonical)


def fetch_url_candidates(url: str) -> list[str]:
    """URLs to try when fetching *url* (keeps both Codeforces URL forms)."""
    canonical = canonical_problem_url(url)
    if canonical is None:
        return []
    candidates = [canonical]
    if "codeforces.com" in canonical:
        match = re.match(
            r"https://codeforces\.com/problemset/problem/(\d+)/([A-Za-z0-9]+)$",
            canonical,
        )
        if match:
            contest_id, index = match.groups()
            contest_url = (
                f"https://codeforces.com/contest/{contest_id}/problem/{index}"
            )
            candidates.append(contest_url)
    elif "atcoder.jp" in canonical:
        # Contests such as AtCoder Daily Training reuse past ABC tasks (e.g.
        # /contests/adt_all_.../tasks/abc319_a) and may hide them from
        # anonymous viewers. The same statement is available under the
        # original contest (abc319) for the task id abc319_a.
        match = re.match(
            r"https://atcoder\.jp/contests/([^/]+)/tasks/([^/]+)$",
            canonical,
        )
        if match:
            contest, task = match.groups()
            origin, separator, _suffix = task.rpartition("_")
            if separator and origin and origin != contest:
                candidates.append(
                    f"https://atcoder.jp/contests/{origin}/tasks/{task}"
                )
    return candidates


def _cookie_platform_for_url(url: str) -> str | None:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host == "atcoder.jp" or host.endswith(".atcoder.jp"):
        return "atcoder"
    if (
        host == "codeforces.com"
        or host.endswith(".codeforces.com")
        or host == "codeforces.russia.ru"
    ):
        return "codeforces"
    return None


def _cookie_header_for_url(url: str) -> str | None:
    """Read an optional session Cookie header from an environment variable.

    Only the cookie for the target host is ever sent; the value is never
    logged or stored by the application.
    """
    platform = _cookie_platform_for_url(url)
    if platform is None:
        return None
    env_name, file_env_name = COOKIE_ENV_VARS[platform]
    value = os.environ.get(env_name, "").strip()
    if not value:
        cookie_file = os.environ.get(file_env_name, "").strip()
        if cookie_file:
            try:
                value = Path(cookie_file).expanduser().read_text(
                    encoding="utf-8"
                ).strip()
            except OSError:
                value = ""
    if not value:
        return None
    value = "; ".join(
        line.strip() for line in value.splitlines() if line.strip()
    )
    if value.lower().startswith("cookie:"):
        value = value[7:].strip()
    if platform == "atcoder":
        if (
            "revel_session=" not in value.lower()
            and ";" not in value
        ):
            # Also accept a bare REVEL_SESSION cookie value.
            value = "REVEL_SESSION=" + value
    elif platform == "codeforces":
        if "=" not in value and ";" not in value:
            value = "JSESSIONID=" + value
    return value or None


def fetch_problem(url: str, timeout: float = 20.0) -> Problem:
    canonical = canonical_problem_url(url)
    if canonical is None:
        raise ProblemError("AtCoder または Codeforces の問題 URL ではありません。")
    last_error = "問題ページを取得できませんでした"
    platform = _cookie_platform_for_url(canonical)
    cookie_used = False
    for fetch_url in fetch_url_candidates(url):
        headers = {"User-Agent": USER_AGENT, "Accept-Language": "ja,en;q=0.8"}
        cookie = _cookie_header_for_url(fetch_url)
        if cookie:
            headers["Cookie"] = cookie
            cookie_used = True
        request = urllib.request.Request(fetch_url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read(MAX_PAGE_BYTES)
                charset = response.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}"
            continue
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_error = str(exc)
            continue
        try:
            text = raw.decode(charset, errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        try:
            return parse_problem(text, canonical)
        except ProblemError as exc:
            last_error = str(exc)
            continue

    hint = ""
    if platform == "atcoder":
        if cookie_used:
            hint = (
                " Cookie は送信しましたが取得できませんでした"
                "（有効期限切れ・値の誤り・コンテスト未参加などの可能性があります）。"
            )
        else:
            hint = (
                " 開催中の AtCoder コンテストの問題はログインが必要です。"
                "ブラウザ拡張でページを送るか、環境変数 "
                "KYOPRO_EDITOR_ATCODER_COOKIE に REVEL_SESSION を含む Cookie を"
                "設定してアプリを再起動してください。"
            )
    elif platform == "codeforces":
        if cookie_used:
            hint = (
                " Cookie は送信しましたが取得できませんでした"
                "（有効期限切れ・値の誤りなどの可能性があります）。"
            )
        else:
            hint = (
                " ログインが必要な場合は環境変数 "
                "KYOPRO_EDITOR_CODEFORCES_COOKIE に Cookie を設定してください。"
            )
    raise ProblemError(
        "問題ページを取得できませんでした"
        "（コンテスト開始前・ログインが必要・URL の誤りの可能性があります）: "
        f"{last_error}。{hint}"
    )


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def problem_to_dict(problem: Problem) -> dict:
    return {
        "platform": problem.platform,
        "url": problem.url,
        "title": problem.title,
        "slug": problem.slug,
        "time_limit_ms": problem.time_limit_ms,
        "memory_limit_mb": problem.memory_limit_mb,
        "absolute_error": problem.absolute_error,
        "relative_error": problem.relative_error,
        "samples": [
            {"name": sample.name, "input": sample.input, "output": sample.output}
            for sample in problem.samples
        ],
    }


def problem_from_dict(data: dict) -> Problem:
    if not isinstance(data, dict):
        raise ProblemError("テスト定義の形式が正しくありません。")
    raw_samples = data.get("samples")
    if not isinstance(raw_samples, list):
        raw_samples = []
    samples: list[SampleCase] = []
    for index, entry in enumerate(raw_samples, start=1):
        if not isinstance(entry, dict):
            continue
        samples.append(
            SampleCase(
                str(entry.get("name") or f"Sample {index}"),
                str(entry.get("input", "")),
                str(entry.get("output", "")),
            )
        )
    url = str(data.get("url", ""))
    return Problem(
        platform=str(data.get("platform") or detect_platform(url) or "unknown"),
        url=url,
        title=str(data.get("title") or ""),
        slug=str(data.get("slug") or _problem_slug(url)),
        samples=tuple(samples),
        time_limit_ms=(
            int(data["time_limit_ms"])
            if isinstance(data.get("time_limit_ms"), (int, float))
            else None
        ),
        memory_limit_mb=(
            int(data["memory_limit_mb"])
            if isinstance(data.get("memory_limit_mb"), (int, float))
            else None
        ),
        absolute_error=(
            float(data["absolute_error"])
            if isinstance(data.get("absolute_error"), (int, float))
            and not isinstance(data.get("absolute_error"), bool)
            else None
        ),
        relative_error=(
            float(data["relative_error"])
            if isinstance(data.get("relative_error"), (int, float))
            and not isinstance(data.get("relative_error"), bool)
            else None
        ),
    )


def save_problem(directory: Path, problem: Problem) -> Path:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / TESTS_FILENAME
    write_text_atomic(
        target, json.dumps(problem_to_dict(problem), ensure_ascii=False, indent=2) + "\n"
    )
    return target


def load_problem(directory: Path) -> Problem | None:
    target = Path(directory) / TESTS_FILENAME
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        return problem_from_dict(data)
    except ProblemError:
        return None


# ---------------------------------------------------------------------------
# Sample judging and worker
# ---------------------------------------------------------------------------


def normalize_output(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = [line.rstrip() for line in lines]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


_OUTPUT_NUMBER_RE = re.compile(
    r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$"
)


def _parse_output_number(token: str) -> float | None:
    if not _OUTPUT_NUMBER_RE.match(token):
        return None
    try:
        value = float(token)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def outputs_match(
    actual: str,
    expected: str,
    *,
    absolute_error: float | None = None,
    relative_error: float | None = None,
) -> bool:
    # AtCoder / Codeforces standard checkers compare whitespace-separated
    # tokens, so a newline and a space are interchangeable as separators.
    expected_tokens = normalize_output(expected).split()
    actual_tokens = normalize_output(actual).split()
    if len(expected_tokens) != len(actual_tokens):
        return False
    has_tolerance = absolute_error is not None or relative_error is not None
    for expected_token, actual_token in zip(expected_tokens, actual_tokens):
        if not has_tolerance:
            if actual_token != expected_token:
                return False
            continue
        expected_number = _parse_output_number(expected_token)
        if expected_number is None:
            if actual_token != expected_token:
                return False
            continue
        actual_number = _parse_output_number(actual_token)
        if actual_number is None:
            return False
        difference = abs(actual_number - expected_number)
        if difference == 0.0:
            continue
        if absolute_error is not None and difference <= absolute_error:
            continue
        if (
            relative_error is not None
            and difference <= relative_error * max(1.0, abs(expected_number))
        ):
            continue
        return False
    return True


def output_diff(actual: str, expected: str) -> str:
    expected_norm = normalize_output(expected)
    actual_norm = normalize_output(actual)
    if expected_norm == actual_norm:
        return ""
    diff = difflib.unified_diff(
        expected_norm.split("\n") if expected_norm else [],
        actual_norm.split("\n") if actual_norm else [],
        fromfile="期待出力",
        tofile="実際の出力",
        lineterm="",
    )
    return "\n".join(diff)


def judge_result(
    index: int,
    result: RunResult,
    sample: SampleCase,
    *,
    absolute_error: float | None = None,
    relative_error: float | None = None,
) -> CaseOutcome:
    outcome = CaseOutcome(
        index=index,
        verdict=VERDICT_ERROR,
        elapsed_ms=result.elapsed_ms,
        compile_ms=result.compile_ms,
        status=result.status,
        stdout=result.stdout,
        stderr=result.stderr,
        message=result.message,
        exit_code=result.exit_code,
        expected=sample.output,
        input_text=sample.input,
    )
    if result.status == STATUS_CE:
        outcome.verdict = VERDICT_CE
    elif result.status == STATUS_CANCELLED:
        outcome.verdict = VERDICT_CANCELLED
    elif result.status == STATUS_TLE:
        outcome.verdict = VERDICT_TLE
    elif result.status == STATUS_OLE:
        outcome.verdict = VERDICT_OLE
    elif result.status == STATUS_RE:
        outcome.verdict = VERDICT_RE
    elif result.status == STATUS_ERROR:
        outcome.verdict = VERDICT_ERROR
    elif result.status == STATUS_OK:
        outcome.verdict = (
            VERDICT_AC
            if outputs_match(
                result.stdout,
                sample.output,
                absolute_error=absolute_error,
                relative_error=relative_error,
            )
            else VERDICT_WA
        )
    return outcome


class ProblemFetchWorker(QThread):
    """Fetch and parse a problem page off the UI thread.

    When *html* is given (for example HTML captured from the browser extension
    using the logged-in browser session), no network request is made.
    """

    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, url: str, html: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.url = url
        self.html = html

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            if self.html is not None:
                problem = parse_problem(self.html, self.url)
            else:
                problem = fetch_problem(self.url)
        except ProblemError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            self.failed.emit(f"問題の取得中にエラーが発生しました: {exc}")
        else:
            self.completed.emit(problem)


class SampleRunWorker(QThread):
    """Compile once, then run every sample case with a shared binary cache."""

    case_finished = Signal(object)
    completed = Signal(object)

    def __init__(
        self,
        request: RunRequest,
        samples: tuple[SampleCase, ...],
        timeout_ms: int | None = None,
        parent=None,
        *,
        absolute_error: float | None = None,
        relative_error: float | None = None,
    ) -> None:
        super().__init__(parent)
        self.request = request
        self.samples = samples
        self.timeout_ms = timeout_ms
        self.absolute_error = absolute_error
        self.relative_error = relative_error
        self.outcomes: list[CaseOutcome] = []
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:  # noqa: D401 - QThread entry point
        temp_dir: Path | None = None
        try:
            cache_dir = self.request.cache_dir
            if cache_dir is None:
                temp_dir = Path(tempfile.mkdtemp(prefix="kyopro-samples-"))
                cache_dir = temp_dir
            base_request = replace(self.request, cache_dir=cache_dir)
            outcomes: list[CaseOutcome] = []
            for index, sample in enumerate(self.samples):
                if self._cancel.is_set():
                    break
                request = replace(
                    base_request,
                    stdin_text=sample.input,
                    timeout_ms=(
                        self.timeout_ms
                        if self.timeout_ms is not None
                        else base_request.timeout_ms
                    ),
                )
                result = execute(request, self._cancel)
                outcome = judge_result(
                    index,
                    result,
                    sample,
                    absolute_error=self.absolute_error,
                    relative_error=self.relative_error,
                )
                outcomes.append(outcome)
                self.outcomes = outcomes
                self.case_finished.emit(outcome)
                if (
                    index == 0
                    and result.elapsed_ms == 0
                    and result.status in (STATUS_CE, STATUS_ERROR)
                ):
                    break
            self.completed.emit(outcomes)
        except Exception as exc:  # pragma: no cover - defensive
            failure = CaseOutcome(
                index=0,
                verdict=VERDICT_ERROR,
                status=STATUS_ERROR,
                message=f"サンプル実行中にエラーが発生しました: {exc}",
            )
            self.outcomes = [failure]
            self.completed.emit([failure])
        finally:
            if temp_dir is not None:
                shutil.rmtree(temp_dir, ignore_errors=True)
