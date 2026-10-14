"""Printing: page selection, sizing and orientation, rendered at the printer's resolution."""
import re
from dataclasses import dataclass

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageLayout, QPainter, QTransform

FIT, ACTUAL, SHRINK, CUSTOM = "fit", "actual", "shrink", "custom"
AUTO, PORTRAIT, LANDSCAPE = "auto", "portrait", "landscape"
MAX_DPI = 600


@dataclass
class PrintOptions:
    pages: list                 # 0-based page indices, in print order
    sizing: str = FIT
    scale: float = 100.0        # percent, for CUSTOM
    orientation: str = AUTO     # AUTO rotates each page to match the paper
    grayscale: bool = False
    center: bool = True


def parse_ranges(text, count):
    """'1-3, 5, 8-' → [0, 1, 2, 4, 7, …]. Raises ValueError with a readable message."""
    pages = []
    for part in re.split(r"[,\s]+", text.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)|(\d+)", part)
        if not m:
            raise ValueError(f"“{part}” isn't a page number or range (use e.g. 1-3, 5).")
        if m.group(3):
            a = b = int(m.group(3))
        else:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else count
        if a < 1 or b > count or a > b:
            raise ValueError(f"Pages must be between 1 and {count}.")
        pages.extend(range(a - 1, b))
    if not pages:
        raise ValueError("Enter the pages to print, e.g. 1-3, 5.")
    return pages


def page_size_pt(doc, index):
    r = doc[index].rect                      # displayed size (rotation applied), in points
    return r.width, r.height


def placement(page_w, page_h, paper: QRectF, opts: PrintOptions):
    """Where a page lands on the printable area: (rotate 90°?, target rect in paper units/points)."""
    rotate = False
    if opts.orientation == AUTO:
        rotate = (page_w > page_h) != (paper.width() > paper.height()) and abs(page_w - page_h) > 1
    w, h = (page_h, page_w) if rotate else (page_w, page_h)
    fit = min(paper.width() / w, paper.height() / h)
    s = {FIT: fit, ACTUAL: 1.0, SHRINK: min(1.0, fit), CUSTOM: opts.scale / 100.0}[opts.sizing]
    tw, th = w * s, h * s
    if opts.center:
        x = paper.left() + (paper.width() - tw) / 2
        y = paper.top() + (paper.height() - th) / 2
    else:
        x, y = paper.left(), paper.top()
    return rotate, QRectF(x, y, tw, th)


def render_page(doc, index, dpi, grayscale):
    pix = doc[index].get_pixmap(dpi=dpi, alpha=False, colorspace=pymupdf.csGRAY if grayscale else pymupdf.csRGB)
    fmt = QImage.Format_Grayscale8 if grayscale else QImage.Format_RGB888
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()


def draw_page(painter, img, rotate, target: QRectF):
    """Draw a rendered page into target (painter units), rotated 90° clockwise if needed."""
    painter.save()
    if rotate:
        painter.translate(target.center())
        painter.rotate(90)
        r = QRectF(-target.height() / 2, -target.width() / 2, target.height(), target.width())
    else:
        r = target
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.drawImage(r, img)
    painter.restore()


def print_document(doc, printer, opts: PrintOptions, progress=None):
    """Print opts.pages of doc to a configured QPrinter. progress(i, n) may return False to cancel.
    Returns the number of pages printed."""
    dpi = min(printer.resolution(), MAX_DPI)
    layout = printer.pageLayout()
    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("The printer couldn't be started. Check that it is switched on and connected.")
    done = 0
    try:
        # Work in points (1/72 in) on the printable (paint) area, whatever the device resolution.
        paint = layout.paintRect(QPageLayout.Point)
        dev = printer.pageRect(printer.Unit.DevicePixel)
        k = dev.width() / paint.width() if paint.width() else 1.0
        area = QRectF(0, 0, paint.width(), paint.height())
        for n, index in enumerate(opts.pages):
            if progress and progress(n, len(opts.pages)) is False:
                break
            if n:
                printer.newPage()
            w, h = page_size_pt(doc, index)
            rotate, target = placement(w, h, area, opts)
            img = render_page(doc, index, dpi, opts.grayscale)
            painter.save()
            painter.setTransform(QTransform.fromScale(k, k))
            painter.setClipRect(area)
            draw_page(painter, img, rotate, target)
            painter.restore()
            done += 1
    finally:
        painter.end()
    return done


def preview_image(doc, index, paper_pt: QSizeF, margins_pt, opts: PrintOptions, width_px, dpr=2.0):
    """A picture of one sheet of paper with the page placed on it, for the print dialog."""
    pw, ph = paper_pt.width(), paper_pt.height()
    k = width_px * dpr / pw
    img = QImage(int(pw * k), int(ph * k), QImage.Format_RGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    left, top, right, bottom = margins_pt
    area = QRectF(left, top, pw - left - right, ph - top - bottom)
    w, h = page_size_pt(doc, index)
    rotate, target = placement(w, h, QRectF(0, 0, area.width(), area.height()), opts)
    page_img = render_page(doc, index, max(36, min(110, int(72 * k))), opts.grayscale)
    p.scale(k, k)
    p.translate(area.topLeft())
    p.setClipRect(QRectF(0, 0, area.width(), area.height()))
    draw_page(p, page_img, rotate, target)
    p.setClipping(False)
    p.setPen(QColor(0, 0, 0, 40))
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(0, 0, area.width(), area.height()))      # printable area outline
    p.end()
    img.setDevicePixelRatio(dpr)
    return img
