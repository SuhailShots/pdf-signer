"""Render the PDF Signer app icon (artwork in icons.py) and build packaging/PDFSigner.icns."""
import os
import shutil
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QTransform

import icons

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1024
TILE = 824          # macOS icon grid: 824px artwork centred on a 1024px canvas


def draw():
    img = QImage(S, S, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    off = (S - TILE) / 2
    shape = icons.squircle(TILE)
    for i, alpha in enumerate((10, 14, 20, 26)):          # soft drop shadow
        grow = (4 - i) * 6
        t = QTransform().translate(off - grow / 2, off + 14 - grow / 2 + i * 2) \
            .scale((TILE + grow) / TILE, (TILE + grow) / TILE)
        p.fillPath(t.map(shape), QColor(0, 0, 0, alpha))
    p.drawImage(QPointF(off, off), icons.app_image(TILE))
    p.end()
    return img


def main():
    app = QGuiApplication(sys.argv)  # noqa: F841 (fonts need an app)
    img = draw()
    img.save(os.path.join(HERE, "icon_1024.png"))
    iconset = os.path.join(HERE, "PDFSigner.iconset")
    shutil.rmtree(iconset, ignore_errors=True)
    os.makedirs(iconset)
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = size * scale
            name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
            img.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(os.path.join(iconset, name))
    if sys.platform == "darwin":
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o", os.path.join(HERE, "PDFSigner.icns")], check=True)
    shutil.rmtree(iconset)
    write_ico(img)
    print("icons written to", HERE)


def write_ico(img):
    """Windows icon with the usual sizes (Pillow if available, otherwise Qt's single-size writer)."""
    path = os.path.join(HERE, "PDFSigner.ico")
    try:
        from PIL import Image
        png = os.path.join(HERE, "icon_1024.png")
        Image.open(png).save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    except ImportError:
        img.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(path)


if __name__ == "__main__":
    main()
