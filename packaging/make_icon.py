"""Render packaging/encore-studio.ico from the icon SVG.

Used by the release workflow (.github/workflows/release.yml) and fine
to run at a desk:

    python packaging/make_icon.py

The icon artwork is GPL-3.0, the same licence as Studio's code (see
docs/NOTICES.md), so the .ico made from it is GPL-3.0 artwork on the
same terms. The file is generated at build time and not committed.

Needs PySide6 (QtSvg). Each size is rendered straight from the SVG, so
small sizes are drawn for that size, not shrunk from the big one. The
.ico holds PNG-encoded images, which Windows Vista and later read.
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "src" / "encore_studio" / "assets" / "encore-icon.svg"
SIZES = (16, 24, 32, 48, 64, 128, 256)
ICNS_SIZES = (16, 32, 64, 128, 256, 512, 1024)


def render_png(renderer: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    renderer.render(painter)
    painter.end()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    if not image.save(buf, "PNG"):
        raise SystemExit(f"could not encode the {size}px image as PNG")
    return bytes(data)


def pack_ico(images: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size  # 0 means 256 in an ICO entry
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32,
                               len(png), offset)
        blobs += png
        offset += len(png)
    return header + entries + blobs


_ICNS_TYPES = {16: b"icp4", 32: b"icp5", 64: b"icp6", 128: b"ic07",
               256: b"ic08", 512: b"ic09", 1024: b"ic10"}


def pack_icns(images: list[tuple[int, bytes]]) -> bytes:
    """Pack PNG renders into a macOS .icns: the 'icns' header, then
    one length-prefixed PNG per pixel size under its OSType. One
    entry per pixel size is the honest minimum; macOS picks the
    entry whose pixel size fits the place it is drawing."""
    body = b""
    for size, png in images:
        body += _ICNS_TYPES[size] + struct.pack(">I", len(png) + 8) + png
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(
        Path(__file__).with_name("encore-studio.ico")))
    parser.add_argument("--icns", default=None,
                        help="also write a macOS .icns to this path")
    args = parser.parse_args(argv)

    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    renderer = QSvgRenderer(str(SVG))
    if not renderer.isValid():
        print(f"refusing: {SVG} did not load as SVG", file=sys.stderr)
        return 2
    images = [(size, render_png(renderer, size)) for size in SIZES]
    out = Path(args.out)
    out.write_bytes(pack_ico(images))
    print(f"wrote {out} ({out.stat().st_size} bytes, sizes "
          f"{', '.join(str(s) for s in SIZES)})")
    if args.icns:
        icns_images = [(size, render_png(renderer, size))
                       for size in ICNS_SIZES]
        icns_out = Path(args.icns)
        icns_out.write_bytes(pack_icns(icns_images))
        print(f"wrote {icns_out} ({icns_out.stat().st_size} bytes, sizes "
              f"{', '.join(str(s) for s in ICNS_SIZES)})")
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
