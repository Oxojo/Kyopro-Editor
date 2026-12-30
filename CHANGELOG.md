# Changelog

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
