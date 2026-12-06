"""Generate assets/icon.png and assets/icon.ico from the in-code icon."""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kyopro_editor.icon import render_icon_pixmap  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(size: int) -> bytes:
    pixmap = render_icon_pixmap(size)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pixmap.save(buffer, "PNG"):
        raise RuntimeError("could not encode PNG")
    buffer.close()
    return bytes(data)


def write_ico(path: Path, images: dict[int, bytes]) -> None:
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    payload = bytearray()
    for size in sorted(images):
        png = images[size]
        dimension = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(png), offset
        )
        offset += len(png)
        payload += png
    path.write_bytes(header + bytes(entries) + bytes(payload))


def main() -> int:
    app = QApplication([])  # noqa: F841 - needed for QPixmap/QPainter
    assets = ROOT / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    images = {size: png_bytes(size) for size in SIZES}
    (assets / "icon.png").write_bytes(images[256])
    write_ico(assets / "icon.ico", images)
    print(f"wrote {assets / 'icon.png'}")
    print(f"wrote {assets / 'icon.ico'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
