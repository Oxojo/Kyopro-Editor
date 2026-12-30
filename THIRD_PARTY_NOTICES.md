# Third-party notices

Kyopro Editor itself is MIT-licensed (see `LICENSE`). It uses the following
third-party software.

## PySide6 / Qt

- PySide6 is licensed under the **LGPLv3**.
- Qt is licensed under the **LGPLv3** (or a commercial Qt license).
- Project pages: <https://www.pyside.org/>, <https://www.qt.io/qt-licensing>
- This repository contains the complete application source, so the LGPL
  requirements for relinking/replacing the Qt libraries can be met by
  rebuilding from source.
- The prebuilt Windows executable distributed via GitHub Releases is a
  convenience build that bundles the Qt/PySide6 libraries with PyInstaller.

## Python

- Python is distributed under the PSF License.
- <https://docs.python.org/3/license.html>

## PyInstaller

- PyInstaller is licensed under GPLv2 with a special exception that permits
  distributing bundled applications.
- <https://pyinstaller.org/en/stable/license.html>

## MinGW-w64 / GCC

- Kyopro Editor invokes the user's installed `g++` to compile programs; the
  compiler is not bundled with the application.
- <https://www.mingw-w64.org/>

## Cascadia Code (bundled font)

- Cascadia Code is bundled with the application for coding ligatures.
- Licensed under the **SIL Open Font License, Version 1.1**.
- Copyright (c) 2019 - Present, Microsoft Corporation, with Reserved Font Name
  Cascadia Code.
- License text: `kyopro_editor/assets/fonts/OFL.txt`
- <https://github.com/microsoft/cascadia-code>
