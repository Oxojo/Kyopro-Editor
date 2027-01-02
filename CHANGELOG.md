# Changelog

## 1.8.8

- Accept a bare AtCoder `REVEL_SESSION` cookie value in
  `KYOPRO_EDITOR_ATCODER_COOKIE` / `_COOKIE_FILE` (automatically prefixed with
  `REVEL_SESSION=` when no cookie name is present).
- Show clearer diagnostics when an AtCoder ongoing-contest page returns 404:
  indicate whether a Cookie was sent, and how to supply it via the browser
  extension or `KYOPRO_EDITOR_ATCODER_COOKIE`.

## 1.8.7

- Support optional authenticated problem fetching via session cookies supplied
  through environment variables:
  - `KYOPRO_EDITOR_ATCODER_COOKIE` / `KYOPRO_EDITOR_ATCODER_COOKIE_FILE`
  - `KYOPRO_EDITOR_CODEFORCES_COOKIE` / `KYOPRO_EDITOR_CODEFORCES_COOKIE_FILE`
  Cookies are sent only to the matching host, never stored or logged, and are
  useful for login-required / ongoing contest problem pages when the browser
  extension is not used.

## 1.8.6

- AtCoder: when a contest reuses a past task (e.g. AtCoder Daily Training
  `/contests/adt_all_.../tasks/abc319_a` returning 404 anonymously), fall back
  to the original contest task page (`/contests/abc319/tasks/abc319_a`).

## 1.8.5

- Browser extension 1.1.0: capture the current problem page HTML from the
  live tab (using the browser's logged-in session) and send it to the app.
  Login-protected pages can now be imported without copying cookies; the HTML
  is parsed directly and no cookies are stored.
- Receiver accepts an optional `html` field (up to 2M characters) and emits
  `problem_html_received`; app falls back to server-side fetch when no HTML is
  supplied (e.g. extension-less browser detection).

## 1.8.4

- Make problem fetching fall back to the Codeforces `/contest/<id>/problem/<index>`
  URL when `/problemset/problem/<id>/<index>` is unavailable (for example while
  a contest is running), and show a clearer error when a problem page cannot be
  fetched (before contest start / login required).

## 1.8.3

- Compare sample outputs as whitespace-separated tokens (like the AtCoder /
  Codeforces standard checkers): spaces, tabs and newlines between tokens are
  interchangeable, so `1 2` and `1\n2` match.

## 1.8.2

- Parse absolute / relative error tolerances from AtCoder and Codeforces
  statements (`10^{-6}`, `1e-6`, `10<sup>-6</sup>`, Japanese and English
  wording) and store them in the problem definition.
- Judge numeric output tokens within the problem's tolerance:
  `|actual - expected| <= absolute_error` or
  `|actual - expected| <= relative_error * max(1, |expected|)`.
  Non-numeric tokens are still compared exactly.
- Show the tolerance in the problem header (`許容誤差 1e-06`).

## 1.8.1

- Add a user-editable new-file template stored at `~/.kyopro_editor/template.cpp`.
  - Edit > テンプレート > 現在の内容を新規ファイルのテンプレートとして保存
  - Edit > テンプレート > テンプレートファイルを開く (template.cpp)
  - Edit > テンプレート > テンプレートを既定に戻す
- New files and imported problem `main.cpp` files now start from the saved
  template; `$0` in the template positions the cursor.

## 1.8.0

- Add problem import for AtCoder and Codeforces: fetch a problem URL, parse
  sample cases, time/memory limits, and create
  `~/.kyopro_editor/problems/<platform>/<slug>/` with `main.cpp` and
  `.kyopro_tests.json`.
- Add the "サンプルケース" panel with "すべて実行": compiles once, runs all
  samples, and reports AC/WA/TLE/RE/CE with timing and output diff details.
- Add loopback problem receiver (`127.0.0.1:17345`, configurable) and a
  bundled Chromium browser extension in `browser-extension/` that sends the
  current AtCoder / Codeforces problem URL automatically.
- Add Windows fallback detection without an extension: combines the foreground
  browser window title with local Chrome/Edge/Brave/Vivaldi/Opera/Firefox
  history to detect the current problem URL.
- New settings `problems.receiver_enabled`, `problems.receiver_port`, and
  `problems.browser_detection`.

## 1.7.0

- Compile-speed overhaul:
  - PCH is now installed as `bits/stdc++.h.gch` and found via `-I <pch_dir>`
    instead of `-include`, avoiding ~130 header re-opens on every compile.
  - Slim PCH (default on) excludes heavy headers such as `<format>` and
    `<chrono>` (about 2x faster than the full PCH locally), with automatic
    full-PCH fallback for code that uses them.
  - Add compiled-binary cache with `-MMD` dependency tracking, LRU pruning
    (24 entries), and a "キャッシュ使用" indicator on cache hits.
  - Add a fast build profile (`-O1`, no debug info).
  - Real-time syntax checking uses the PCH and is cancelled when a run starts.
  - Skip rewriting unchanged source files / stdin before running.
  - Normalize PCH keys (ignore `-I`/warning flags), prune old PCH sets, and
    use event-based waiting in `run_process`.
  - Detect Clang and use `.pch` + `-fpch-instantiate-templates`.
  - New settings: `compiler.slim_pch` and `compiler.cache_binaries`.

## 1.6.0

- Add Coding Ligatures (Cascadia Code bundled, OFL 1.1) with `calt`/`liga`
  OpenType features and an on/off setting. Pre-1.6 configs using the old
  Consolas default migrate to Cascadia Code automatically.
- Change the compile & run shortcut to `Ctrl+Enter` (F5 is removed).

## 1.5.1

- Fix `Shift + wheel` horizontal scrolling in the editor (and support native
  horizontal wheel / touchpad tilt).

## 1.5.0

- Add automatic PCH (precompiled header) support for `bits/stdc++.h`; compiles
  are roughly 2x faster after a one-time background preparation.
- Add an optional Git library feature: clone a repository's `main` branch,
  search headers, insert `#include` lines, and pass `-I` automatically.
- Add a separate library viewer window with syntax-highlighted previews.
- Add snippets (search palette, prefix + `Tab`, placeholders, user JSON).
- Add real-time C++ diagnostics with red/amber squiggles and hover messages.
- Add folder tree, multiple tabs, dark/light themes, session restore.
- Add single-file PyInstaller build and GitHub release workflow.

## 1.0.0

- Initial local editor: async compile/run, autosave, session restore,
  external-change guard, settings, and packaging.
